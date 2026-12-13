"""Tests for the 7-agent LangGraph orchestrator, creative inspection, A/B analysis, and chat tools."""

from __future__ import annotations

from pathlib import Path

from app.agents.marketing_agent import MarketingAgentOrchestrator
from app.config import Settings
from app.database.repositories import ChallengeRepository
from app.services.audit_service import AuditService
from app.services.llm_service import LLMService
from tests.fixtures.build_synthetic_dataset import create_synthetic_challenge_fixture


def test_langgraph_pipeline_and_creative_inspection(tmp_path: Path) -> None:
    ds = create_synthetic_challenge_fixture(tmp_path)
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
    assert plan.case_id == "CASE_RETAIL_01"
    assert plan.evaluation is not None
    assert plan.evaluation.verdict == "PASS"
    assert plan.confidence.is_calibrated_probability is False
    assert plan.post_cutoff_excluded_count >= 1

    # Confounded A/B test AB_1 must be flagged as confounded=True
    ab_comps = [c for c in plan.comparisons if c.comparison_id == "AB_1"]
    assert len(ab_comps) == 1
    assert ab_comps[0].confounded is True

    # Future proposed test cost must be separate from unallocated_budget_usd
    future_tests = [c for c in plan.comparisons if c.status in ("proposed", "proposed_future")]
    assert len(future_tests) == 1
    ft = future_tests[0]
    assert ft.remaining_budget_after_rollout_usd == plan.unallocated_budget_usd
    assert abs(ft.estimated_test_cost_usd - (ft.arm_a_cost_usd + ft.arm_b_cost_usd + ft.one_time_fees_usd)) < 0.02

    # Missing video media warning must be logged honestly (never claiming missing_video.mp4 was inspected)
    assert any("missing_video.mp4" in gap for gap in plan.evidence_gaps)

    # Chat strategist tool invocation test
    chat_res = orch.chat("Why was this campaign left partially unallocated?", case_id="CASE_RETAIL_01")
    assert "get_client_brief_tool" in chat_res["tools_invoked"]
    assert "optimize_and_explain_plan_tool" in chat_res["tools_invoked"]
    assert len(chat_res["evidence_refs"]) > 0
