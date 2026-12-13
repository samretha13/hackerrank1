"""Agent 1 Tooling: Client brief, objective, budget, protected limit, and scope eligibility."""

from __future__ import annotations

import re
from typing import Any

from app.database.repositories import (
    ChallengeRepository,
    pick_field,
    to_bool,
    to_float,
)
from app.models.decision_models import EvidenceRef


def _parse_question_directives(question: str) -> dict[str, Any]:
    """Extract explicit pricing, per-ad contribution, sample-size floor, and test constraints from request text."""
    q = question or ""
    q_low = q.lower()

    # 1. Per-ad unit contribution e.g. "$22 per qualifying unit for ad_09 and $25 for ad_11"
    per_ad_values: dict[str, float] = {}
    for m in re.finditer(
        r"\$(\d+(?:\.\d+)?)\s*(?:per\s+[a-z\s]+?)?\s+for\s+(ad_\d+)", q, flags=re.I
    ):
        per_ad_values[m.group(2)] = float(m.group(1))
    for m in re.finditer(
        r"(ad_\d+)\s*(?:contribution|is|:)?\s*\$(\d+(?:\.\d+)?)", q, flags=re.I
    ):
        per_ad_values.setdefault(m.group(1), float(m.group(2)))

    # 2. Sample size floor e.g. "Require at least 10 confirmed outcomes"
    min_outcomes = 1
    m_min = re.search(r"at least\s+(\d+)\s+(?:confirmed\s+)?(?:outcomes|orders|downloads|results)", q_low)
    if m_min:
        min_outcomes = int(m_min.group(1))

    # 3. Full-budget exclusive alternative directive ("full-budget alternatives", "Use at most one")
    exclusive_single_arm = (
        "full-budget alternative" in q_low
        or "use at most one" in q_low
        or "at most one" in q_low and "positive net value" in q_low
    )

    # 4. Test arm cost e.g. "$25 of media for each arm" or "$25-per-arm"
    arm_cost: float | None = None
    m_arm = re.search(
        r"\$(\d+(?:\.\d+)?)(?:\s*-?\s*per\s*-?\s*arm|\s+of\s+media\s+for\s+each\s+arm|\s+for\s+each\s+arm|\s+per\s+arm)",
        q_low,
    )
    if m_arm:
        arm_cost = float(m_arm.group(1))

    # 5. Creative / future A/B test prompt flags
    asks_for_test_or_creative = any(
        k in q_low
        for k in (
            "draft a controlled test",
            "propose",
            "follow-up",
            "future test",
            "sketch the two-arm",
            "write a testable",
            "recommend a single opening edit",
            "recommend a creative",
            "experiment",
            "opening shot",
            "video opening",
            "compare cta",
        )
    )

    return {
        "per_ad_outcome_values": per_ad_values,
        "min_confirmed_outcomes": min_outcomes,
        "exclusive_single_arm": exclusive_single_arm,
        "test_arm_cost_usd": arm_cost,
        "asks_for_test_or_creative": asks_for_test_or_creative,
    }


