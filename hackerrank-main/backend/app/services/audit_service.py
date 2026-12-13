"""Decision audit logging and real model/token usage tracking."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


# Reference per-1M token USD pricing (used only when provider reports real token counts)
MODEL_PRICING_PER_1M_USD: dict[str, tuple[float, float]] = {
    "gemini-2.5-flash": (0.15, 0.60),
    "gemini-2.5-pro": (1.25, 10.00),
    "gemini-2.0-flash": (0.10, 0.40),
    "gemini-1.5-flash": (0.075, 0.30),
    "gemini-1.5-pro": (1.25, 5.00),
    "gpt-4o-mini": (0.15, 0.60),
    "gpt-4o": (2.50, 10.00),
    "gpt-4.1-mini": (0.40, 1.60),
}


@dataclass
class UsageTracker:
    """Tracks actual LLM API calls, token counts, and estimated cost."""

    provider: str = "deterministic"
    model_name: str = "rule-scipy-engine"
    calls: int = 0
    input_tokens: int | None = 0
    output_tokens: int | None = 0
    total_tokens: int | None = 0
    tokens_available: bool = True
    estimated_cost_usd: float | None = 0.0
    requests_processed: int = 0
    run_source: str = "idle"
    started_at: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )
    last_updated_at: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )
    events: list[dict[str, Any]] = field(default_factory=list)

    def reset_for_run(self, provider: str, model_name: str, run_source: str) -> None:
        self.provider = provider
        self.model_name = model_name
        self.calls = 0
        self.input_tokens = 0
        self.output_tokens = 0
        self.total_tokens = 0
        self.tokens_available = provider != "deterministic"
        self.estimated_cost_usd = 0.0 if provider != "deterministic" else 0.0
        self.requests_processed = 0
        self.run_source = run_source
        self.started_at = datetime.now(timezone.utc).isoformat()
        self.last_updated_at = self.started_at
        self.events.clear()

    def record_llm_call(
        self,
        provider: str,
        model_name: str,
        input_tokens: int | None,
        output_tokens: int | None,
        total_tokens: int | None,
        case_id: str | None = None,
        purpose: str = "agent_step",
    ) -> None:
        self.provider = provider
        self.model_name = model_name
        self.calls += 1
        self.last_updated_at = datetime.now(timezone.utc).isoformat()

        if input_tokens is None or output_tokens is None:
            self.tokens_available = False
            self.input_tokens = None
            self.output_tokens = None
            self.total_tokens = None
            self.estimated_cost_usd = None
        else:
            self.input_tokens = (self.input_tokens or 0) + int(input_tokens)
            self.output_tokens = (self.output_tokens or 0) + int(output_tokens)
            computed_total = (
                int(total_tokens)
                if total_tokens is not None
                else int(input_tokens) + int(output_tokens)
            )
            self.total_tokens = (self.total_tokens or 0) + computed_total

            pricing = MODEL_PRICING_PER_1M_USD.get(model_name)
            if pricing is not None:
                in_rate, out_rate = pricing
                call_cost = (int(input_tokens) / 1_000_000.0) * in_rate + (
                    int(output_tokens) / 1_000_000.0
                ) * out_rate
                self.estimated_cost_usd = round(
                    (self.estimated_cost_usd or 0.0) + call_cost, 6
                )
            else:
                self.estimated_cost_usd = None

        self.events.append(
            {
                "timestamp": self.last_updated_at,
                "case_id": case_id,
                "purpose": purpose,
                "provider": provider,
                "model_name": model_name,
                "input_tokens": input_tokens,
                "output_tokens": output_tokens,
                "total_tokens": total_tokens,
            }
        )

    def to_summary_dict(self) -> dict[str, Any]:
        req_count = self.requests_processed
        avg_tokens: float | None = None
        avg_cost: float | None = None
        if req_count > 0 and self.tokens_available and self.total_tokens is not None:
            avg_tokens = round(self.total_tokens / req_count, 2)
        if req_count > 0 and self.estimated_cost_usd is not None:
            avg_cost = round(self.estimated_cost_usd / req_count, 6)

        return {
            "provider": self.provider,
            "model_name": self.model_name,
            "calls": self.calls,
            "input_tokens": self.input_tokens if self.tokens_available else "unavailable",
            "output_tokens": self.output_tokens if self.tokens_available else "unavailable",
            "total_tokens": self.total_tokens if self.tokens_available else "unavailable",
            "estimated_cost_usd": (
                self.estimated_cost_usd
                if self.estimated_cost_usd is not None
                else "unavailable"
            ),
            "requests_processed": req_count,
            "avg_tokens_per_request": (
                avg_tokens if avg_tokens is not None else "unavailable"
            ),
            "avg_cost_per_request_usd": (
                avg_cost if avg_cost is not None else "unavailable"
            ),
            "run_source": self.run_source,
            "started_at": self.started_at,
            "last_updated_at": self.last_updated_at,
        }


class AuditService:
    """Persists decision audit trails and usage telemetry."""

    def __init__(self, evaluation_dir: Path) -> None:
        self.evaluation_dir = evaluation_dir
        self.usage = UsageTracker()
        self._audit_records: dict[str, dict[str, Any]] = {}

    @property
    def audit_log_path(self) -> Path:
        self.evaluation_dir.mkdir(parents=True, exist_ok=True)
        return self.evaluation_dir / "decision_audit_log.json"

    @property
    def usage_json_path(self) -> Path:
        self.evaluation_dir.mkdir(parents=True, exist_ok=True)
        return self.evaluation_dir / "usage_summary.json"

    def record_case_audit(
        self,
        case_id: str,
        steps: list[dict[str, Any]],
        evidence_refs: list[dict[str, Any]],
        verdict: str | None = None,
    ) -> None:
        self._audit_records[str(case_id)] = {
            "case_id": str(case_id),
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "verdict": verdict,
            "steps": steps,
            "evidence_ref_count": len(evidence_refs),
            "evidence_refs": evidence_refs[:50],
        }

    def save_audit_log(self) -> Path:
        payload = {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "cases_logged": len(self._audit_records),
            "records": list(self._audit_records.values()),
        }
        self.audit_log_path.write_text(
            json.dumps(payload, indent=2, default=str), encoding="utf-8"
        )
        return self.audit_log_path

    def save_usage_summary(self) -> Path:
        summary = self.usage.to_summary_dict()
        self.usage_json_path.write_text(
            json.dumps(summary, indent=2, default=str), encoding="utf-8"
        )
        return self.usage_json_path

    def get_audit_records(self) -> list[dict[str, Any]]:
        if self._audit_records:
            return list(self._audit_records.values())
        if self.audit_log_path.exists():
            try:
                data = json.loads(self.audit_log_path.read_text(encoding="utf-8"))
                return data.get("records", [])
            except json.JSONDecodeError:
                return []
        return []
