"""Agents 4 & 5: Comparison Intelligence and Constrained Budget Optimization nodes."""

from __future__ import annotations

from typing import Any

from app.database.repositories import ChallengeRepository
from app.optimizer.budget_optimizer import optimize_budget
from app.tools.comparison_tools import compare_ads_and_tests, design_future_ab_test
from app.tools.evidence_tools import assess_evidence_and_confidence, build_counterfactuals


def run_comparison_intelligence_node(
    state: dict[str, Any], repo: ChallengeRepository
) -> dict[str, Any]:
    """Agent 4: Compare ads, dimensions, languages, and validate completed A/B tests."""
    case_id = str(state["case_id"])
    comp_data = compare_ads_and_tests(
        repo=repo,
        case_id=case_id,
        bundle=state["bundle"],
        client_context=state["client_context"],
        delivery_dims=state["delivery_dims"],
        creative_data=state["creative_data"],
    )

    audit_steps = list(state.get("audit_steps", []))
    audit_steps.append(
        {
            "agent": "Agent 4: Comparison Intelligence",
            "status": "completed",
            "summary": (
                f"Evaluated {len(comp_data.get('comparisons', []))} historical/dimensional comparisons; "
                f"confounded={sum(1 for c in comp_data.get('comparisons', []) if c.confounded)}."
            ),
        }
    )
    return {
        "comparison_data": comp_data,
        "audit_steps": audit_steps,
    }


def run_budget_optimization_node(state: dict[str, Any]) -> dict[str, Any]:
    """Agent 5: Optimize budget under constraints, quantify uncertainty, and propose future tests."""
    case_id = str(state["case_id"])
    bundle = state["bundle"]
    client_ctx = state["client_context"]
    perf_data = state["performance_data"]
    dims = state["delivery_dims"]
    creative_data = state["creative_data"]
    comp_data = state["comparison_data"]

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
    prot_op = client_ctx.get("protected_metric_operator", "<=")

    opt = optimize_budget(
        client_budget_usd=budget_usd,
        primary_objective=client_ctx.get("primary_objective", ""),
        enriched_pairs=dims.get("enriched_pairs", []),
        protected_metric_limit=prot_limit,
        protected_metric_operator=prot_op,
        excluded_scope_ids=set(state.get("excluded_scope_ids", [])),
        excluded_ad_ids=set(state.get("excluded_ad_ids", [])),
        allow_low_confidence_exploration=bool(
            state.get("allow_low_confidence_exploration", False)
        ),
    )

    confidence = assess_evidence_and_confidence(
        bundle=bundle,
        client_context=client_ctx,
        performance_data=perf_data,
        delivery_dims=dims,
        comparisons_data=comp_data,
    )

    future_tests = design_future_ab_test(
        case_id=case_id,
        client_context=client_ctx,
        delivery_dims=dims,
        creative_data=creative_data,
        remaining_budget_after_rollout_usd=opt["unallocated_budget_usd"],
        existing_comparisons=comp_data.get("comparisons", []),
    )
    all_comparisons = list(comp_data.get("comparisons", [])) + future_tests

    counterfactuals = build_counterfactuals(
        client_context=client_ctx,
        allocations=[a.model_dump() for a in opt["allocations"]],
        unallocated_usd=opt["unallocated_budget_usd"],
        confidence=confidence,
        delivery_dims=dims,
    )

    audit_steps = list(state.get("audit_steps", []))
    audit_steps.append(
        {
            "agent": "Agent 5: Budget Optimization",
            "status": "completed",
            "summary": (
                f"Mode={opt['objective_mode']}, solver={opt['solver_status']}, "
                f"allocated=${opt['allocated_total_usd']:,.2f}, "
                f"unallocated=${opt['unallocated_budget_usd']:,.2f}, "
                f"confidence={confidence.overall_label} ({confidence.heuristic_score_0_to_100}/100)."
            ),
        }
    )

    return {
        "optimization_result": opt,
        "confidence": confidence,
        "all_comparisons": all_comparisons,
        "counterfactuals": counterfactuals,
        "audit_steps": audit_steps,
    }
