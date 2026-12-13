"""Tests for NumPy/SciPy constrained budget optimization and safety guardrails."""

from __future__ import annotations

from pathlib import Path

from app.database.repositories import ChallengeRepository
from app.optimizer.budget_optimizer import optimize_budget
from app.tools.campaign_tools import analyze_campaign_performance
from app.tools.client_tools import retrieve_client_brief_and_constraints
from app.tools.delivery_tools import inspect_delivery_dimensions
from tests.fixtures.build_synthetic_dataset import create_synthetic_challenge_fixture


def test_optimizer_blocks_ineligible_and_protected_breach_and_leaves_unallocated(tmp_path: Path) -> None:
    ds = create_synthetic_challenge_fixture(tmp_path)
    repo = ChallengeRepository(ds)
    bundle = repo.get_case_bundle("CASE_RETAIL_01")
    ctx = retrieve_client_brief_and_constraints(repo, "CASE_RETAIL_01", bundle=bundle)
    perf = analyze_campaign_performance(repo, "CASE_RETAIL_01", bundle=bundle, client_context=ctx)
    dims = inspect_delivery_dimensions(repo, "CASE_RETAIL_01", bundle=bundle, client_context=ctx, performance_data=perf)

    opt = optimize_budget(
        client_budget_usd=5000.0,
        primary_objective=ctx["primary_objective"],
        enriched_pairs=dims["enriched_pairs"],
        protected_metric_limit=0.08,
    )

    alloc_map = {(a.scope_id, a.ad_id): a.allocated_budget_usd for a in opt["allocations"]}
    # SC_103 is ineligible -> $0
    assert ("SC_103", "AD_103") not in alloc_map
    # SC_102 / AD_102 breaches return_rate 12% > 8% -> $0
    assert ("SC_102", "AD_102") not in alloc_map
    # Only SC_101 / AD_101 is feasible, capped at min(scope_limit=2500, ad_limit=2200)
    assert ("SC_101", "AD_101") in alloc_map
    assert alloc_map[("SC_101", "AD_101")] <= 2200.0
    assert abs(opt["allocated_total_usd"] + opt["unallocated_budget_usd"] - 5000.0) < 0.02
    assert opt["unallocated_budget_usd"] >= 2800.0
