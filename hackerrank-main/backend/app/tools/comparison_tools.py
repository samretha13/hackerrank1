"""Agent 4 Tooling: Multi-dimensional ad comparisons, A/B test validation, and future test design."""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from app.database.repositories import (
    ChallengeRepository,
    extract_record_date,
    parse_date_safe,
    pick_field,
    to_float,
    to_int,
)
from app.models.decision_models import ComparisonItem, EvidenceRef
from app.tools.campaign_tools import (
    _check_operator,
    _extract_protected_observation,
    _select_latest_outcome_snapshots,
    _select_latest_secondary_snapshots,
)


def _fmt_pct_delta(a: float | None, b: float | None, unit: str = "") -> str:
    if a is None or b is None:
        return "insufficient data"
    diff = b - a
    if a != 0:
        pct = (diff / abs(a)) * 100.0
        return f"{a:.4g}{unit} -> {b:.4g}{unit} ({diff:+.4g}{unit}, {pct:+.1f}%)"
    return f"{a:.4g}{unit} -> {b:.4g}{unit} ({diff:+.4g}{unit})"


def _compute_arm_summary(
    delivery_id: str,
    deliveries_by_id: dict[str, dict[str, Any]],
    outcomes_by_deliv: dict[str, list[dict[str, Any]]],
    secondary_by_deliv: dict[str, list[dict[str, Any]]],
    client_context: dict[str, Any],
    as_of_date: Any,
) -> dict[str, Any]:
    d = deliveries_by_id.get(delivery_id, {})
    spend = to_float(pick_field(d, "spend_usd", "spend", "cost_usd"), 0.0) or 0.0
    qual_name = client_context.get("qualifying_outcome") or ""
    prot_name = client_context.get("protected_metric_name") or ""
    prot_op = client_context.get("protected_metric_operator") or "<="
    prot_lim = client_context.get("protected_metric_limit")
    use_pct = bool(client_context.get("protected_uses_percent_scale", False))

    out_snaps = _select_latest_outcome_snapshots(
        outcomes_by_deliv.get(delivery_id, []), qual_name
    )
    outcomes = 0
    out_pending = False
    for o in out_snaps:
        c = to_int(pick_field(o, "count", "confirmed_outcomes", "fulfilled_orders"), None)
        if c is None:
            out_pending = True
        else:
            outcomes += c

    sec_snaps = _select_latest_secondary_snapshots(
        secondary_by_deliv.get(delivery_id, []), prot_name
    )
    prot_val, _, _, _, sec_status = _extract_protected_observation(
        sec_snaps,
        prot_name,
        spend,
        outcomes,
        outcomes,
        outcomes,
        as_of_date=as_of_date,
        use_percent_scale=use_pct,
    )
    cpo = round(spend / outcomes, 2) if (not out_pending and outcomes > 0) else None
    meets = (
        _check_operator(prot_val, prot_op, prot_lim)
        if sec_status == "confirmed"
        else None
    )
    return {
        "delivery_id": delivery_id,
        "ad_id": str(pick_field(d, "ad_id", default="")),
        "scope_id": str(pick_field(d, "scope_id", default="")),
        "spend_usd": round(spend, 2),
        "outcomes": outcomes if not out_pending else None,
        "cpo_usd": cpo,
        "secondary_value": round(prot_val, 2) if prot_val is not None else None,
        "secondary_status": sec_status,
        "meets_limit": meets,
    }


