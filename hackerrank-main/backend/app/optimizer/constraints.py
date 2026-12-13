"""Constraint validation and candidate feasibility filtering for budget optimization."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.optimizer.forecasting import (
    compute_confidence_haircut,
    compute_diminishing_alpha,
    invert_fulfillment_cap_to_spend,
)


@dataclass
class CandidateArm:
    scope_id: str
    ad_id: str
    market: str
    audience: str
    placement: str
    hist_spend_usd: float
    hist_outcomes: float
    hist_net_value_usd: float
    unit_net_value_usd: float | None
    hist_cpo_usd: float
    protected_metric_value: float | None
    protected_metric_operator: str
    protected_metric_limit: float | None
    alpha: float
    haircut: float
    max_spend_usd: float
    scope_spend_limit_usd: float | None
    ad_spend_limit_usd: float | None
    ad_fulfillment_limit: int | None
    exclusive_single_arm: bool
    confidence_label: str
    reasons: list[str] = field(default_factory=list)


def _passes_protected(val: float | None, operator: str, limit: float | None) -> bool:
    if limit is None:
        return True
    if val is None:
        return False
    op = (operator or "<=").strip()
    if op == ">=":
        return val >= limit - 1e-9
    if op == ">":
        return val > limit
    if op == "<":
        return val < limit
    return val <= limit + 1e-9


def evaluate_candidates(
    client_budget_usd: float,
    enriched_pairs: list[dict[str, Any]],
    protected_metric_limit: float | None,
    protected_metric_operator: str = "<=",
    excluded_scope_ids: set[str] | None = None,
    excluded_ad_ids: set[str] | None = None,
    allow_low_confidence_exploration: bool = False,
) -> tuple[list[CandidateArm], list[dict[str, Any]]]:
    """Filter eligible (scope, ad) pairs and compute hard upper bounds & exclusion reasons."""
    excluded_scopes = excluded_scope_ids or set()
    excluded_ads = excluded_ad_ids or set()

    feasible: list[CandidateArm] = []
    rejected: list[dict[str, Any]] = []

    for pair in enriched_pairs:
        sid = str(pair.get("scope_id", ""))
        aid = str(pair.get("ad_id", ""))
        reasons: list[str] = []

        if sid in excluded_scopes or aid in excluded_ads:
            reasons.append("Excluded by simulation constraint.")
        if pair.get("ad_source") == "peer":
            reasons.append("Peer/competitor ad cannot receive client rollout funds.")
        if not pair.get("eligible", False):
            reasons.append(
                f"Ineligible scope ({pair.get('ineligible_reason') or 'marked ineligible in case_scopes'})."
            )

        primary_status = pair.get("primary_status", "confirmed")
        outcomes = float(pair.get("qualifying_outcomes") or 0.0)
        hist_spend = float(pair.get("spend_usd") or 0.0)
        min_req = int(pair.get("min_confirmed_outcomes_required") or 1)

        if primary_status != "confirmed":
            reasons.append(f"Qualifying outcome report is {primary_status} at cutoff.")
        elif outcomes <= 0 or hist_spend <= 0:
            reasons.append("Zero confirmed qualifying outcomes or zero historical spend in pre-cutoff window.")
        elif outcomes < min_req and not allow_low_confidence_exploration:
            reasons.append(
                f"Confirmed outcomes ({int(outcomes)}) below required floor ({min_req})."
            )

        prot_status = pair.get("secondary_status", "confirmed")
        prot_val = pair.get("protected_metric_value")
        prot_op = pair.get("protected_metric_operator") or protected_metric_operator

        if protected_metric_limit is not None:
            if prot_status != "confirmed" or prot_val is None:
                if not allow_low_confidence_exploration:
                    reasons.append(
                        f"Protected metric report is {prot_status} at cutoff; cannot verify {prot_op} {protected_metric_limit}."
                    )
            elif not _passes_protected(prot_val, prot_op, protected_metric_limit):
                reasons.append(
                    f"Protected metric {prot_val:.4g} fails guardrail ({prot_op} {protected_metric_limit:.4g})."
                )

        if reasons:
            rejected.append(
                {
                    "scope_id": sid,
                    "ad_id": aid,
                    "market": pair.get("market"),
                    "placement": pair.get("placement"),
                    "reasons": reasons,
                }
            )
            continue

        alpha = compute_diminishing_alpha(int(outcomes), hist_spend)
        haircut = 1.0  # Confirmed settled reports matching objective & guardrail

        bounds: list[float] = [float(client_budget_usd)]
        bound_notes: list[str] = []

        scope_cap = pair.get("scope_spend_limit_usd")
        if scope_cap is not None:
            bounds.append(max(0.0, float(scope_cap)))
            bound_notes.append(f"scope_limit=${float(scope_cap):,.2f}")

        ad_cap = pair.get("ad_spend_limit_usd")
        if ad_cap is not None:
            bounds.append(max(0.0, float(ad_cap)))
            bound_notes.append(f"ad_limit=${float(ad_cap):,.2f}")

        fulfill_cap = pair.get("ad_fulfillment_limit")
        if fulfill_cap is not None:
            # Linear empirical capacity bound: remaining_capacity * hist_cpo
            hist_cpo = hist_spend / outcomes
            cap_spend = float(fulfill_cap) * hist_cpo
            bounds.append(max(0.0, cap_spend))
            bound_notes.append(f"remaining_capacity={fulfill_cap} (~${cap_spend:,.2f})")

        max_spend = round(max(0.0, min(bounds)), 2)
        if max_spend <= 0:
            rejected.append(
                {
                    "scope_id": sid,
                    "ad_id": aid,
                    "market": pair.get("market"),
                    "placement": pair.get("placement"),
                    "reasons": ["Effective spend limit is $0.00 (scope or ad cap exhausted)."],
                }
            )
            continue

        conf_label = "high" if outcomes >= 15 else ("medium" if outcomes >= 8 else "low")

        feasible.append(
            CandidateArm(
                scope_id=sid,
                ad_id=aid,
                market=str(pair.get("market") or "unknown"),
                audience=str(pair.get("audience") or "unknown"),
                placement=str(pair.get("placement") or "unknown"),
                hist_spend_usd=hist_spend,
                hist_outcomes=outcomes,
                hist_net_value_usd=float(pair.get("net_value_usd") or 0.0),
                unit_net_value_usd=pair.get("unit_net_value_usd"),
                hist_cpo_usd=hist_spend / outcomes,
                protected_metric_value=prot_val,
                protected_metric_operator=prot_op,
                protected_metric_limit=protected_metric_limit,
                alpha=alpha,
                haircut=haircut,
                max_spend_usd=max_spend,
                scope_spend_limit_usd=float(scope_cap) if scope_cap is not None else None,
                ad_spend_limit_usd=float(ad_cap) if ad_cap is not None else None,
                ad_fulfillment_limit=int(fulfill_cap) if fulfill_cap is not None else None,
                exclusive_single_arm=bool(pair.get("exclusive_single_arm", False)),
                confidence_label=conf_label,
                reasons=bound_notes,
            )
        )

    return feasible, rejected
