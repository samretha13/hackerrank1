"""Core domain models for evidence-based marketing decisions and auditability."""

from __future__ import annotations

from typing import Any, Literal
from pydantic import BaseModel, Field


class EvidenceRef(BaseModel):
    """Exact traceability link back to source database, table, and record IDs."""

    source_id: str | None = None
    detail: str = ""
    source_db: str = ""
    source_table: str = ""
    record_id: str | None = None
    case_id: str | None = None
    campaign_id: str | None = None
    scope_id: str | None = None
    ad_id: str | None = None
    delivery_id: str | None = None
    creative_id: str | None = None
    comparison_id: str | None = None
    report_date: str | None = None
    calculation: str | None = None
    summary: str = ""


class EvidenceConfidence(BaseModel):
    """Explainable confidence assessment (explicitly heuristic, not calibrated probability)."""

    overall_label: Literal["high", "medium", "low", "insufficient"]
    heuristic_score_0_to_100: float = Field(ge=0.0, le=100.0)
    is_calibrated_probability: bool = False
    completeness: float = Field(ge=0.0, le=1.0)
    sample_size_adequacy: float = Field(ge=0.0, le=1.0)
    freshness: float = Field(ge=0.0, le=1.0)
    measurement_consistency: float = Field(ge=0.0, le=1.0)
    comparison_reliability: float = Field(ge=0.0, le=1.0)
    uncertainty_flags: list[str] = Field(default_factory=list)
    explanation: str


class CounterfactualScenario(BaseModel):
    """Explicitly labeled hypothetical scenario showing decision sensitivity."""

    scenario_name: str
    trigger_condition: str
    hypothetical_assumption: str
    impact_on_allocation: str
    impact_on_unallocated_budget: str


class AllocationItem(BaseModel):
    """Single recommended placement/ad budget allocation."""

    scope_id: str
    ad_id: str
    market: str | None = None
    audience: str | None = None
    placement: str | None = None
    allocated_budget_usd: float = Field(ge=0.0)
    expected_outcomes: float = 0.0
    expected_cost_per_outcome_usd: float | None = None
    expected_protected_metric: float | None = None
    confidence_label: str = "medium"
    rationale: str = ""


class DecisionMetricItem(BaseModel):
    """Calculated primary & secondary metrics per ad/scope matching output_json.md."""

    ad_variant_id: str | None = None
    scope_id: str | None = None
    ad_id: str | None = None
    spend_usd: float | None = None
    qualifying_outcomes: int | None = None
    primary_name: str = "cost_per_outcome"
    primary_value: float | None = None
    primary_unit: str = "USD"
    primary_status: str = "confirmed"
    secondary_name: str | None = None
    secondary_value: float | None = None
    secondary_unit: str = "percent"
    secondary_status: str = "unavailable"
    secondary_operator: str = "<="
    secondary_limit: float | None = None
    meets_limit: bool | None = None
    # Backwards-compatible summary fields
    metric_name: str = ""
    value: float | None = None
    unit: str = "count"
    numerator: float | None = None
    denominator: float | None = None
    reporting_window: str | None = None
    protected_limit: float | None = None
    status: str = "observed"


class CreativeBrief(BaseModel):
    """Actionable creative brief when new creative production is recommended."""

    scene: str
    message: str
    headline: str
    cta: str
    language: str = "en"
    opening_hook: str | None = None


class CreativeRecommendationItem(BaseModel):
    """Creative recommendation grounded in inspected copy, image, or video segments."""

    ad_id: str | None = None
    ad_variant_id: str | None = None
    creative_id: str | None = None
    element: str = ""
    proposed_change: str = ""
    reference: str | None = None
    source_id: str | None = None
    action: Literal["retain", "modify", "test_new", "pause"] = "modify"
    what_to_keep: str = ""
    what_to_change: str = ""
    why: str = ""
    supporting_evidence: list[str] = Field(default_factory=list)
    creative_refs: list[str] = Field(default_factory=list)
    expected_primary_metric_improvement: str = ""
    protected_metric_to_monitor: str = ""
    creative_brief: CreativeBrief | None = None


class ComparisonItem(BaseModel):
    """Completed A/B test analysis, cross-dimension comparison, or future test design."""

    comparison_type: Literal[
        "completed_ab_test",
        "ad_vs_ad",
        "creative_version",
        "region",
        "audience",
        "language",
        "placement",
        "proposed_future_ab_test",
    ]
    comparison_id: str | None = None
    status: Literal["analyzed", "completed", "observed_comparison", "proposed", "proposed_future"]
    arms: list[str] = Field(default_factory=list)
    varied: list[str] = Field(default_factory=list)
    held_fixed: list[str] = Field(default_factory=list)
    finding: str | None = None
    decision_rule: str | None = None
    control_arm: str = ""
    variant_arm: str = ""
    what_changed: list[str] = Field(default_factory=list)
    what_stayed_fixed: list[str] = Field(default_factory=list)
    confounded: bool = False
    primary_metric_movement: str | None = None
    secondary_metric_movement: str | None = None
    changes_recommendation: bool = False
    hypothesis: str | None = None
    primary_success_metric: str | None = None
    secondary_safety_metric: str | None = None
    required_evidence: str | None = None
    delivery_and_reporting_duration_days: int | None = None
    arm_a_cost_usd: float | None = None
    arm_b_cost_usd: float | None = None
    one_time_fees_usd: float | None = None
    estimated_test_cost_usd: float | None = None
    remaining_budget_after_rollout_usd: float | None = None
    affordable_within_remaining_budget: bool | None = None
    fits_deadline: bool | None = None
    summary: str = ""


class CheckVerdict(BaseModel):
    """Individual deterministic or AI evaluation check result."""

    check_id: str
    check_name: str
    status: Literal["PASS", "FAIL", "BLOCKED"]
    details: str
    expected: str | None = None
    actual: str | None = None


class CaseEvaluationResult(BaseModel):
    """Independent evaluation verdict for a single marketing request case_id."""

    case_id: str
    verdict: Literal["PASS", "FAIL", "BLOCKED"]
    checks: list[CheckVerdict] = Field(default_factory=list)
    evidence_retrieval_accurate: bool = False
    budget_compliant: bool = False
    protected_metric_compliant: bool = False
    creative_checks_valid: bool = False
    comparison_checks_valid: bool = False
    summary: str = ""


class CaseDecisionPlan(BaseModel):
    """Full decision plan + strict 8 submission fields + explainability metadata."""

    case_id: str
    campaign_id: str | None = None
    client_id: str | None = None
    as_of: str | None = None
    decision_deadline: str | None = None
    client_budget_usd: float = 0.0
    primary_objective: str = ""
    qualifying_outcome: str = ""
    protected_metric_name: str = ""
    protected_metric_operator: str = "<="
    protected_metric_limit: float | None = None

    allocations: list[AllocationItem] = Field(default_factory=list)
    unallocated_budget_usd: float = 0.0
    decision_metrics: list[DecisionMetricItem] = Field(default_factory=list)
    creative_recommendations: list[CreativeRecommendationItem] = Field(default_factory=list)
    comparisons: list[ComparisonItem] = Field(default_factory=list)
    evidence_refs: list[EvidenceRef] = Field(default_factory=list)
    rationale: str = ""

    confidence: EvidenceConfidence
    counterfactuals: list[CounterfactualScenario] = Field(default_factory=list)
    evidence_gaps: list[str] = Field(default_factory=list)
    post_cutoff_excluded_count: int = 0
    evaluation: CaseEvaluationResult | None = None
    audit_steps: list[dict[str, Any]] = Field(default_factory=list)
    is_simulation: bool = False
