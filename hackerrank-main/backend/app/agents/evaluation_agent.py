"""Agent 7: Independent Evaluator node inspecting plan validity and compliance."""

from __future__ import annotations

from typing import Any

from app.evaluation.evaluator import IndependentEvaluator
from app.models.decision_models import CaseDecisionPlan, EvidenceRef


def _deduplicate_refs(refs: list[EvidenceRef]) -> list[EvidenceRef]:
    seen: set[tuple[str, str, str | None]] = set()
    unique: list[EvidenceRef] = []
    for ref in refs:
        key = (ref.source_id or ref.source_db, ref.source_table, ref.record_id)
        if key not in seen:
            seen.add(key)
            unique.append(ref)
    return unique


def assemble_case_plan(state: dict[str, Any]) -> CaseDecisionPlan:
    """Assemble structured CaseDecisionPlan from workflow state."""
    client_ctx = state["client_context"]
    perf = state["performance_data"]
    creative_data = state["creative_data"]
    comp_data = state["comparison_data"]
    opt = state["optimization_result"]
    confidence = state["confidence"]

    budget_usd = float(
        state.get("override_budget_usd")
        if state.get("override_budget_usd") is not None
        else client_ctx.get("budget_usd", 0.0)
    )
    prot_limit = (
        state.get("override_protected_limit")
        if state.get("override_protected_limit") is not None
        else client_ctx.get("protected_metric_limit")
    )

    all_refs = _deduplicate_refs(
        list(client_ctx.get("evidence_refs", []))
        + list(perf.get("evidence_refs", []))
        + list(state["delivery_dims"].get("evidence_refs", []))
        + list(creative_data.get("evidence_refs", []))
        + list(comp_data.get("evidence_refs", []))
    )

    evidence_gaps = sorted(
        set(
            list(client_ctx.get("evidence_gaps", []))
            + list(perf.get("evidence_gaps", []))
            + list(creative_data.get("inspection_warnings", []))
            + list(comp_data.get("ab_warnings", []))
        )
    )

    rationale_text = state.get("synthesized_rationale") or _build_deterministic_rationale(
        client_ctx=client_ctx,
        budget_usd=budget_usd,
        opt=opt,
        confidence=confidence,
        evidence_gaps=evidence_gaps,
        all_comparisons=state.get("all_comparisons", []),
    )

    return CaseDecisionPlan(
        case_id=str(state["case_id"]),
        campaign_id=client_ctx.get("campaign_id"),
        client_id=client_ctx.get("client_id"),
        as_of=client_ctx.get("as_of"),
        decision_deadline=client_ctx.get("decision_deadline"),
        client_budget_usd=round(budget_usd, 2),
        primary_objective=client_ctx.get("primary_objective") or "",
        qualifying_outcome=client_ctx.get("qualifying_outcome") or "",
        protected_metric_name=client_ctx.get("protected_metric_name") or "",
        protected_metric_operator=client_ctx.get("protected_metric_operator", "<="),
        protected_metric_limit=prot_limit,
        allocations=opt.get("allocations", []),
        unallocated_budget_usd=round(opt.get("unallocated_budget_usd", budget_usd), 2),
        decision_metrics=perf.get("decision_metrics", []),
        creative_recommendations=state.get("creative_recommendations", []),
        comparisons=state.get("all_comparisons", []),
        evidence_refs=all_refs,
        rationale=rationale_text,
        confidence=confidence,
        counterfactuals=state.get("counterfactuals", []),
        evidence_gaps=evidence_gaps,
        post_cutoff_excluded_count=perf.get("post_cutoff_excluded_count", 0),
        audit_steps=state.get("audit_steps", []),
        is_simulation=bool(state.get("is_simulation", False)),
    )


def _build_deterministic_rationale(
    client_ctx: dict[str, Any],
    budget_usd: float,
    opt: dict[str, Any],
    confidence: Any,
    evidence_gaps: list[str],
    all_comparisons: list[Any],
) -> str:
    allocs = opt.get("allocations", [])
    unalloc = opt.get("unallocated_budget_usd", budget_usd)
    alloc_tot = opt.get("allocated_total_usd", 0.0)
    prot_op = client_ctx.get("protected_metric_operator", "<=")
    pct_suffix = "%" if client_ctx.get("protected_uses_percent_scale") else ""
    parts: list[str] = [
        (
            f"Objective: {client_ctx.get('primary_objective') or 'unspecified'} "
            f"(qualifying outcome: {client_ctx.get('qualifying_outcome') or 'unspecified'}; "
            f"protected guardrail: {client_ctx.get('protected_metric_name') or 'none'} {prot_op} "
            f"{client_ctx.get('protected_metric_limit')}{pct_suffix})."
        ),
        (
            f"From ${budget_usd:,.2f} budget (as_of={client_ctx.get('as_of')}), "
            f"allocate ${alloc_tot:,.2f} across {len(allocs)} eligible placement(s) "
            f"and keep ${unalloc:,.2f} unallocated."
        ),
    ]
    if allocs:
        top_desc = "; ".join(
            f"{a.scope_id}/{a.ad_id}=${a.allocated_budget_usd:,.2f} (CPO=${a.expected_cost_per_outcome_usd})"
            for a in allocs[:4]
        )
        parts.append(f"Funded: {top_desc}.")
    else:
        parts.append("No eligible placements satisfied settled outcome and protected-metric limits at cutoff.")

    rejected = opt.get("rejected_candidates", [])
    if rejected:
        rej_summary = "; ".join(
            f"{r['scope_id']}/{r['ad_id']}: {r['reasons'][0]}" for r in rejected[:3]
        )
        parts.append(f"Excluded: {rej_summary}.")

    future_tests = [c for c in all_comparisons if getattr(c, "status", None) in ("proposed", "proposed_future")]
    if future_tests:
        ft = future_tests[0]
        parts.append(
            f"Proposed follow-up test ({f'cost ${ft.estimated_test_cost_usd:,.2f}, ' if ft.estimated_test_cost_usd else ''}"
            f"separate from rollout reserve): {ft.decision_rule or ft.hypothesis}"
        )

    if evidence_gaps:
        parts.append("Notes: " + " | ".join(evidence_gaps[:2]))
    return " ".join(parts)


def run_independent_evaluation_node(
    state: dict[str, Any], evaluator: IndependentEvaluator
) -> dict[str, Any]:
    """Agent 7: Independently audit assembled plan against raw DB records."""
    plan = assemble_case_plan(state)
    if state.get("is_simulation"):
        verdict = evaluator.evaluate_case(
            plan, source=state.get("source"), run_ai_qualitative_check=False
        )
        plan.evaluation = verdict
        return {"plan": plan, "evaluation_result": verdict}

    run_ai = bool(state.get("run_ai_evaluator", False))
    verdict = evaluator.evaluate_case(
        plan, source=state.get("source"), run_ai_qualitative_check=run_ai
    )
    plan.evaluation = verdict

    audit_steps = list(state.get("audit_steps", []))
    audit_steps.append(
        {
            "agent": "Agent 7: Independent Evaluator",
            "status": verdict.verdict,
            "summary": verdict.summary,
        }
    )
    plan.audit_steps = audit_steps
    return {
        "plan": plan,
        "evaluation_result": verdict,
        "audit_steps": audit_steps,
    }
