"""Agents 1 & 2: Client Intelligence and Performance Research nodes."""

from __future__ import annotations

from typing import Any

from app.database.repositories import ChallengeRepository
from app.tools.campaign_tools import analyze_campaign_performance
from app.tools.client_tools import retrieve_client_brief_and_constraints
from app.tools.delivery_tools import inspect_delivery_dimensions


def run_client_intelligence_node(
    state: dict[str, Any], repo: ChallengeRepository
) -> dict[str, Any]:
    """Agent 1: Retrieve brief, primary objective, qualifying outcome, budget, limits, and scopes."""
    case_id = str(state["case_id"])
    source = state.get("source")
    bundle = state.get("bundle") or repo.get_case_bundle(case_id, source=source)
    client_ctx = retrieve_client_brief_and_constraints(repo, case_id, bundle=bundle)

    audit_steps = list(state.get("audit_steps", []))
    audit_steps.append(
        {
            "agent": "Agent 1: Client Intelligence",
            "status": "completed",
            "summary": (
                f"Campaign={client_ctx.get('campaign_id')}, budget=${client_ctx.get('budget_usd', 0.0):,.2f}, "
                f"eligible_scopes={len(client_ctx.get('eligible_scopes', []))}, "
                f"ineligible_scopes={len(client_ctx.get('ineligible_scopes', []))}"
            ),
        }
    )
    return {
        "bundle": bundle,
        "client_context": client_ctx,
        "audit_steps": audit_steps,
    }


def run_performance_research_node(
    state: dict[str, Any], repo: ChallengeRepository
) -> dict[str, Any]:
    """Agent 2: Calculate funnel, qualifying outcomes, cost, and protected metrics pre-cutoff."""
    case_id = str(state["case_id"])
    bundle = state["bundle"]
    client_ctx = state["client_context"]

    perf = analyze_campaign_performance(
        repo, case_id, bundle=bundle, client_context=client_ctx
    )
    dims = inspect_delivery_dimensions(
        repo,
        case_id,
        bundle=bundle,
        client_context=client_ctx,
        performance_data=perf,
    )

    audit_steps = list(state.get("audit_steps", []))
    totals = perf.get("totals", {})
    audit_steps.append(
        {
            "agent": "Agent 2: Performance Research",
            "status": "completed",
            "summary": (
                f"Pre-cutoff deliveries={len(bundle.get('deliveries', []))}, "
                f"excluded_post_cutoff={len(bundle.get('post_cutoff_excluded', []))}, "
                f"spend=${totals.get('spend_usd', 0.0):,.2f}, "
                f"qualifying_outcomes={totals.get('qualifying_outcomes', 0)}, "
                f"CPO=${totals.get('cost_per_confirmed_outcome_usd')}"
            ),
        }
    )
    return {
        "performance_data": perf,
        "delivery_dims": dims,
        "audit_steps": audit_steps,
    }
