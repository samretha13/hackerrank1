"""Tests for independent 15-check evaluator, BLOCKED verdicts, and strict CSV output schema."""

from __future__ import annotations

from pathlib import Path

from app.agents.marketing_agent import MarketingAgentOrchestrator
from app.config import Settings
from app.database.repositories import ChallengeRepository
from app.evaluation.validation import REQUIRED_OUTPUT_COLUMNS, validate_output_csv_file
from app.services.audit_service import AuditService
from app.services.llm_service import LLMService
from app.services.report_service import ReportService
from tests.fixtures.build_synthetic_dataset import create_synthetic_challenge_fixture


def test_output_csv_schema_and_blocked_case_verdict(tmp_path: Path) -> None:
    ds = create_synthetic_challenge_fixture(tmp_path)
    out_dir = tmp_path / "outputs"
    eval_dir = tmp_path / "evaluation"
    settings = Settings(
        llm_provider="deterministic",
        dataset_dir=str(ds),
        outputs_dir=str(out_dir),
        evaluation_dir=str(eval_dir),
    )
    repo = ChallengeRepository(ds)
    audit = AuditService(eval_dir)
    llm = LLMService(settings, audit)
    orch = MarketingAgentOrchestrator(repo, llm, audit)
    reports = ReportService(repo, audit, out_dir, eval_dir)

    p1 = orch.analyze_case("CASE_RETAIL_01")
    p2 = orch.analyze_case("CASE_EMPTY_02")

    assert p1.evaluation is not None and p1.evaluation.verdict == "PASS"
    # CASE_EMPTY_02 has zero deliveries or ads -> MUST be BLOCKED, never PASS!
    assert p2.evaluation is not None and p2.evaluation.verdict == "BLOCKED"
    assert p2.unallocated_budget_usd == 3000.0

    # Test strict tamper detection: corrupt p1 budget arithmetic and confirm evaluator catches FAIL
    tampered = p1.model_copy(deep=True)
    tampered.unallocated_budget_usd = 0.0
    bad_verdict = orch.evaluator.evaluate_case(tampered)
    assert bad_verdict.verdict == "FAIL"
    assert bad_verdict.budget_compliant is False

    write_res = reports.write_output_csv(
        [p1, p2], expected_case_ids=["CASE_RETAIL_01", "CASE_EMPTY_02"]
    )
    assert write_res["validation"]["valid"] is True

    check = validate_output_csv_file(
        out_dir / "output.csv",
        expected_case_ids=["CASE_RETAIL_01", "CASE_EMPTY_02"],
        expected_columns=REQUIRED_OUTPUT_COLUMNS,
    )
    assert check["valid"] is True
    assert check["row_count"] == 2