def compare_ads_and_tests(
    repo: ChallengeRepository,
    case_id: str,
    bundle: dict[str, Any] | None = None,
    client_context: dict[str, Any] | None = None,
    delivery_dims: dict[str, Any] | None = None,
    creative_data: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Analyze completed A/B tests, cross-dimensional comparisons, and needed future tests."""
    data = bundle or repo.get_case_bundle(case_id)
    pairs = (delivery_dims or {}).get("enriched_pairs", [])
    creatives_by_ad = {
        c["ad_id"]: c for c in (creative_data or {}).get("creatives", [])
    }

    all_delivs = list(data.get("deliveries", [])) + list(data.get("ab_extra_deliveries", []))
    deliveries_by_id = {
        str(pick_field(d, "delivery_id", "id")): d
        for d in all_delivs
        if pick_field(d, "delivery_id", "id") is not None
    }
    outcomes_by_deliv: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for o in list(data.get("outcome_reports", [])) + list(data.get("ab_extra_outcomes", [])):
        did = pick_field(o, "delivery_id")
        if did is not None:
            outcomes_by_deliv[str(did)].append(o)

    secondary_by_deliv: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for s in list(data.get("secondary_reports", [])) + list(data.get("ab_extra_secondary", [])):
        did = pick_field(s, "delivery_id")
        if did is not None:
            secondary_by_deliv[str(did)].append(s)

    pairs_by_ad: dict[str, list[dict[str, Any]]] = {}
    for p in pairs:
        pairs_by_ad.setdefault(p["ad_id"], []).append(p)

    comparisons: list[ComparisonItem] = []
    evidence_refs: list[EvidenceRef] = []
    ab_warnings: list[str] = []

    # Group ab_tests rows by comparison_id (handles multi-row arm_01/arm_02 AND single-row formats!)
    grouped_ab: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in data.get("ab_tests", []):
        cid = str(
            pick_field(row, "comparison_id", "test_id", "ab_test_id", "id", default=row.get("_source_rowid"))
        )
        grouped_ab[cid].append(row)

    as_of_date = data.get("as_of_date")
    prot_limit = (client_context or {}).get("protected_metric_limit")

    for test_id, arm_rows in sorted(grouped_ab.items()):
        # Case A: multi-row schema (comparison_id, arm_id, delivery_id, changed_element, held_fixed)
        if len(arm_rows) >= 2 and pick_field(arm_rows[0], "arm_id") is not None:
            arm_rows_sorted = sorted(
                arm_rows, key=lambda r: str(pick_field(r, "arm_id", default=""))
            )
            arm_names = [str(pick_field(r, "arm_id")) for r in arm_rows_sorted]
            arm_summaries = [
                _compute_arm_summary(
                    str(pick_field(r, "delivery_id", default="")),
                    deliveries_by_id,
                    outcomes_by_deliv,
                    secondary_by_deliv,
                    client_context or {},
                    as_of_date,
                )
                for r in arm_rows_sorted
            ]
            # Parse changed_element & held_fixed notes
            changed_notes = [
                str(pick_field(r, "changed_element", default=""))
                for r in arm_rows_sorted
                if pick_field(r, "changed_element")
            ]
            fixed_notes = str(pick_field(arm_rows_sorted[0], "held_fixed", default=""))
            changed_text = " ".join(changed_notes).lower()
            confounded = (
                "both " in changed_text
                or " and " in changed_text.split("arm b contains the change.")[-1]
            ) and ("changed from" not in changed_text or "both" in changed_text)

            varied_list = [changed_notes[-1][:180]] if changed_notes else ["creative variant"]
            held_fixed_list = [fixed_notes[:180]] if fixed_notes else ["audience, placement, spend"]

            arm_findings: list[str] = []
            for a_id, summ in zip(arm_names, arm_summaries):
                arm_findings.append(
                    f"{a_id} ({summ['ad_id'] or summ['delivery_id']}): spend=${summ['spend_usd']}, "
                    f"outcomes={summ['outcomes']}, CPO=${summ['cpo_usd']}, "
                    f"secondary={summ['secondary_value']} ({summ['secondary_status']}, meets_limit={summ['meets_limit']})"
                )
            finding_str = "; ".join(arm_findings)
            if confounded:
                finding_str += " Note: Multiple attributes varied simultaneously, so compare full ads rather than attributing causation to a single element."

            _, t_dt = extract_record_date(arm_rows_sorted[0])
            comp = ComparisonItem(
                comparison_type="completed_ab_test",
                comparison_id=test_id,
                status="analyzed",
                arms=arm_names,
                varied=varied_list,
                held_fixed=held_fixed_list,
                finding=finding_str,
                control_arm=f"{arm_names[0]} ({arm_summaries[0]['ad_id'] or arm_summaries[0]['delivery_id']})",
                variant_arm=f"{arm_names[1]} ({arm_summaries[1]['ad_id'] or arm_summaries[1]['delivery_id']})",
                what_changed=varied_list,
                what_stayed_fixed=held_fixed_list,
                confounded=confounded,
                primary_metric_movement=_fmt_pct_delta(
                    arm_summaries[0]["cpo_usd"], arm_summaries[1]["cpo_usd"], " USD"
                ),
                secondary_metric_movement=_fmt_pct_delta(
                    arm_summaries[0]["secondary_value"], arm_summaries[1]["secondary_value"]
                ),
                changes_recommendation=bool(
                    not confounded
                    and arm_summaries[1]["cpo_usd"] is not None
                    and arm_summaries[0]["cpo_usd"] is not None
                    and arm_summaries[1]["cpo_usd"] < arm_summaries[0]["cpo_usd"]
                    and arm_summaries[1]["meets_limit"] is True
                ),
                summary=finding_str,
            )
            comparisons.append(comp)
            evidence_refs.append(
                EvidenceRef(
                    source_id=test_id,
                    detail=f"Completed A/B comparison {test_id}: {finding_str[:160]}",
                    source_db=str(arm_rows_sorted[0].get("_source_db", "ab_tests.sqlite")),
                    source_table=str(arm_rows_sorted[0].get("_source_table", "ab_tests")),
                    record_id=test_id,
                    case_id=str(case_id),
                    campaign_id=data.get("campaign_id"),
                    comparison_id=test_id,
                    report_date=t_dt,
                    summary=finding_str,
                )
            )
            continue

        # Case B: single-row legacy/synthetic schema
        test = arm_rows[0]
        arm_a_ad = str(pick_field(test, "control_ad_id", "arm_a_ad_id", "ad_id_a", default=""))
        arm_b_ad = str(pick_field(test, "variant_ad_id", "arm_b_ad_id", "ad_id_b", default=""))
        arm_a_del = str(pick_field(test, "control_delivery_id", "arm_a_delivery_id", "delivery_id_a", default=""))
        arm_b_del = str(pick_field(test, "variant_delivery_id", "arm_b_delivery_id", "delivery_id_b", default=""))

        c_a = creatives_by_ad.get(arm_a_ad, {})
        c_b = creatives_by_ad.get(arm_b_ad, {})
        p_a = (pairs_by_ad.get(arm_a_ad) or [{}])[0]
        p_b = (pairs_by_ad.get(arm_b_ad) or [{}])[0]

        changed: list[str] = []
        fixed: list[str] = []
        for label, va, vb in [
            ("audience", p_a.get("audience"), p_b.get("audience")),
            ("placement", p_a.get("placement"), p_b.get("placement")),
            ("market", p_a.get("market"), p_b.get("market")),
            ("offer", c_a.get("offer"), c_b.get("offer")),
            ("headline", c_a.get("headline"), c_b.get("headline")),
            ("cta", c_a.get("cta"), c_b.get("cta")),
            ("creative_version", c_a.get("creative_version"), c_b.get("creative_version")),
            ("ad_copy_language", c_a.get("ad_copy_language"), c_b.get("ad_copy_language")),
            ("audience_language", p_a.get("audience_language"), p_b.get("audience_language")),
        ]:
            if va and vb:
                if str(va) != str(vb):
                    changed.append(f"{label}: '{va}' vs '{vb}'")
                else:
                    fixed.append(f"{label}='{va}'")

        confounded = len(changed) > 1
        cpo_a = to_float(pick_field(test, "control_primary_metric", "arm_a_primary_metric")) or p_a.get("cost_per_confirmed_outcome_usd")
        cpo_b = to_float(pick_field(test, "variant_primary_metric", "arm_b_primary_metric")) or p_b.get("cost_per_confirmed_outcome_usd")
        sec_a = to_float(pick_field(test, "control_secondary_metric", "arm_a_secondary_metric")) or p_a.get("protected_metric_value")
        sec_b = to_float(pick_field(test, "variant_secondary_metric", "arm_b_secondary_metric")) or p_b.get("protected_metric_value")

        p_move = _fmt_pct_delta(cpo_a, cpo_b)
        s_move = _fmt_pct_delta(sec_a, sec_b)
        sec_b_ok = sec_b is None or prot_limit is None or sec_b <= prot_limit
        changes_rec = bool(
            cpo_a is not None
            and cpo_b is not None
            and cpo_b < cpo_a
            and sec_b_ok
            and not confounded
        )
        finding_text = (
            f"{'Confounded multi-variable test — compare full ads rather than isolating one element. ' if confounded else ''}"
            f"Primary: {p_move}; Secondary: {s_move}."
        )

        comp = ComparisonItem(
            comparison_type="completed_ab_test",
            comparison_id=test_id,
            status="analyzed",
            arms=[arm_a_ad or "control", arm_b_ad or "variant"],
            varied=changed or ["unspecified"],
            held_fixed=fixed or ["unspecified"],
            finding=finding_text,
            control_arm=f"{arm_a_ad or 'control'} (delivery={arm_a_del or 'n/a'})",
            variant_arm=f"{arm_b_ad or 'variant'} (delivery={arm_b_del or 'n/a'})",
            what_changed=changed or ["unspecified"],
            what_stayed_fixed=fixed or ["unspecified"],
            confounded=confounded,
            primary_metric_movement=p_move,
            secondary_metric_movement=s_move,
            changes_recommendation=changes_rec,
            summary=finding_text,
        )
        comparisons.append(comp)
        _, t_dt = extract_record_date(test)
        evidence_refs.append(
            EvidenceRef(
                source_id=test_id,
                detail=f"Completed A/B test {test_id}: {finding_text}",
                source_db=str(test.get("_source_db", "ab_tests.sqlite")),
                source_table=str(test.get("_source_table", "ab_tests")),
                record_id=test_id,
                case_id=str(case_id),
                campaign_id=data.get("campaign_id"),
                ad_id=arm_b_ad or arm_a_ad,
                comparison_id=test_id,
                report_date=t_dt,
                summary=finding_text,
            )
        )

    return {
        "case_id": str(case_id),
        "comparisons": comparisons,
        "ab_warnings": ab_warnings,
        "evidence_refs": evidence_refs,
    }


def design_future_ab_test(
    case_id: str,
    client_context: dict[str, Any],
    delivery_dims: dict[str, Any],
    creative_data: dict[str, Any],
    remaining_budget_after_rollout_usd: float,
    existing_comparisons: list[ComparisonItem],
) -> list[ComparisonItem]:
    """Propose concrete future A/B test(s) when requested or when confounders/creative gaps exist."""
    eligible_scopes = client_context.get("eligible_scopes", [])
    if not eligible_scopes:
        return []

    directives = client_context.get("directives") or {}
    asks_test = bool(directives.get("asks_for_test_or_creative", False))
    arm_cost_directive = directives.get("test_arm_cost_usd")

    pairs = [p for p in delivery_dims.get("enriched_pairs", []) if p.get("eligible")]
    creatives = creative_data.get("creatives", [])
    prot_name = client_context.get("protected_metric_name") or "protected_metric"
    prot_op = client_context.get("protected_metric_operator") or "<="
    prot_limit = client_context.get("protected_metric_limit")
    qual_outcome = client_context.get("qualifying_outcome") or "confirmed_outcomes"

    has_confounded_ab = any(c.confounded for c in existing_comparisons)
    has_delayed_video_hook = any(
        any((s.get("cta_clicks_per_100") or 0) > 2.0 and (s.get("start_sec") or 0) >= 3.0 for s in c.get("video_segments", []))
        or any(s.get("has_product_demo") and (s.get("start_sec") or 0) >= 3.0 for s in c.get("video_segments", []))
        for c in creatives
    )

    # Only propose a future test when warranted by request, confounded AB test, video opening signal, or zero feasible pairs
    if not (
        asks_test
        or has_confounded_ab
        or has_delayed_video_hook
        or (len(pairs) < 2 and remaining_budget_after_rollout_usd > 0 and arm_cost_directive is not None)
    ):
        return []

    target_scope = eligible_scopes[0]
    control_ad = pairs[0]["ad_id"] if pairs else (creatives[0]["ad_id"] if creatives else "control_ad")
    control_creative = next(
        (c for c in creatives if c["ad_id"] == control_ad), creatives[0] if creatives else {}
    )

    copy_lang = control_creative.get("ad_copy_language")
    aud_lang = target_scope.get("audience_language")
    video_segs = control_creative.get("video_segments", [])
    high_cta_late = max(
        (s for s in video_segs if (s.get("start_sec") or 0) >= 3.0),
        key=lambda s: s.get("cta_clicks_per_100") or 0.0,
        default=None,
    )

    if copy_lang and aud_lang and str(copy_lang).lower() != "unknown" and str(aud_lang).lower() != "unknown" and str(copy_lang).split("-")[0].lower() != str(aud_lang).split("-")[0].lower():
        what_changed = [f"Localize ad copy from {copy_lang} to match audience language {aud_lang}"]
        hypothesis = (
            f"Aligning ad copy language ({aud_lang}) with the target audience language "
            f"will lower cost per {qual_outcome} without exceeding {prot_name}."
        )
        control_label = f"Current {copy_lang} copy ({control_ad})"
        variant_desc = f"Localized {aud_lang} variant of {control_ad}"
    elif high_cta_late and (high_cta_late.get("cta_clicks_per_100") or 0) > 1.5:
        ts = high_cta_late.get("timestamp_mmss") or high_cta_late.get("timestamp_range") or "later segment"
        what_changed = [f"Move high-converting segment ({ts}) into the opening 00:00–00:03 hook"]
        hypothesis = (
            f"Opening with the {ts} segment ({high_cta_late.get('cta_clicks_per_100')} CTA clicks per 100 starts) "
            f"will lower cost per {qual_outcome} while keeping {prot_name} {prot_op} {prot_limit}%."
        )
        control_label = f"Current {control_ad} opening"
        variant_desc = f"{control_ad} opening with {ts} scene first"
    elif video_segs and any(s.get("has_product_demo") and (s.get("start_sec") or 0) >= 3.0 for s in video_segs):
        what_changed = ["Move product demonstration into the opening 0-3s hook"]
        hypothesis = (
            f"Introducing the product demo within 0-3s reduces early drop-off and lowers "
            f"cost per {qual_outcome} while keeping {prot_name} {prot_op} {prot_limit}."
        )
        control_label = f"Current {control_ad} opening"
        variant_desc = f"{control_ad}_early_demo_hook_variant"
    else:
        what_changed = ["Single-variable copy/CTA clarity variation (audience, placement, and offer held fixed)"]
        hypothesis = (
            f"Testing an explicit qualifying-step CTA/copy variant against {control_ad} "
            f"will lower cost per {qual_outcome} while keeping {prot_name} {prot_op} {prot_limit}%."
        )
        control_label = f"A: Current {control_ad} copy"
        variant_desc = f"B: {control_ad} with explicit qualification instruction"

    arm_a_cost = target_scope.get("test_arm_a_cost_usd")
    arm_b_cost = target_scope.get("test_arm_b_cost_usd")
    one_time_fee = target_scope.get("test_one_time_fee_usd") or 0.0

    total_test_cost: float | None = None
    affordable: bool | None = None
    if arm_a_cost is not None and arm_b_cost is not None:
        total_test_cost = round(float(arm_a_cost) + float(arm_b_cost) + float(one_time_fee), 2)
        affordable = total_test_cost <= remaining_budget_after_rollout_usd + 1e-6

    as_of_d = parse_date_safe(client_context.get("as_of"))
    deadline_d = parse_date_safe(client_context.get("decision_deadline"))
    duration_days = 14
    fits_deadline: bool | None = None
    if as_of_d and deadline_d:
        days_avail = (deadline_d - as_of_d).days
        fits_deadline = days_avail >= duration_days

    fixed_list = [
        f"scope={target_scope['scope_id']} ({target_scope.get('market')}, {target_scope.get('placement')})",
        f"audience={target_scope.get('audience')}",
        f"CTA='{control_creative.get('cta') or 'held_constant'}'",
        f"offer='{control_creative.get('offer') or 'held_constant'}'",
    ]
    decision_rule = (
        f"Split the eligible audience at random. Switch to variant if cost per {qual_outcome} improves "
        f"and {prot_name} stays {prot_op} {prot_limit}{'%' if client_context.get('protected_uses_percent_scale') else ''} once both arms settle."
    )

    return [
        ComparisonItem(
            comparison_type="proposed_future_ab_test",
            comparison_id=None,
            status="proposed",
            arms=[control_label, variant_desc],
            varied=what_changed,
            held_fixed=fixed_list,
            decision_rule=decision_rule,
            control_arm=control_label,
            variant_arm=variant_desc,
            what_changed=what_changed,
            what_stayed_fixed=fixed_list,
            confounded=False,
            changes_recommendation=False,
            hypothesis=hypothesis,
            primary_success_metric=f"cost_per_{qual_outcome}",
            secondary_safety_metric=f"{prot_name} {prot_op} {prot_limit}",
            required_evidence="Settled qualifying outcomes and completed secondary metric review window for both arms",
            delivery_and_reporting_duration_days=duration_days,
            arm_a_cost_usd=arm_a_cost,
            arm_b_cost_usd=arm_b_cost,
            one_time_fees_usd=one_time_fee if total_test_cost is not None else None,
            estimated_test_cost_usd=total_test_cost,
            remaining_budget_after_rollout_usd=round(remaining_budget_after_rollout_usd, 2),
            affordable_within_remaining_budget=affordable,
            fits_deadline=fits_deadline,
            summary=f"PROPOSED FUTURE TEST (not yet executed): {decision_rule}",
        )
    ]
