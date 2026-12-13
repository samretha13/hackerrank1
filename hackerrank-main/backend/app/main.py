"""FastAPI backend entrypoint exposing AdPilot AI endpoints."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse

from app.agents.marketing_agent import MarketingAgentOrchestrator
from app.config import get_settings
from app.database.repositories import (
    ChallengeRepository,
    pick_field,
    to_float,
    to_int,
)
from app.evaluation.evaluator import IndependentEvaluator
from app.models.decision_models import CaseDecisionPlan, CaseEvaluationResult
from app.models.schemas import (
    AnalyzeBatchRequest,
    AnalyzeCaseRequest,
    ChatMessageRequest,
    ChatMessageResponse,
    EvaluationRunRequest,
    EvaluationSummaryResponse,
    HealthResponse,
    OptimizerSimulateRequest,
    OptimizerSimulateResponse,
)
from app.services.audit_service import AuditService
from app.services.ingestion import DatasetIngestionService
from app.services.llm_service import LLMService
from app.services.report_service import ReportService
from app.tools.campaign_tools import analyze_campaign_performance
from app.tools.creative_tools import inspect_creative_assets


class AppContainer:
    """Dependency container managing repository, orchestrator, evaluator, and services."""

    def __init__(self) -> None:
        self.settings = get_settings()
        self.repo = ChallengeRepository(self.settings.resolved_dataset_dir)
        self.audit = AuditService(self.settings.resolved_evaluation_dir)
        self.llm = LLMService(self.settings, self.audit)
        self.ingestion = DatasetIngestionService(self.repo)
        self.orchestrator = MarketingAgentOrchestrator(self.repo, self.llm, self.audit)
        self.evaluator = IndependentEvaluator(self.repo, self.llm)
        self.reports = ReportService(
            repo=self.repo,
            audit_service=self.audit,
            outputs_dir=self.settings.resolved_outputs_dir,
            evaluation_dir=self.settings.resolved_evaluation_dir,
        )
        self.cached_plans: dict[str, CaseDecisionPlan] = {}
        self.cached_evaluations: dict[str, CaseEvaluationResult] = {}


container = AppContainer()

app = FastAPI(
    title="AdPilot AI",
    description="Autonomous Marketing Intelligence & Evidence-Based Budget Optimization Agent",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=container.settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def _get_or_run_plan(case_id: str, force_refresh: bool = False) -> CaseDecisionPlan:
    cid = str(case_id)
    if not force_refresh and cid in container.cached_plans:
        return container.cached_plans[cid]
    bundle = container.repo.get_case_bundle(cid)
    if not bundle.get("found"):
        raise HTTPException(status_code=404, detail=f"Case '{cid}' not found in dataset.")
    plan = container.orchestrator.analyze_case(cid)
    container.cached_plans[cid] = plan
    if plan.evaluation:
        container.cached_evaluations[cid] = plan.evaluation
    return plan


@app.get("/api/health", response_model=HealthResponse)
def health() -> HealthResponse:
    status = container.ingestion.get_status()
    return HealthResponse(
        status="ok",
        version="1.0.0",
        dataset_ready=status["dataset_ready"],
        llm_status=container.settings.masked_status(),
    )


@app.get("/api/files/status")
def files_status() -> dict[str, Any]:
    return container.ingestion.get_status()


@app.post("/api/files/upload")
async def upload_dataset_file(file: UploadFile = File(...)) -> dict[str, Any]:
    if not file.filename:
        raise HTTPException(status_code=400, detail="Uploaded file must have a filename.")
    content = await file.read()
    try:
        result = container.ingestion.ingest_uploaded_file(file.filename, content)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    container.cached_plans.clear()
    container.cached_evaluations.clear()
    return result


@app.get("/api/dashboard/summary")
def dashboard_summary() -> dict[str, Any]:
    status = container.ingestion.get_status()
    data = container.repo.list_all_clients_and_campaigns()
    requests = data["requests"]
    briefs = data["briefs"]
    scopes = data["scopes"]

    clients = {
        str(pick_field(r, "client_id"))
        for r in (requests + list(briefs.values()) + scopes)
        if pick_field(r, "client_id") is not None
    }
    campaigns = {
        str(pick_field(r, "campaign_id"))
        for r in (requests + list(briefs.values()) + scopes)
        if pick_field(r, "campaign_id") is not None
    }

    # Pull processed output & evaluation metrics if available
    output_rows = container.reports.read_existing_output_rows()
    eval_summary = container.reports.read_existing_evaluation_summary()

    total_client_budget = 0.0
    recommended_spend = 0.0
    unallocated_budget = 0.0
    campaign_chart_data: list[dict[str, Any]] = []

    if container.cached_plans:
        for plan in container.cached_plans.values():
            total_client_budget += plan.client_budget_usd
            alloc_sum = sum(a.allocated_budget_usd for a in plan.allocations)
            recommended_spend += alloc_sum
            unallocated_budget += plan.unallocated_budget_usd
            campaign_chart_data.append(
                {
                    "case_id": plan.case_id,
                    "campaign_id": plan.campaign_id or plan.case_id,
                    "allocated_usd": round(alloc_sum, 2),
                    "unallocated_usd": round(plan.unallocated_budget_usd, 2),
                    "confidence_score": plan.confidence.heuristic_score_0_to_100,
                }
            )
    elif output_rows:
        for row in output_rows:
            unalloc = to_float(row.get("unallocated_budget_usd"), 0.0) or 0.0
            try:
                allocs = json.loads(row.get("allocations_json") or "[]")
            except json.JSONDecodeError:
                allocs = []
            alloc_sum = sum(
                float(a.get("allocation_usd", a.get("allocated_budget_usd", 0.0)))
                for a in allocs
            )
            total_client_budget += alloc_sum + unalloc
            recommended_spend += alloc_sum
            unallocated_budget += unalloc
            campaign_chart_data.append(
                {
                    "case_id": row.get("case_id"),
                    "campaign_id": row.get("case_id"),
                    "allocated_usd": round(alloc_sum, 2),
                    "unallocated_usd": round(unalloc, 2),
                }
            )
    else:
        for req in requests:
            b = to_float(
                pick_field(req, "budget_usd", "client_budget_usd", "budget"), 0.0
            ) or 0.0
            total_client_budget += b

    evidence_gaps_count = sum(
        len(p.evidence_gaps) for p in container.cached_plans.values()
    )

    return {
        "dataset_ready": status["dataset_ready"],
        "total_clients": len(clients),
        "total_campaigns": len(campaigns),
        "total_requests": len(requests),
        "requests_processed": len(container.cached_plans) or len(output_rows),
        "total_client_budget_usd": round(total_client_budget, 2),
        "recommended_spending_usd": round(recommended_spend, 2),
        "unallocated_budget_usd": round(unallocated_budget, 2),
        "evidence_gaps_count": evidence_gaps_count,
        "evaluation_summary": eval_summary,
        "campaign_allocations_chart": campaign_chart_data[:30],
        "llm_status": container.settings.masked_status(),
    }


@app.get("/api/clients")
def list_clients() -> dict[str, Any]:
    data = container.repo.list_all_clients_and_campaigns()
    clients_map: dict[str, dict[str, Any]] = {}
    for req in data["requests"]:
        cid = str(pick_field(req, "client_id", default="unknown"))
        camp_id = str(pick_field(req, "campaign_id", default=""))
        entry = clients_map.setdefault(
            cid, {"client_id": cid, "campaigns": set(), "case_ids": [], "total_budget_usd": 0.0}
        )
        if camp_id:
            entry["campaigns"].add(camp_id)
        case_id = pick_field(req, "case_id", "request_id")
        if case_id:
            entry["case_ids"].append(str(case_id))
        entry["total_budget_usd"] += to_float(
            pick_field(req, "budget_usd", "client_budget_usd", "budget"), 0.0
        ) or 0.0

    result = []
    for c in clients_map.values():
        result.append(
            {
                "client_id": c["client_id"],
                "campaigns": sorted(c["campaigns"]),
                "case_count": len(c["case_ids"]),
                "total_budget_usd": round(c["total_budget_usd"], 2),
            }
        )
    return {"clients": result}


@app.get("/api/campaigns")
def list_campaigns(
    client_id: str | None = Query(default=None),
    market: str | None = Query(default=None),
    audience: str | None = Query(default=None),
    placement: str | None = Query(default=None),
) -> dict[str, Any]:
    data = container.repo.list_all_clients_and_campaigns()
    requests = data["requests"]
    briefs = data["briefs"]
    scopes = data["scopes"]

    campaigns: dict[str, dict[str, Any]] = {}
    for req in requests:
        camp_id = str(pick_field(req, "campaign_id", default=pick_field(req, "case_id", default="")))
        if not camp_id:
            continue
        cid = str(pick_field(req, "client_id", default=""))
        if client_id and cid != client_id:
            continue
        brief = briefs.get(camp_id, {})
        entry = campaigns.setdefault(
            camp_id,
            {
                "campaign_id": camp_id,
                "client_id": cid or pick_field(brief, "client_id"),
                "primary_objective": pick_field(req, "primary_objective", "objective")
                or pick_field(brief, "primary_objective", "objective", default=""),
                "qualifying_outcome": pick_field(req, "qualifying_outcome", "target_outcome")
                or pick_field(brief, "qualifying_outcome", "target_outcome", default=""),
                "protected_metric": pick_field(req, "protected_metric", "secondary_metric")
                or pick_field(brief, "protected_metric", "secondary_metric", default=""),
                "protected_limit": to_float(
                    pick_field(req, "protected_metric_limit", "secondary_limit", "max_limit")
                    or pick_field(brief, "protected_metric_limit", "secondary_limit", "max_limit")
                ),
                "budget_usd": to_float(
                    pick_field(req, "budget_usd", "client_budget_usd", "budget")
                    or pick_field(brief, "budget_usd", "budget"),
                    0.0,
                ),
                "case_ids": [],
                "markets": set(),
                "audiences": set(),
                "placements": set(),
            },
        )
        case_id = pick_field(req, "case_id", "request_id")
        if case_id:
            entry["case_ids"].append(str(case_id))

    for s in scopes:
        camp_id = str(pick_field(s, "campaign_id", default=""))
        if camp_id not in campaigns:
            continue
        mkt = pick_field(s, "market", "region", "country")
        aud = pick_field(s, "audience", "segment")
        plc = pick_field(s, "placement", "channel", "platform")
        if mkt:
            campaigns[camp_id]["markets"].add(str(mkt))
        if aud:
            campaigns[camp_id]["audiences"].add(str(aud))
        if plc:
            campaigns[camp_id]["placements"].add(str(plc))

    filtered: list[dict[str, Any]] = []
    for item in campaigns.values():
        if market and market not in item["markets"]:
            continue
        if audience and audience not in item["audiences"]:
            continue
        if placement and placement not in item["placements"]:
            continue
        filtered.append(
            {
                **item,
                "markets": sorted(item["markets"]),
                "audiences": sorted(item["audiences"]),
                "placements": sorted(item["placements"]),
            }
        )

    return {"campaigns": filtered}


@app.get("/api/campaigns/{campaign_id}")
def get_campaign_detail(campaign_id: str) -> dict[str, Any]:
    requests = container.repo.get_requests("marketing_requests") or container.repo.get_requests(
        "sample_marketing_requests"
    )
    matching_cases = [
        str(pick_field(r, "case_id", "request_id"))
        for r in requests
        if str(pick_field(r, "campaign_id", default="")) == str(campaign_id)
    ]
    brief = container.repo.get_campaign_brief(campaign_id)
    if not matching_cases and not brief:
        raise HTTPException(status_code=404, detail=f"Campaign '{campaign_id}' not found.")

    first_case_id = matching_cases[0] if matching_cases else campaign_id
    bundle = container.repo.get_case_bundle(first_case_id)
    perf = analyze_campaign_performance(container.repo, first_case_id, bundle=bundle)
    creatives = inspect_creative_assets(container.repo, first_case_id, bundle=bundle)

    return {
        "campaign_id": campaign_id,
        "brief": brief,
        "case_ids": matching_cases,
        "bundle_summary": {
            "client_id": bundle.get("client_id"),
            "primary_objective": bundle.get("primary_objective"),
            "qualifying_outcome": bundle.get("qualifying_outcome"),
            "budget_usd": bundle.get("budget_usd"),
            "protected_metric_name": bundle.get("protected_metric_name"),
            "protected_metric_limit": bundle.get("protected_metric_limit"),
            "as_of": bundle.get("as_of"),
            "client_scopes": bundle.get("client_scopes", []),
            "ad_limits": bundle.get("ad_limits", []),
            "post_cutoff_excluded_count": len(bundle.get("post_cutoff_excluded", [])),
        },
        "performance": {
            "totals": perf["totals"],
            "pair_metrics": perf["pair_metrics"],
        },
        "creatives": creatives,
    }


@app.get("/api/cases")
def list_cases(
    source: str = Query(default="marketing_requests", pattern="^(marketing_requests|sample_marketing_requests)$"),
    limit: int = Query(default=100, ge=1, le=1000),
) -> dict[str, Any]:
    rows = container.repo.get_requests(source)[:limit]
    cases = []
    for row in rows:
        cid = str(pick_field(row, "case_id", "request_id", "id", default=""))
        plan = container.cached_plans.get(cid)
        cases.append(
            {
                "case_id": cid,
                "campaign_id": pick_field(row, "campaign_id"),
                "client_id": pick_field(row, "client_id"),
                "as_of": pick_field(row, "as_of", "as_of_date", "cutoff_date"),
                "budget_usd": to_float(pick_field(row, "budget_usd", "client_budget_usd", "budget")),
                "analyzed": plan is not None,
                "verdict": plan.evaluation.verdict if (plan and plan.evaluation) else None,
            }
        )
    return {"source": source, "total": len(cases), "cases": cases}


@app.get("/api/cases/{case_id}")
def get_case_detail(case_id: str) -> dict[str, Any]:
    plan = _get_or_run_plan(case_id)
    bundle = container.repo.get_case_bundle(case_id)
    creatives = inspect_creative_assets(container.repo, case_id, bundle=bundle)
    perf = analyze_campaign_performance(container.repo, case_id, bundle=bundle)
    return {
        "plan": plan.model_dump(),
        "creatives": creatives,
        "performance_totals": perf["totals"],
        "pair_metrics": perf["pair_metrics"],
        "scopes": bundle.get("client_scopes", []),
        "ad_limits": bundle.get("ad_limits", []),
    }


@app.post("/api/agent/chat", response_model=ChatMessageResponse)
def agent_chat(req: ChatMessageRequest) -> ChatMessageResponse:
    res = container.orchestrator.chat(
        question=req.question,
        case_id=req.case_id,
        campaign_id=req.campaign_id,
        history=req.history,
    )
    return ChatMessageResponse(**res)


@app.post("/api/agent/analyze")
def analyze_single_case(req: AnalyzeCaseRequest) -> dict[str, Any]:
    plan = _get_or_run_plan(req.case_id, force_refresh=req.force_refresh)
    return {"plan": plan.model_dump()}


@app.post("/api/agent/batch")
def run_batch_pipeline(req: AnalyzeBatchRequest) -> dict[str, Any]:
    requests = container.repo.get_requests(req.source)
    if not requests:
        raise HTTPException(
            status_code=400,
            detail=f"No requests found in dataset for source '{req.source}'.",
        )
    target_rows = requests[: req.limit] if req.limit else requests

    provider, model_name = container.llm.get_active_info()
    container.audit.usage.reset_for_run(provider, model_name, run_source=req.source)

    plans: list[CaseDecisionPlan] = []
    eval_results: list[CaseEvaluationResult] = []
    expected_ids: list[str] = []

    for row in target_rows:
        cid = str(pick_field(row, "case_id", "request_id", "id"))
        expected_ids.append(cid)
        plan = container.orchestrator.analyze_case(cid, source=req.source)
        container.cached_plans[cid] = plan
        plans.append(plan)
        if plan.evaluation:
            container.cached_evaluations[cid] = plan.evaluation
            eval_results.append(plan.evaluation)
        container.audit.usage.requests_processed += 1

    output_info = None
    if req.write_outputs:
        output_info = container.reports.write_output_csv(
            plans, expected_case_ids=expected_ids
        )
        container.reports.write_evaluation_artifacts(
            results=eval_results,
            total_cases=len(target_rows),
            dataset_ready=True,
            status_message=f"Batch processed {len(plans)} requests from {req.source}.",
        )
        container.audit.save_audit_log()
        container.reports.write_usage_report()

    return {
        "processed_count": len(plans),
        "source": req.source,
        "output": output_info,
        "usage": container.audit.usage.to_summary_dict(),
    }


@app.post("/api/optimizer/run", response_model=OptimizerSimulateResponse)
def run_what_if_simulation(req: OptimizerSimulateRequest) -> OptimizerSimulateResponse:
    bundle = container.repo.get_case_bundle(req.case_id)
    if not bundle.get("found"):
        raise HTTPException(status_code=404, detail=f"Case '{req.case_id}' not found.")
    original = container.cached_plans.get(req.case_id) or container.orchestrator.analyze_case(
        req.case_id
    )
    simulated = container.orchestrator.analyze_case(
        req.case_id,
        is_simulation=True,
        override_budget_usd=req.hypothetical_budget_usd,
        override_protected_limit=req.hypothetical_protected_limit,
        excluded_scope_ids=req.excluded_scope_ids,
        excluded_ad_ids=req.excluded_ad_ids,
        allow_low_confidence_exploration=req.allow_low_confidence_exploration,
    )
    return OptimizerSimulateResponse(
        is_simulation=True,
        case_id=req.case_id,
        original_plan=original,
        simulated_plan=simulated,
    )


@app.get("/api/evaluation/summary", response_model=EvaluationSummaryResponse)
def get_evaluation_summary() -> EvaluationSummaryResponse:
    status = container.ingestion.get_status()
    existing = container.reports.read_existing_evaluation_summary()
    if existing:
        return EvaluationSummaryResponse(**existing)

    reqs = container.repo.get_requests("marketing_requests")
    if container.cached_evaluations:
        results = list(container.cached_evaluations.values())
        return container.reports.write_evaluation_artifacts(
            results=results,
            total_cases=len(reqs),
            dataset_ready=status["dataset_ready"],
        )

    return EvaluationSummaryResponse(
        dataset_ready=status["dataset_ready"],
        total_cases=len(reqs),
        evaluated_cases=0,
        passed=0,
        failed=0,
        blocked=len(reqs) if not status["dataset_ready"] else 0,
        evidence_retrieval_accuracy_pct=0.0,
        budget_compliance_pct=0.0,
        protected_metric_compliance_pct=0.0,
        creative_checks_valid_pct=0.0,
        comparison_checks_valid_pct=0.0,
        results=[],
        status_message=(
            "Awaiting official challenge dataset in dataset/."
            if not status["dataset_ready"]
            else "Dataset ready — run evaluation to inspect case verdicts."
        ),
    )


@app.post("/api/evaluation/run", response_model=EvaluationSummaryResponse)
def run_evaluation(req: EvaluationRunRequest) -> EvaluationSummaryResponse:
    status = container.ingestion.get_status()
    requests = container.repo.get_requests(req.source)
    if not requests:
        return container.reports.write_evaluation_artifacts(
            results=[],
            total_cases=0,
            dataset_ready=False,
            status_message="BLOCKED: Official challenge requests CSV not supplied in dataset/.",
        )

    target_ids = req.case_ids or [
        str(pick_field(r, "case_id", "request_id", "id")) for r in requests
    ]
    results: list[CaseEvaluationResult] = []
    for cid in target_ids:
        plan = _get_or_run_plan(cid)
        verdict = container.evaluator.evaluate_case(plan, source=req.source)
        container.cached_evaluations[cid] = verdict
        results.append(verdict)

    return container.reports.write_evaluation_artifacts(
        results=results,
        total_cases=len(requests),
        dataset_ready=status["dataset_ready"],
        status_message=f"Independently evaluated {len(results)} cases from {req.source}.",
    )


@app.get("/api/reports/output")
def get_output_report() -> dict[str, Any]:
    rows = container.reports.read_existing_output_rows()
    return {
        "exists": container.reports.output_csv_path.exists(),
        "path": str(container.reports.output_csv_path),
        "row_count": len(rows),
        "preview_rows": rows[:50],
    }


@app.get("/api/reports/usage")
def get_usage_report() -> dict[str, Any]:
    return {
        "usage": container.audit.usage.to_summary_dict(),
        "audit_records_count": len(container.audit.get_audit_records()),
        "audit_records_preview": container.audit.get_audit_records()[:25],
    }


@app.get("/api/reports/download/{artifact_name}")
def download_artifact(artifact_name: str):
    allowed: dict[str, Path] = {
        "output.csv": container.reports.output_csv_path,
        "evaluation.md": container.reports.evaluation_md_path,
        "usage_report.md": container.reports.usage_report_md_path,
        "evaluation_summary.json": container.reports.evaluation_summary_json_path,
        "evaluation_results.csv": container.reports.evaluation_results_csv_path,
        "decision_audit_log.json": container.audit.audit_log_path,
    }
    target = allowed.get(artifact_name)
    if target is None or not target.exists():
        raise HTTPException(
            status_code=404,
            detail=f"Artifact '{artifact_name}' not found or not yet generated.",
        )
    return FileResponse(path=target, filename=artifact_name)


@app.get("/api/media/{file_path:path}")
def serve_media(file_path: str):
    resolved = container.repo.resolve_media_path(file_path)
    if resolved is None or not resolved.is_file():
        raise HTTPException(status_code=404, detail="Media asset not found on disk.")
    return FileResponse(path=resolved)
