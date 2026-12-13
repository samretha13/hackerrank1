"""Tests for strict as_of cutoff enforcement and metric calculation accuracy."""

from __future__ import annotations

from pathlib import Path

from app.database.repositories import ChallengeRepository
from app.tools.campaign_tools import analyze_campaign_performance
from app.tools.client_tools import retrieve_client_brief_and_constraints
from tests.fixtures.build_synthetic_dataset import create_synthetic_challenge_fixture


def test_post_cutoff_records_excluded_and_metrics_exact(tmp_path: Path) -> None:
    ds = create_synthetic_challenge_fixture(tmp_path)
    repo = ChallengeRepository(ds)
    bundle = repo.get_case_bundle("CASE_RETAIL_01")

    # DEL_POST (2026-10-20) must be excluded because as_of = 2026-10-15
    included_delivs = {d["delivery_id"] for d in bundle["deliveries"]}
    excluded_delivs = {d["delivery_id"] for d in bundle["post_cutoff_excluded"]}
    assert "DEL_1" in included_delivs
    assert "DEL_POST" not in included_delivs
    assert "DEL_POST" in excluded_delivs

    ctx = retrieve_client_brief_and_constraints(repo, "CASE_RETAIL_01", bundle=bundle)
    perf = analyze_campaign_performance(
        repo, "CASE_RETAIL_01", bundle=bundle, client_context=ctx
    )

    by_pair = {(p["scope_id"], p["ad_id"]): p for p in perf["pair_metrics"]}
    # DEL_1: spend=900, fulfilled_orders=45 -> CPO=$20.00, return_rate=2/45=0.044444
    p1 = by_pair[("SC_101", "AD_101")]
    assert p1["spend_usd"] == 900.0
    assert p1["qualifying_outcomes"] == 45
    assert abs(p1["cost_per_confirmed_outcome_usd"] - 20.0) < 1e-4
    assert abs(p1["protected_metric_value"] - (2.0 / 45.0)) < 1e-4
    assert p1["protected_metric_compliant"] is True

    # DEL_2: AD_102 has 6/50 = 12% return_rate > 8% limit -> non-compliant
    p2 = by_pair[("SC_102", "AD_102")]
    assert p2["protected_metric_compliant"] is False
