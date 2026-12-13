"""Agent 2/4 Tooling: Audience, market, placement, language, and per-(scope, ad) limit dimensions."""

from __future__ import annotations

import re
from collections import defaultdict
from datetime import date
from typing import Any

from app.database.repositories import (
    ChallengeRepository,
    extract_record_date,
    pick_field,
    to_float,
    to_int,
)
from app.models.decision_models import EvidenceRef


def _extract_contribution_from_reason(reason: str | None) -> float | None:
    if not reason:
        return None
    m = re.search(
        r"contribution\s+(?:is\s*)?\$(\d+(?:\.\d+)?)\s*(?:per\s+qualifying)?",
        reason,
        flags=re.I,
    )
    if m:
        return float(m.group(1))
    return None


def inspect_delivery_dimensions(
    repo: ChallengeRepository,
    case_id: str,
    bundle: dict[str, Any] | None = None,
    client_context: dict[str, Any] | None = None,
    performance_data: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Break down delivery results by market, audience, placement, language, and (scope, ad) limits."""
    data = bundle or repo.get_case_bundle(case_id)
    scopes_by_id = {
        str(s["scope_id"]): s
        for s in (
            (client_context or {}).get("eligible_scopes", [])
            + (client_context or {}).get("ineligible_scopes", [])
        )
    }
    ads_by_id = {
        str(pick_field(a, "ad_id")): a
        for a in data.get("client_ads", [])
        if pick_field(a, "ad_id") is not None
    }

    # Index latest ad_limits per (scope_id, ad_id) and fallback per ad_id
    pair_limits_raw: dict[tuple[str, str], tuple[tuple[date, str], dict[str, Any]]] = {}
    ad_only_limits: dict[str, dict[str, Any]] = {}
    evidence_refs: list[EvidenceRef] = []

    for lim in data.get("ad_limits", []):
        aid = str(pick_field(lim, "ad_id", default=""))
        sid = pick_field(lim, "scope_id")
        if not aid:
            continue
        dt_val, raw_dt = extract_record_date(lim)
        lim_id = str(pick_field(lim, "limit_id", default=lim.get("_source_rowid")))
        reason = str(pick_field(lim, "reason", default=""))
        parsed_lim = {
            "limit_id": lim_id,
            "scope_id": str(sid) if sid is not None else None,
            "ad_id": aid,
            "max_spend_usd": to_float(
                pick_field(
                    lim,
                    "max_spend_usd",
                    "spend_limit_usd",
                    "budget_limit_usd",
                    "ad_limit_usd",
                )
            ),
            "fulfillment_limit": to_int(
                pick_field(
                    lim,
                    "remaining_capacity",
                    "fulfillment_limit",
                    "max_fulfillments",
                    "max_orders",
                    "capacity_limit",
                )
            ),
            "min_spend_usd": to_float(pick_field(lim, "min_spend_usd"), default=0.0),
            "unit_contribution_usd": _extract_contribution_from_reason(reason),
            "reason": reason,
            "_raw": lim,
        }
        if sid is not None:
            key = (str(sid), aid)
            sort_key = (dt_val or date.min, lim_id)
            if key not in pair_limits_raw or sort_key > pair_limits_raw[key][0]:
                pair_limits_raw[key] = (sort_key, parsed_lim)
        else:
            ad_only_limits[aid] = parsed_lim

        evidence_refs.append(
            EvidenceRef(
                source_id=lim_id,
                detail=f"Ad limit ({sid or 'all'}/{aid}): max_spend={parsed_lim['max_spend_usd']}, remaining_cap={parsed_lim['fulfillment_limit']}. {reason}".strip(),
                source_db=str(lim.get("_source_db", "ad_limits.sqlite")),
                source_table=str(lim.get("_source_table", "ad_limits")),
                record_id=lim_id,
                case_id=str(case_id),
                campaign_id=data.get("campaign_id"),
                scope_id=str(sid) if sid is not None else None,
                ad_id=aid,
                report_date=raw_dt,
                summary=reason or f"Ad limit for {aid}: max_spend={parsed_lim['max_spend_usd']}",
            )
        )

    pair_limits = {k: v[1] for k, v in pair_limits_raw.items()}
    directives = (client_context or {}).get("directives") or {}
    per_ad_directive_vals = directives.get("per_ad_outcome_values") or {}
    req_outcome_val = (client_context or {}).get("outcome_value_usd")
    req_incentive = float((client_context or {}).get("incentive_cost_usd") or 0.0)
    min_outcomes_req = int(directives.get("min_confirmed_outcomes") or 1)
    exclusive_single_arm = bool(directives.get("exclusive_single_arm", False))

    by_market: dict[str, dict[str, float]] = defaultdict(
        lambda: {"spend_usd": 0.0, "qualifying_outcomes": 0.0, "impressions": 0.0, "clicks": 0.0}
    )
    by_placement: dict[str, dict[str, float]] = defaultdict(
        lambda: {"spend_usd": 0.0, "qualifying_outcomes": 0.0, "impressions": 0.0, "clicks": 0.0}
    )
    by_audience: dict[str, dict[str, float]] = defaultdict(
        lambda: {"spend_usd": 0.0, "qualifying_outcomes": 0.0, "impressions": 0.0, "clicks": 0.0}
    )
    by_language: dict[str, dict[str, float]] = defaultdict(
        lambda: {"spend_usd": 0.0, "qualifying_outcomes": 0.0, "impressions": 0.0, "clicks": 0.0}
    )

    enriched_pairs: list[dict[str, Any]] = []
    for pair in (performance_data or {}).get("pair_metrics", []):
        sid = pair["scope_id"]
        aid = pair["ad_id"]
        scope = scopes_by_id.get(sid, {})
        ad = ads_by_id.get(aid, {})
        ad_lim = pair_limits.get((sid, aid)) or ad_only_limits.get(aid) or {}

        market = str(
            scope.get("market") or pick_field(ad, "market", "region", default="unknown")
        )
        audience = str(
            scope.get("audience") or pick_field(ad, "audience", default="unknown")
        )
        placement = str(
            scope.get("placement") or pick_field(ad, "placement", default="unknown")
        )
        ad_copy_lang = str(
            pick_field(
                ad, "ad_copy_language", "copy_language", "language", default="unknown"
            )
        )
        audience_lang = str(
            scope.get("audience_language")
            or pick_field(ad, "audience_language", default="unknown")
        )
        lang_pair = f"copy:{ad_copy_lang} | audience:{audience_lang}"

        for bucket, key in (
            (by_market, market),
            (by_placement, placement),
            (by_audience, audience),
            (by_language, lang_pair),
        ):
            bucket[key]["spend_usd"] += pair["spend_usd"]
            bucket[key]["qualifying_outcomes"] += pair["qualifying_outcomes"]
            bucket[key]["impressions"] += pair["impressions"]
            bucket[key]["clicks"] += pair["clicks"]

        # Resolve per-outcome economic value if net_value applies
        unit_val = (
            ad_lim.get("unit_contribution_usd")
            or per_ad_directive_vals.get(aid)
            or req_outcome_val
        )
        effective_net_unit_val = (
            (float(unit_val) - req_incentive)
            if (unit_val is not None and ad_lim.get("unit_contribution_usd") is not None)
            else (
                float(unit_val) - req_incentive
                if unit_val is not None
                else None
            )
        )
        # Note: in case_36 question states "These amounts already reflect returns and offer credits"
        if aid in per_ad_directive_vals and ad_lim.get("unit_contribution_usd") is None:
            effective_net_unit_val = float(per_ad_directive_vals[aid])

        computed_net_val = (
            round(pair["qualifying_outcomes"] * effective_net_unit_val - pair["spend_usd"], 2)
            if (effective_net_unit_val is not None and pair.get("primary_status") == "confirmed")
            else pair.get("net_value_usd", 0.0)
        )

        ad_source = str(pick_field(ad, "ad_source", default="campaign")).lower()

        enriched_pairs.append(
            {
                **pair,
                "ad_source": ad_source,
                "eligible": bool(scope.get("eligible", False)) and ad_source != "peer",
                "ineligible_reason": scope.get("ineligible_reason"),
                "market": market,
                "audience": audience,
                "placement": placement,
                "ad_copy_language": ad_copy_lang,
                "audience_language": audience_lang,
                "scope_spend_limit_usd": scope.get("scope_spend_limit_usd"),
                "ad_spend_limit_usd": ad_lim.get("max_spend_usd"),
                "ad_fulfillment_limit": ad_lim.get("fulfillment_limit"),
                "ad_limit_reason": ad_lim.get("reason"),
                "unit_net_value_usd": effective_net_unit_val,
                "net_value_usd": computed_net_val,
                "min_confirmed_outcomes_required": min_outcomes_req,
                "exclusive_single_arm": exclusive_single_arm,
            }
        )

    def _finalize_dim(mapping: dict[str, dict[str, float]]) -> list[dict[str, Any]]:
        rows = []
        for dim_val, vals in sorted(mapping.items()):
            outcomes = vals["qualifying_outcomes"]
            spend = vals["spend_usd"]
            rows.append(
                {
                    "dimension": dim_val,
                    "spend_usd": round(spend, 2),
                    "qualifying_outcomes": int(outcomes),
                    "impressions": int(vals["impressions"]),
                    "clicks": int(vals["clicks"]),
                    "cost_per_outcome_usd": round(spend / outcomes, 4) if outcomes > 0 else None,
                }
            )
        return rows

    return {
        "case_id": str(case_id),
        "enriched_pairs": enriched_pairs,
        "ad_limits": {f"{k[0]}:{k[1]}": v for k, v in pair_limits.items()},
        "by_market": _finalize_dim(by_market),
        "by_placement": _finalize_dim(by_placement),
        "by_audience": _finalize_dim(by_audience),
        "by_language": _finalize_dim(by_language),
        "evidence_refs": evidence_refs,
    }
