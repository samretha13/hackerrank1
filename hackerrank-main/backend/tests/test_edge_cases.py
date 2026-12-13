"""Additional tests for language localization, video segment timestamps, objective modes, and packaging."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from app.agents.marketing_agent import MarketingAgentOrchestrator
from app.config import Settings
from app.database.repositories import ChallengeRepository
from app.optimizer.budget_optimizer import optimize_budget
from app.services.audit_service import AuditService
from app.services.llm_service import LLMService
from tests.fixtures.build_synthetic_dataset import create_synthetic_challenge_fixture


def test_video_timestamp_citation_and_language_mismatch(tmp_path: Path) -> None:
    ds = create_synthetic_challenge_fixture(tmp_path)

    # Make AD_102 compliant on return_rate so we test video segment & language recommendations directly
    with sqlite3.connect(ds / "secondary_reports.sqlite") as conn:
        conn.execute(
            "UPDATE secondary_metrics SET returned_orders = 2, return_rate = 0.04 WHERE report_id = 'SEC_2'"
        )

    eval_dir = tmp_path / "eval"
    settings = Settings(
        llm_provider="deterministic",
        dataset_dir=str(ds),
        outputs_dir=str(tmp_path / "out"),
        evaluation_dir=str(eval_dir),
    )
    repo = ChallengeRepository(ds)
    audit = AuditService(eval_dir)
    llm = LLMService(settings, audit)
    orch = MarketingAgentOrchestrator(repo, llm, audit)

    plan = orch.analyze_case("CASE_RETAIL_01")
    assert plan.evaluation is not None and plan.evaluation.verdict == "PASS"

    ad102_rec = next(r for r in plan.creative_recommendations if r.ad_id == "AD_102")
    # Scope SC_102 has audience_language="de" while AD_102 has ad_copy_language="en"
    assert ad102_rec.action == "test_new"
    assert any("video_segment_metrics:AD_102@3.0s-8.0s" in ref for ref in ad102_rec.creative_refs)
    assert any("de" in item.lower() for item in [ad102_rec.what_to_change])


def test_optimizer_supports_all_objective_modes() -> None:
    pairs = [
        {
            "scope_id": "S1",
            "ad_id": "A1",
            "eligible": True,
            "market": "US",
            "audience": "All",
            "placement": "feed",
            "spend_usd": 500.0,
            "qualifying_outcomes": 50,
            "net_value_usd": 4000.0,
            "outcome_reports_count": 1,
            "secondary_reports_count": 1,
            "protected_metric_value": 0.03,
            "scope_spend_limit_usd": 3000.0,
            "ad_spend_limit_usd": 3000.0,
        },
        {
            "scope_id": "S2",
            "ad_id": "A2",
            "eligible": True,
            "market": "CA",
            "audience": "All",
            "placement": "search",
            "spend_usd": 500.0,
            "qualifying_outcomes": 25,
            "net_value_usd": 5000.0,
            "outcome_reports_count": 1,
            "secondary_reports_count": 1,
            "protected_metric_value": 0.04,
            "scope_spend_limit_usd": 3000.0,
            "ad_spend_limit_usd": 3000.0,
        },
    ]

    res_vol = optimize_budget(4000.0, "Maximize qualified downloads", pairs, protected_metric_limit=0.08)
    assert res_vol["objective_mode"] == "maximize_confirmed_outcomes"
    assert res_vol["allocated_total_usd"] > 0

    res_val = optimize_budget(4000.0, "Maximize net value and profit", pairs, protected_metric_limit=0.08)
    assert res_val["objective_mode"] == "maximize_net_value"
    assert res_val["allocated_total_usd"] > 0
