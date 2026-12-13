"""FastAPI request and response Pydantic schemas."""

from __future__ import annotations

from typing import Any
from pydantic import BaseModel, Field

from app.models.decision_models import (
    CaseDecisionPlan,
    CaseEvaluationResult,
    EvidenceRef,
)


class HealthResponse(BaseModel):
    status: str
    version: str
    dataset_ready: bool
    llm_status: dict[str, Any]


class ChatMessageRequest(BaseModel):
    question: str = Field(..., min_length=1, max_length=4000)
    case_id: str | None = None
    campaign_id: str | None = None
    history: list[dict[str, str]] = Field(default_factory=list)


class ChatMessageResponse(BaseModel):
    answer: str
    case_id: str | None = None
    tools_invoked: list[str] = Field(default_factory=list)
    evidence_refs: list[EvidenceRef] = Field(default_factory=list)
    provider: str
    model: str
    token_usage: dict[str, Any] = Field(default_factory=dict)


class AnalyzeCaseRequest(BaseModel):
    case_id: str
    force_refresh: bool = False


class AnalyzeBatchRequest(BaseModel):
    source: str = Field(default="marketing_requests", pattern="^(marketing_requests|sample_marketing_requests)$")
    limit: int | None = Field(default=None, ge=1)
    write_outputs: bool = True


class OptimizerSimulateRequest(BaseModel):
    case_id: str
    hypothetical_budget_usd: float = Field(..., gt=0)
    hypothetical_protected_limit: float | None = Field(default=None, ge=0)
    excluded_scope_ids: list[str] = Field(default_factory=list)
    excluded_ad_ids: list[str] = Field(default_factory=list)
    allow_low_confidence_exploration: bool = False


class OptimizerSimulateResponse(BaseModel):
    is_simulation: bool = True
    simulation_notice: str = (
        "SIMULATION ONLY — Separate from official submitted recommendations."
    )
    case_id: str
    original_plan: CaseDecisionPlan | None = None
    simulated_plan: CaseDecisionPlan


class EvaluationRunRequest(BaseModel):
    source: str = Field(default="marketing_requests", pattern="^(marketing_requests|sample_marketing_requests)$")
    case_ids: list[str] | None = None


class EvaluationSummaryResponse(BaseModel):
    dataset_ready: bool
    total_cases: int
    evaluated_cases: int
    passed: int
    failed: int
    blocked: int
    evidence_retrieval_accuracy_pct: float
    budget_compliance_pct: float
    protected_metric_compliance_pct: float
    creative_checks_valid_pct: float
    comparison_checks_valid_pct: float
    results: list[CaseEvaluationResult] = Field(default_factory=list)
    status_message: str = ""
