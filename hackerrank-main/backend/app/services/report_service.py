"""Strict submission CSV writer and evaluation/usage report generator."""

from __future__ import annotations

import csv
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.database.repositories import ChallengeRepository
from app.evaluation.metrics import summarize_evaluation_results
from app.evaluation.validation import (
    REQUIRED_OUTPUT_COLUMNS,
    validate_output_csv_file,
)
from app.models.decision_models import CaseDecisionPlan, CaseEvaluationResult
from app.models.schemas import EvaluationSummaryResponse
from app.services.audit_service import AuditService


def _clean_num(val: float | int | None) -> float | int | None:
    if val is None:
        return None
    f = float(val)
    if abs(f - round(f)) < 1e-6:
        return int(round(f))
    return round(f, 2)


def _compact_json(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))


class ReportService:
    """Generates outputs/output.csv, root output.csv, and evaluation/* artifacts."""

    def __init__(
        self,
        repo: ChallengeRepository,
        audit_service: AuditService,
        outputs_dir: Path,
        evaluation_dir: Path,
    ) -> None:
        self.repo = repo
        self.audit_service = audit_service
        self.outputs_dir = outputs_dir
        self.evaluation_dir = evaluation_dir
        self.outputs_dir.mkdir(parents=True, exist_ok=True)
        self.evaluation_dir.mkdir(parents=True, exist_ok=True)

    @property
    def output_csv_path(self) -> Path:
        return self.outputs_dir / "output.csv"

    @property
    def root_output_csv_path(self) -> Path:
        return self.outputs_dir.parent / "output.csv"

    @property
    def evaluation_md_path(self) -> Path:
        return self.evaluation_dir / "evaluation.md"

    @property
    def evaluation_results_csv_path(self) -> Path:
        return self.evaluation_dir / "evaluation_results.csv"

    @property
    def evaluation_summary_json_path(self) -> Path:
        return self.evaluation_dir / "evaluation_summary.json"

    @property
    def usage_report_md_path(self) -> Path:
        return self.evaluation_dir / "usage_report.md"

    @staticmethod
    def plan_to_csv_row(plan: CaseDecisionPlan) -> dict[str, str]:
        """Serialize a CaseDecisionPlan strictly into the 8 required CSV columns per output_json.md."""
        allocs_out = [
            {
                "ad_variant_id": a.ad_id,
                "scope": {"scope_id": a.scope_id},
                "allocation_usd": _clean_num(a.allocated_budget_usd),
            }
            for a in plan.allocations
        ]

        dm_out: list[dict[str, Any]] = []
        for dm in plan.decision_metrics:
            entry: dict[str, Any] = {
                "ad_variant_id": dm.ad_variant_id or dm.ad_id,
                "scope": {"scope_id": dm.scope_id},
                "spend_usd": dm.spend_usd,
                "qualifying_outcomes": dm.qualifying_outcomes,
                "primary": {
                    "name": dm.primary_name,
                    "value": dm.primary_value,
                    "unit": dm.primary_unit,
                    "status": dm.primary_status,
                },
            }
            if dm.secondary_name:
                entry["secondary"] = {
                    "name": dm.secondary_name,
                    "value": dm.secondary_value,
                    "unit": dm.secondary_unit,
                    "status": dm.secondary_status,
                    "operator": dm.secondary_operator,
                    "limit": dm.secondary_limit,
                    "meets_limit": dm.meets_limit,
                }
            dm_out.append(entry)

        cre_out: list[dict[str, Any]] = []
        for cr in plan.creative_recommendations:
            item: dict[str, Any] = {
                "ad_variant_id": cr.ad_variant_id or cr.ad_id,
                "element": cr.element or "creative",
                "proposed_change": cr.proposed_change or cr.what_to_change,
            }
            if cr.reference:
                item["reference"] = cr.reference
            if cr.why:
                item["reason"] = cr.why
            if cr.source_id:
                item["source_id"] = cr.source_id
            cre_out.append(item)

        cmp_out: list[dict[str, Any]] = []
        for cm in plan.comparisons:
            if cm.status in ("analyzed", "completed"):
                cmp_out.append(
                    {
                        "status": "analyzed",
                        "comparison_id": cm.comparison_id,
                        "arms": cm.arms or [cm.control_arm, cm.variant_arm],
                        "varied": cm.varied or cm.what_changed,
                        "held_fixed": cm.held_fixed or cm.what_stayed_fixed,
                        "finding": cm.finding or cm.summary,
                    }
                )
            else:
                prop_obj: dict[str, Any] = {
                    "status": "proposed",
                    "comparison_id": None,
                    "arms": cm.arms or [cm.control_arm, cm.variant_arm],
                    "varied": cm.varied or cm.what_changed,
                    "held_fixed": cm.held_fixed or cm.what_stayed_fixed,
                    "decision_rule": cm.decision_rule or cm.hypothesis or cm.summary,
                }
                if cm.estimated_test_cost_usd is not None:
                    prop_obj["estimated_cost_usd"] = _clean_num(cm.estimated_test_cost_usd)
                    prop_obj["available_for_test_usd"] = _clean_num(cm.remaining_budget_after_rollout_usd)
                    prop_obj["fits_budget"] = cm.affordable_within_remaining_budget
                if cm.fits_deadline is not None:
                    prop_obj["fits_deadline"] = cm.fits_deadline
                cmp_out.append(prop_obj)

        refs_out = [
            {
                "source_id": e.source_id or e.record_id or e.source_db,
                "detail": e.detail or e.summary,
            }
            for e in plan.evidence_refs
        ]

        unalloc_fmt = _clean_num(plan.unallocated_budget_usd)

        return {
            "case_id": str(plan.case_id),
            "allocations_json": _compact_json(allocs_out),
            "unallocated_budget_usd": str(unalloc_fmt),
            "decision_metrics_json": _compact_json(dm_out),
            "creative_recommendations_json": _compact_json(cre_out),
            "comparisons_json": _compact_json(cmp_out),
            "evidence_refs_json": _compact_json(refs_out),
            "rationale": " ".join(str(plan.rationale or "").splitlines()).strip(),
        }

    def write_output_csv(
        self,
        plans: list[CaseDecisionPlan],
        expected_case_ids: list[str] | None = None,
    ) -> dict[str, Any]:
        """Write outputs/output.csv and root output.csv (UTF-8, LF line endings) and validate."""
        columns = self.repo.read_output_header_template() or REQUIRED_OUTPUT_COLUMNS
        target_paths = [self.output_csv_path, self.root_output_csv_path]
        for out_path in target_paths:
            with out_path.open("w", encoding="utf-8", newline="") as f:
                writer = csv.DictWriter(f, fieldnames=columns, lineterminator="\n")
                writer.writeheader()
                for plan in plans:
                    row = self.plan_to_csv_row(plan)
                    ordered_row = {col: row.get(col, "") for col in columns}
                    writer.writerow(ordered_row)

        validation = validate_output_csv_file(
            self.output_csv_path,
            expected_case_ids=expected_case_ids,
            expected_columns=columns,
        )
        return {
            "path": str(self.output_csv_path),
            "root_path": str(self.root_output_csv_path),
            "rows_written": len(plans),
            "validation": validation,
        }

    def write_evaluation_artifacts(
        self,
        results: list[CaseEvaluationResult],
        total_cases: int,
        dataset_ready: bool,
        status_message: str = "",
    ) -> EvaluationSummaryResponse:
        """Persist evaluation_results.csv, evaluation_summary.json, and evaluation.md."""
        summary = summarize_evaluation_results(
            results=results,
            total_cases=total_cases,
            dataset_ready=dataset_ready,
            status_message=status_message,
        )

        with self.evaluation_results_csv_path.open(
            "w", encoding="utf-8", newline=""
        ) as f:
            fieldnames = [
                "case_id",
                "verdict",
                "checks_passed",
                "checks_total",
                "evidence_retrieval_accurate",
                "budget_compliant",
                "protected_metric_compliant",
                "creative_checks_valid",
                "comparison_checks_valid",
                "summary",
            ]
            writer = csv.DictWriter(f, fieldnames=fieldnames, lineterminator="\n")
            writer.writeheader()
            for res in results:
                passed_cnt = sum(1 for c in res.checks if c.status == "PASS")
                writer.writerow(
                    {
                        "case_id": res.case_id,
                        "verdict": res.verdict,
                        "checks_passed": passed_cnt,
                        "checks_total": len(res.checks),
                        "evidence_retrieval_accurate": res.evidence_retrieval_accurate,
                        "budget_compliant": res.budget_compliant,
                        "protected_metric_compliant": res.protected_metric_compliant,
                        "creative_checks_valid": res.creative_checks_valid,
                        "comparison_checks_valid": res.comparison_checks_valid,
                        "summary": res.summary,
                    }
                )

        payload = {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            **summary.model_dump(),
        }
        self.evaluation_summary_json_path.write_text(
            json.dumps(payload, indent=2, default=str), encoding="utf-8"
        )

        md_lines: list[str] = [
            "# AdPilot AI — Independent Evaluation Report",
            "",
            f"- **Generated At (UTC):** {payload['generated_at']}",
            f"- **Official Dataset Ready:** {dataset_ready}",
            f"- **Total Scored Requests:** {summary.total_cases}",
            f"- **Cases Evaluated:** {summary.evaluated_cases}",
            f"- **PASS:** {summary.passed}",
            f"- **FAIL:** {summary.failed}",
            f"- **BLOCKED:** {summary.blocked}",
            "",
            "## Compliance & Accuracy Metrics",
            "",
            "| Metric | Rate |",
            "| --- | --- |",
            f"| Evidence Retrieval Accuracy | {summary.evidence_retrieval_accuracy_pct}% |",
            f"| Budget Compliance | {summary.budget_compliance_pct}% |",
            f"| Protected Metric Compliance | {summary.protected_metric_compliance_pct}% |",
            f"| Creative Reasoning Checks Valid | {summary.creative_checks_valid_pct}% |",
            f"| Comparison & Test Validation | {summary.comparison_checks_valid_pct}% |",
            "",
        ]
        if status_message:
            md_lines.extend([f"> **Status Note:** {status_message}", ""])

        md_lines.extend(["## Per-Case Verdicts", ""])
        if not results:
            md_lines.append(
                "_No scored challenge cases evaluated yet. Place official challenge files in `dataset/` and run `python run.py process`._"
            )
        else:
            md_lines.extend(
                [
                    "| case_id | Verdict | Evidence | Budget | Protected Metric | Creative | Comparisons | Summary |",
                    "| --- | --- | --- | --- | --- | --- | --- | --- |",
                ]
            )
            for res in results:
                md_lines.append(
                    f"| {res.case_id} | **{res.verdict}** | "
                    f"{'OK' if res.evidence_retrieval_accurate else 'FAIL'} | "
                    f"{'OK' if res.budget_compliant else 'FAIL'} | "
                    f"{'OK' if res.protected_metric_compliant else 'FAIL'} | "
                    f"{'OK' if res.creative_checks_valid else 'FAIL'} | "
                    f"{'OK' if res.comparison_checks_valid else 'FAIL'} | "
                    f"{res.summary} |"
                )

        self.evaluation_md_path.write_text("\n".join(md_lines) + "\n", encoding="utf-8")
        return summary

    def write_usage_report(self) -> dict[str, Any]:
        """Persist evaluation/usage_report.md and evaluation/usage_summary.json from real recorded telemetry."""
        self.audit_service.save_usage_summary()
        u = self.audit_service.usage.to_summary_dict()

        lines = [
            "# AdPilot AI — Model & Token Usage Report",
            "",
            f"- **Generated At (UTC):** {datetime.now(timezone.utc).isoformat()}",
            f"- **Run Source:** `{u['run_source']}`",
            f"- **Provider:** `{u['provider']}`",
            f"- **Model Name:** `{u['model_name']}`",
            f"- **LLM API Calls:** {u['calls']}",
            f"- **Input Tokens:** {u['input_tokens']}",
            f"- **Output Tokens:** {u['output_tokens']}",
            f"- **Total Tokens:** {u['total_tokens']}",
            f"- **Estimated Total Cost (USD):** {u['estimated_cost_usd']}",
            f"- **Requests Processed:** {u['requests_processed']}",
            f"- **Average Tokens per Request:** {u['avg_tokens_per_request']}",
            f"- **Average Cost per Request (USD):** {u['avg_cost_per_request_usd']}",
            "",
            "## Transparency Notes",
            "",
            "- Values reflect only actual recorded model calls during execution; no token or cost figures are fabricated.",
            "- When running in `deterministic` fallback mode (no external LLM API key configured), API calls equal `0` and token counts do not apply.",
            "- If a configured external provider omits token metadata, fields are explicitly marked `unavailable`.",
        ]
        self.usage_report_md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return u

    def read_existing_output_rows(self) -> list[dict[str, Any]]:
        if not self.output_csv_path.exists():
            return []
        with self.output_csv_path.open("r", encoding="utf-8-sig", newline="") as f:
            return [dict(r) for r in csv.DictReader(f)]

    def read_existing_evaluation_summary(self) -> dict[str, Any] | None:
        if not self.evaluation_summary_json_path.exists():
            return None
        try:
            return json.loads(
                self.evaluation_summary_json_path.read_text(encoding="utf-8")
            )
        except json.JSONDecodeError:
            return None
