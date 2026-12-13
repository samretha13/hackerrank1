"""Aggregate compliance and accuracy metrics across evaluated cases."""

from __future__ import annotations

from typing import Any

from app.models.decision_models import CaseEvaluationResult
from app.models.schemas import EvaluationSummaryResponse


def summarize_evaluation_results(
    results: list[CaseEvaluationResult],
    total_cases: int,
    dataset_ready: bool,
    status_message: str = "",
) -> EvaluationSummaryResponse:
    evaluated = len(results)
    passed = sum(1 for r in results if r.verdict == "PASS")
    failed = sum(1 for r in results if r.verdict == "FAIL")
    blocked = sum(1 for r in results if r.verdict == "BLOCKED")

    def _pct(count: int) -> float:
        return round((count / evaluated) * 100.0, 2) if evaluated > 0 else 0.0

    return EvaluationSummaryResponse(
        dataset_ready=dataset_ready,
        total_cases=total_cases,
        evaluated_cases=evaluated,
        passed=passed,
        failed=failed,
        blocked=blocked,
        evidence_retrieval_accuracy_pct=_pct(
            sum(1 for r in results if r.evidence_retrieval_accurate)
        ),
        budget_compliance_pct=_pct(
            sum(1 for r in results if r.budget_compliant)
        ),
        protected_metric_compliance_pct=_pct(
            sum(1 for r in results if r.protected_metric_compliant)
        ),
        creative_checks_valid_pct=_pct(
            sum(1 for r in results if r.creative_checks_valid)
        ),
        comparison_checks_valid_pct=_pct(
            sum(1 for r in results if r.comparison_checks_valid)
        ),
        results=results,
        status_message=status_message,
    )