def retrieve_client_brief_and_constraints(
    repo: ChallengeRepository, case_id: str, bundle: dict[str, Any] | None = None
) -> dict[str, Any]:
    """Retrieve and normalize client brief, constraints, and eligible vs ineligible scopes."""
    data = bundle or repo.get_case_bundle(case_id)
    evidence_refs: list[EvidenceRef] = []
    gaps: list[str] = []

    if not data.get("found"):
        gaps.append(f"No marketing request or scopes found for case_id={case_id}.")

    req = data.get("request") or {}
    brief = data.get("brief") or {}
    question = str(data.get("question") or "")
    directives = _parse_question_directives(question)
    uses_pct_scale = "secondary_limit_pct" in req or (
        data.get("protected_metric_limit") is not None
        and float(data["protected_metric_limit"]) > 1.0
    )

    if req:
        summary = (
            f"Budget ${data.get('budget_usd', 0.0):,.2f}, cutoff {data.get('as_of')}, "
            f"objective={data.get('primary_objective')}, "
            f"limit {data.get('protected_metric_name')} {data.get('protected_metric_operator', '<=')} "
            f"{data.get('protected_metric_limit')}{'%' if uses_pct_scale else ''}"
        )
        evidence_refs.append(
            EvidenceRef(
                source_id=str(case_id),
                detail=summary,
                source_db=f"{req.get('_request_source', 'marketing_requests')}.csv",
                source_table="requests",
                record_id=str(case_id),
                case_id=str(case_id),
                campaign_id=data.get("campaign_id"),
                summary=summary,
            )
        )

    if brief:
        brief_desc = (
            f"Objective='{data.get('primary_objective')}', "
            f"QualifyingOutcome='{data.get('qualifying_outcome')}', "
            f"Protected='{data.get('protected_metric_name')}' {data.get('protected_metric_operator', '<=')} {data.get('protected_metric_limit')}"
        )
        evidence_refs.append(
            EvidenceRef(
                source_id=str(data.get("campaign_id") or brief.get("_brief_file", "brief")),
                detail=brief_desc,
                source_db="campaign_briefs",
                source_table=str(brief.get("_brief_file", "brief")),
                record_id=str(data.get("campaign_id") or case_id),
                case_id=str(case_id),
                campaign_id=data.get("campaign_id"),
                summary=brief_desc,
            )
        )
    else:
        gaps.append(
            f"Campaign brief missing for campaign_id={data.get('campaign_id')}."
        )

    if not data.get("primary_objective"):
        gaps.append("Primary objective not specified in request or campaign brief.")
    if not data.get("qualifying_outcome"):
        gaps.append("Qualifying business outcome not specified.")
    if data.get("budget_usd", 0.0) < 0:
        gaps.append("Client budget is negative.")

    eligible_scopes: list[dict[str, Any]] = []
    ineligible_scopes: list[dict[str, Any]] = []

    for scope in data.get("client_scopes", []):
        scope_id = str(pick_field(scope, "scope_id", "id", default="unknown"))
        eligible_raw = pick_field(
            scope, "eligible", "is_eligible", "allowed", "status", default=True
        )
        is_eligible = (
            False
            if str(eligible_raw).strip().lower()
            in {"ineligible", "blocked", "false", "0", "no", "disallowed"}
            else to_bool(eligible_raw, True)
        )
        max_spend = to_float(
            pick_field(
                scope,
                "max_spend_usd",
                "spend_limit_usd",
                "scope_limit_usd",
                "max_budget_usd",
                "spend_cap",
            )
        )
        normalized = {
            "scope_id": scope_id,
            "case_id": str(case_id),
            "campaign_id": str(
                pick_field(scope, "campaign_id", default=data.get("campaign_id") or "")
            ),
            "market": pick_field(scope, "region", "market", "country", "geo"),
            "country": pick_field(scope, "country"),
            "audience": pick_field(scope, "audience", "segment", "target_audience"),
            "audience_language": pick_field(
                scope, "language", "audience_language", "locale"
            ),
            "platform": pick_field(scope, "platform"),
            "placement": pick_field(scope, "channel", "placement", "platform"),
            "device": pick_field(scope, "device"),
            "os": pick_field(scope, "os"),
            "eligible": is_eligible,
            "ineligible_reason": pick_field(
                scope, "ineligible_reason", "restriction_reason", "notes"
            ),
            "scope_spend_limit_usd": max_spend,
            "scope_min_spend_usd": to_float(
                pick_field(scope, "min_spend_usd", "min_budget_usd"), default=0.0
            ),
            "test_arm_a_cost_usd": to_float(
                pick_field(scope, "arm_a_cost_usd", "test_arm_cost_usd")
            )
            or directives["test_arm_cost_usd"],
            "test_arm_b_cost_usd": to_float(
                pick_field(scope, "arm_b_cost_usd", "test_arm_cost_usd")
            )
            or directives["test_arm_cost_usd"],
            "test_one_time_fee_usd": to_float(
                pick_field(scope, "one_time_fee_usd", "setup_fee_usd"), default=0.0
            ),
            "_raw": scope,
        }
        if is_eligible:
            eligible_scopes.append(normalized)
        else:
            ineligible_scopes.append(normalized)

        scope_detail = (
            f"{'Eligible' if is_eligible else 'Ineligible'} placement in "
            f"{normalized['market']} ({normalized['placement']}). Spend cap "
            f"{f'${max_spend:,.2f}' if max_spend is not None else 'unspecified'}."
        )
        evidence_refs.append(
            EvidenceRef(
                source_id=scope_id,
                detail=scope_detail,
                source_db=str(scope.get("_source_db", "case_scopes.sqlite")),
                source_table=str(scope.get("_source_table", "case_scopes")),
                record_id=scope_id,
                case_id=str(case_id),
                campaign_id=data.get("campaign_id"),
                scope_id=scope_id,
                summary=scope_detail,
            )
        )

    if not data.get("client_scopes"):
        gaps.append(f"No client scopes found in case_scopes.sqlite for case_id={case_id}.")
    elif not eligible_scopes:
        gaps.append("All client scopes are marked ineligible; rollout allocation must remain $0.00.")

    return {
        "case_id": str(case_id),
        "client_id": data.get("client_id"),
        "campaign_id": data.get("campaign_id"),
        "as_of": data.get("as_of"),
        "decision_deadline": data.get("decision_deadline") or data.get("deadline"),
        "deadline": data.get("deadline"),
        "question": question,
        "directives": directives,
        "primary_objective": data.get("primary_objective"),
        "qualifying_outcome": data.get("qualifying_outcome"),
        "outcome_value_usd": data.get("outcome_value_usd"),
        "incentive_cost_usd": float(data.get("incentive_cost_usd") or 0.0),
        "budget_usd": float(data.get("budget_usd") or 0.0),
        "protected_metric_name": data.get("protected_metric_name"),
        "protected_metric_operator": data.get("protected_metric_operator", "<="),
        "protected_metric_limit": data.get("protected_metric_limit"),
        "protected_uses_percent_scale": uses_pct_scale,
        "eligible_scopes": eligible_scopes,
        "ineligible_scopes": ineligible_scopes,
        "peer_scopes_count": len(data.get("peer_scopes", [])),
        "evidence_gaps": gaps,
        "evidence_refs": evidence_refs,
    }
