"""Agent 2 Tooling: Delivery, funnel, qualifying outcome, and protected metric calculations."""

from __future__ import annotations

from collections import defaultdict
from datetime import date
from typing import Any

from app.database.repositories import (
    ChallengeRepository,
    extract_record_date,
    parse_date_safe,
    pick_field,
    to_float,
    to_int,
)
from app.models.decision_models import DecisionMetricItem, EvidenceRef


def _safe_div(num: float, den: float) -> float | None:
    if den <= 0:
        return None
    return num / den


def _select_latest_outcome_snapshots(
    rows: list[dict[str, Any]],
    qualifying_outcome_name: str,
) -> list[dict[str, Any]]:
    """Select latest snapshot per (delivery_id, event) strictly from stage='outcome' rows."""
    if not rows:
        return []
    # Filter out funnel rows when stage column is present
    has_stage = any(pick_field(r, "stage") is not None for r in rows)
    outcome_rows = (
        [r for r in rows if str(pick_field(r, "stage", default="")).lower() == "outcome"]
        if has_stage
        else list(rows)
    )
    if not outcome_rows:
        return []

    # Prefer matching success_event if present
    q_low = (qualifying_outcome_name or "").strip().lower()
    if q_low:
        matched_event = [
            r
            for r in outcome_rows
            if str(pick_field(r, "event", default="")).strip().lower() == q_low
        ]
        if matched_event:
            outcome_rows = matched_event

    # Keep only the latest snapshot per (delivery_id, event)
    latest: dict[tuple[str, str], dict[str, Any]] = {}
    for r in outcome_rows:
        did = str(pick_field(r, "delivery_id", default=""))
        ev = str(pick_field(r, "event", default="outcome"))
        dt_val, _ = extract_record_date(r)
        rep_id = str(pick_field(r, "report_id", "outcome_id", default=""))
        sort_key = (dt_val or date.min, rep_id)
        prev = latest.get((did, ev))
        if prev is None or sort_key > prev[0]:
            latest[(did, ev)] = (sort_key, r)
    return [pair[1] for pair in latest.values()]


def _select_latest_secondary_snapshots(
    rows: list[dict[str, Any]],
    protected_name: str,
) -> list[dict[str, Any]]:
    """Select latest snapshot per (delivery_id, metric) matching protected_name."""
    if not rows:
        return []
    p_low = (protected_name or "").strip().lower()
    filtered = list(rows)
    if p_low:
        matched = [
            r
            for r in rows
            if str(pick_field(r, "metric", "metric_name", default="")).strip().lower()
            == p_low
        ]
        if matched:
            filtered = matched

    latest: dict[tuple[str, str], tuple[tuple[date, str], dict[str, Any]]] = {}
    for r in filtered:
        did = str(pick_field(r, "delivery_id", default=""))
        metric = str(pick_field(r, "metric", "metric_name", default="secondary"))
        dt_val, _ = extract_record_date(r)
        rep_id = str(pick_field(r, "report_id", "secondary_id", default=""))
        sort_key = (dt_val or date.min, rep_id)
        prev = latest.get((did, metric))
        if prev is None or sort_key > prev[0]:
            latest[(did, metric)] = (sort_key, r)
    return [pair[1] for pair in latest.values()]


def _check_operator(val: float | None, operator: str, limit: float | None) -> bool | None:
    if val is None or limit is None:
        return None
    op = (operator or "<=").strip()
    if op == ">=":
        return val >= limit - 1e-9
    if op == ">":
        return val > limit
    if op == "<":
        return val < limit
    return val <= limit + 1e-9


def _extract_protected_observation(
    sec_rows: list[dict[str, Any]],
    protected_name: str,
    spend_usd: float,
    confirmed_outcomes: float,
    fulfilled_orders: float,
    qualified_downloads: float,
    as_of_date: date | None,
    use_percent_scale: bool,
) -> tuple[float | None, float | None, float | None, str, str]:
    """Compute exact protected metric and status ('confirmed'|'pending'|'unavailable')."""
    name_low = (protected_name or "").lower()

    if "cost_per_download" in name_low or "cpd" in name_low or "cost per download" in name_low:
        den = qualified_downloads if qualified_downloads > 0 else confirmed_outcomes
        val = _safe_div(spend_usd, den)
        return (
            val,
            spend_usd,
            den,
            "spend_usd / qualified_downloads",
            "confirmed" if val is not None else "unavailable",
        )

    if not sec_rows:
        return None, None, None, "missing_secondary_report", "unavailable"

    # Check if any latest secondary snapshot is still pending settlement at as_of
    has_pending = False
    total_num = 0.0
    total_den = 0.0
    has_num_den = False
    direct_vals: list[float] = []
    weighted_sum = 0.0
    total_weight = 0.0

    for row in sec_rows:
        settles_on = parse_date_safe(pick_field(row, "settles_on"))
        num = to_float(
            pick_field(
                row,
                "numerator",
                "returns",
                "returned_orders",
                "refunds",
                "complaints",
                "cancellations",
                "violations",
                "secondary_count",
            )
        )
        den = to_float(
            pick_field(
                row,
                "denominator",
                "fulfilled_orders",
                "orders",
                "total_orders",
                "sample_size",
                "confirmed_outcomes",
                "qualified_downloads",
            )
        )
        if num is None and (settles_on is not None and (as_of_date is None or settles_on > as_of_date)):
            has_pending = True
            continue
        if num is None and settles_on is not None:
            has_pending = True
            continue

        if num is not None and den is not None and den > 0:
            has_num_den = True
            total_num += num
            total_den += den
        elif num is not None and den == 0:
            return None, 0.0, 0.0, "zero_denominator", "unavailable"
        else:
            val = to_float(
                pick_field(
                    row,
                    protected_name,
                    "return_rate",
                    "metric_value",
                    "value",
                    "rate",
                    "secondary_value",
                )
            )
            if val is not None:
                direct_vals.append(val)
                weight = den or fulfilled_orders or confirmed_outcomes
                if weight and weight > 0:
                    weighted_sum += val * weight
                    total_weight += weight

    if has_pending and not has_num_den and not direct_vals:
        return None, None, None, "pending_settlement", "pending"

    scale = 100.0 if use_percent_scale else 1.0
    if has_num_den and total_den > 0:
        computed = (total_num / total_den) * scale
        status = "pending" if has_pending else "confirmed"
        return (
            computed,
            total_num,
            total_den,
            f"sum(numerator)/sum(denominator){'*100' if use_percent_scale else ''}",
            status,
        )
    if total_weight > 0:
        val = weighted_sum / total_weight
        return val, weighted_sum, total_weight, "outcome_weighted_secondary_metric", "confirmed"
    if direct_vals:
        avg = sum(direct_vals) / len(direct_vals)
        return avg, sum(direct_vals), float(len(direct_vals)), "mean(secondary_metric_value)", "confirmed"
    return None, None, None, "pending_or_unavailable", ("pending" if has_pending else "unavailable")


def analyze_campaign_performance(
    repo: ChallengeRepository,
    case_id: str,
    bundle: dict[str, Any] | None = None,
    client_context: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Calculate funnel, cost, outcome, and protected metrics strictly from pre-cutoff snapshots."""
    data = bundle or repo.get_case_bundle(case_id)
    deliveries = data.get("deliveries", [])
    outcomes_all = data.get("outcome_reports", [])
    secondary_all = data.get("secondary_reports", [])
    as_of_date = data.get("as_of_date")

    protected_name = (
        (client_context or {}).get("protected_metric_name")
        or data.get("protected_metric_name")
        or ""
    )
    protected_op = (
        (client_context or {}).get("protected_metric_operator")
        or data.get("protected_metric_operator")
        or "<="
    )
    protected_limit = (
        (client_context or {}).get("protected_metric_limit")
        if client_context is not None
        else data.get("protected_metric_limit")
    )
    use_pct_scale = bool(
        (client_context or {}).get(
            "protected_uses_percent_scale",
            "secondary_limit_pct" in (data.get("request") or {})
            or (protected_limit is not None and float(protected_limit) > 1.0),
        )
    )
    qualifying_outcome_name = (
        (client_context or {}).get("qualifying_outcome")
        or data.get("qualifying_outcome")
        or "confirmed_outcomes"
    )
    objective_raw = (
        (client_context or {}).get("primary_objective")
        or data.get("primary_objective")
        or "cost_per_outcome"
    )

    outcomes_by_delivery: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in outcomes_all:
        did = pick_field(row, "delivery_id")
        if did is not None:
            outcomes_by_delivery[str(did)].append(row)

    secondary_by_delivery: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in secondary_all:
        did = pick_field(row, "delivery_id")
        if did is not None:
            secondary_by_delivery[str(did)].append(row)

    grouped: dict[tuple[str, str], dict[str, Any]] = {}
    evidence_refs: list[EvidenceRef] = []
    gaps: list[str] = []

    deliveries_missing_outcomes = 0
    deliveries_missing_secondary = 0
    window_dates: list[str] = []

    for d in deliveries:
        did = str(pick_field(d, "delivery_id", "id", default=""))
        scope_id = str(pick_field(d, "scope_id", default="unknown"))
        ad_id = str(pick_field(d, "ad_id", default="unknown"))
        key = (scope_id, ad_id)

        if key not in grouped:
            grouped[key] = {
                "scope_id": scope_id,
                "ad_id": ad_id,
                "delivery_ids": [],
                "impressions": 0,
                "clicks": 0,
                "spend_usd": 0.0,
                "starts": 0,
                "confirmed_outcomes": 0,
                "fulfilled_orders": 0,
                "qualified_downloads": 0,
                "net_value_usd": 0.0,
                "outcome_pending": False,
                "outcome_reports_count": 0,
                "secondary_reports_count": 0,
                "secondary_rows": [],
                "dates": [],
            }

        bucket = grouped[key]
        bucket["delivery_ids"].append(did)
        bucket["impressions"] += to_int(pick_field(d, "impressions", "imps"), 0) or 0
        bucket["clicks"] += to_int(pick_field(d, "clicks"), 0) or 0
        bucket["spend_usd"] += (
            to_float(pick_field(d, "spend_usd", "spend", "cost_usd", "ad_spend_usd"), 0.0)
            or 0.0
        )

        _, raw_dt = extract_record_date(d)
        if raw_dt:
            bucket["dates"].append(raw_dt)
            window_dates.append(raw_dt)

        evidence_refs.append(
            EvidenceRef(
                source_id=did or str(d.get("_source_rowid")),
                detail=f"Delivery {did}: scope={scope_id}, ad={ad_id}, date={raw_dt}",
                source_db=str(d.get("_source_db", "delivery_report.sqlite")),
                source_table=str(d.get("_source_table", "delivery_report")),
                record_id=did or str(d.get("_source_rowid")),
                case_id=str(case_id),
                campaign_id=data.get("campaign_id"),
                scope_id=scope_id,
                ad_id=ad_id,
                delivery_id=did,
                report_date=raw_dt,
                summary=f"Delivery {did}: scope={scope_id}, ad={ad_id}",
            )
        )

        # Funnel starts (informative only, never counted as outcomes!)
        raw_out_rows = outcomes_by_delivery.get(did, [])
        for f_row in raw_out_rows:
            if str(pick_field(f_row, "stage", default="")).lower() == "funnel":
                bucket["starts"] += to_int(pick_field(f_row, "count", "starts"), 0) or 0
        if not raw_out_rows:
            bucket["starts"] += to_int(pick_field(d, "video_starts", "interactions"), 0) or 0

        # Outcome reports: latest snapshot(s) only
        out_rows = _select_latest_outcome_snapshots(raw_out_rows, qualifying_outcome_name)
        if not out_rows:
            deliveries_missing_outcomes += 1
        for o in out_rows:
            bucket["outcome_reports_count"] += 1
            rep_id = str(pick_field(o, "report_id", "outcome_id", default=o.get("_source_rowid")))
            settles_on = parse_date_safe(pick_field(o, "settles_on"))
            count_val = to_int(
                pick_field(
                    o,
                    "count",
                    "confirmed_outcomes",
                    "qualifying_outcomes",
                    "conversions",
                    "outcomes",
                ),
                None,
            )
            fulfilled = to_int(pick_field(o, "fulfilled_orders", "fulfilled", "orders"), 0) or 0
            q_dl = to_int(pick_field(o, "qualified_downloads", "downloads"), 0) or 0

            if count_val is None or (settles_on is not None and (as_of_date is None or settles_on > as_of_date)):
                bucket["outcome_pending"] = True
            else:
                bucket["confirmed_outcomes"] += count_val
                if fulfilled == 0 and ("order" in qualifying_outcome_name.lower() or "fulfill" in qualifying_outcome_name.lower()):
                    fulfilled = count_val
                if q_dl == 0 and "download" in qualifying_outcome_name.lower():
                    q_dl = count_val
                bucket["fulfilled_orders"] += fulfilled
                bucket["qualified_downloads"] += q_dl

            bucket["net_value_usd"] += (
                to_float(pick_field(o, "net_value_usd", "net_value", "revenue_usd", "value_usd"), 0.0)
                or 0.0
            )
            _, o_dt = extract_record_date(o)
            evidence_refs.append(
                EvidenceRef(
                    source_id=rep_id,
                    detail=f"Outcome report {rep_id} for {ad_id} ({scope_id}): count={count_val}, reported_on={o_dt}",
                    source_db=str(o.get("_source_db", "outcome_reports.sqlite")),
                    source_table=str(o.get("_source_table", "outcome_reports")),
                    record_id=rep_id,
                    case_id=str(case_id),
                    campaign_id=data.get("campaign_id"),
                    scope_id=scope_id,
                    ad_id=ad_id,
                    delivery_id=did,
                    report_date=o_dt,
                    summary=f"Outcome {rep_id} for delivery {did}: count={count_val}",
                )
            )

        sec_rows = _select_latest_secondary_snapshots(
            secondary_by_delivery.get(did, []), protected_name
        )
        if not sec_rows:
            deliveries_missing_secondary += 1
        for s in sec_rows:
            bucket["secondary_reports_count"] += 1
            bucket["secondary_rows"].append(s)
            rep_id = str(pick_field(s, "report_id", "secondary_id", default=s.get("_source_rowid")))
            _, s_dt = extract_record_date(s)
            num = pick_field(s, "numerator")
            den = pick_field(s, "denominator")
            settles_s = pick_field(s, "settles_on")
            detail = (
                f"Secondary metric {protected_name}: {num} of {den} (window={pick_field(s, 'window_days')}d)"
                if num is not None
                else f"Secondary metric {protected_name} pending (settles_on={settles_s})"
            )
            evidence_refs.append(
                EvidenceRef(
                    source_id=rep_id,
                    detail=detail,
                    source_db=str(s.get("_source_db", "secondary_reports.sqlite")),
                    source_table=str(s.get("_source_table", "secondary_reports")),
                    record_id=rep_id,
                    case_id=str(case_id),
                    campaign_id=data.get("campaign_id"),
                    scope_id=scope_id,
                    ad_id=ad_id,
                    delivery_id=did,
                    report_date=s_dt,
                    summary=detail,
                )
            )

    if deliveries_missing_outcomes > 0:
        gaps.append(
            f"{deliveries_missing_outcomes} of {len(deliveries)} deliveries are missing outcome reports at cutoff."
        )
    if deliveries_missing_secondary > 0:
        gaps.append(
            f"{deliveries_missing_secondary} of {len(deliveries)} deliveries are missing settled secondary protected-metric reports at cutoff."
        )
    if not deliveries:
        gaps.append("No pre-cutoff delivery records exist for this case.")

    pair_metrics: list[dict[str, Any]] = []
    decision_metrics: list[DecisionMetricItem] = []

    totals = {
        "impressions": 0,
        "clicks": 0,
        "spend_usd": 0.0,
        "starts": 0,
        "confirmed_outcomes": 0,
        "fulfilled_orders": 0,
        "qualified_downloads": 0,
        "net_value_usd": 0.0,
    }
    all_sec_rows: list[dict[str, Any]] = []

    for (_, _), b in sorted(grouped.items()):
        imps = b["impressions"]
        clicks = b["clicks"]
        spend = round(b["spend_usd"], 4)
        confirmed = b["confirmed_outcomes"]
        fulfilled = b["fulfilled_orders"]
        q_dl = b["qualified_downloads"]

        qualifying_count = confirmed if not b["outcome_pending"] else 0
        if b["outcome_reports_count"] == 0:
            primary_status = "unavailable"
        elif b["outcome_pending"]:
            primary_status = "pending"
        else:
            primary_status = "confirmed"

        ctr = _safe_div(clicks, imps)
        cost_per_outcome = (
            _safe_div(spend, qualifying_count) if primary_status == "confirmed" else None
        )
        outcome_rate = (
            _safe_div(qualifying_count, clicks) if primary_status == "confirmed" else None
        )
        prot_val, prot_num, prot_den, prot_formula, prot_status = _extract_protected_observation(
            b["secondary_rows"],
            protected_name,
            spend,
            confirmed,
            fulfilled,
            q_dl,
            as_of_date=as_of_date,
            use_percent_scale=use_pct_scale,
        )
        # If there are post-cutoff secondary reports for this delivery, clarify unavailable/pending
        if prot_status == "unavailable" and b["secondary_reports_count"] == 0:
            prot_status = "unavailable"

        prot_compliant = (
            _check_operator(prot_val, protected_op, protected_limit)
            if prot_status == "confirmed"
            else None
        )

        window_str = (
            f"{min(b['dates'])}..{max(b['dates'])}" if b["dates"] else "unspecified"
        )

        item = {
            "scope_id": b["scope_id"],
            "ad_id": b["ad_id"],
            "delivery_ids": b["delivery_ids"],
            "delivery_count": len(b["delivery_ids"]),
            "outcome_reports_count": b["outcome_reports_count"],
            "secondary_reports_count": b["secondary_reports_count"],
            "primary_status": primary_status,
            "secondary_status": prot_status,
            "reporting_window": window_str,
            "impressions": imps,
            "clicks": clicks,
            "ctr": round(ctr, 6) if ctr is not None else None,
            "starts": b["starts"],
            "confirmed_outcomes": confirmed,
            "fulfilled_orders": fulfilled,
            "qualified_downloads": q_dl,
            "qualifying_outcomes": qualifying_count,
            "spend_usd": round(spend, 2),
            "net_value_usd": round(b["net_value_usd"], 2),
            "cost_per_confirmed_outcome_usd": (
                round(cost_per_outcome, 2) if cost_per_outcome is not None else None
            ),
            "outcome_per_click_rate": round(outcome_rate, 6) if outcome_rate is not None else None,
            "protected_metric_name": protected_name,
            "protected_metric_operator": protected_op,
            "protected_metric_value": round(prot_val, 2) if (prot_val is not None and use_pct_scale) else (round(prot_val, 6) if prot_val is not None else None),
            "protected_metric_numerator": prot_num,
            "protected_metric_denominator": prot_den,
            "protected_metric_formula": prot_formula,
            "protected_metric_limit": protected_limit,
            "protected_metric_compliant": prot_compliant,
        }
        pair_metrics.append(item)

        totals["impressions"] += imps
        totals["clicks"] += clicks
        totals["spend_usd"] += spend
        totals["starts"] += b["starts"]
        totals["confirmed_outcomes"] += confirmed
        totals["fulfilled_orders"] += fulfilled
        totals["qualified_downloads"] += q_dl
        totals["net_value_usd"] += b["net_value_usd"]
        all_sec_rows.extend(b["secondary_rows"])

        obj_low = objective_raw.lower()
        if "max_confirmed" in obj_low:
            p_name, p_val, p_unit = "max_confirmed_outcomes", float(qualifying_count), "count"
        elif "net_value" in obj_low:
            p_name, p_val, p_unit = "net_value", round(b["net_value_usd"], 2), "USD"
        else:
            p_name = "cost_per_outcome"
            p_val = round(cost_per_outcome, 2) if cost_per_outcome is not None else None
            p_unit = "USD"

        decision_metrics.append(
            DecisionMetricItem(
                ad_variant_id=b["ad_id"],
                scope_id=b["scope_id"],
                ad_id=b["ad_id"],
                spend_usd=round(spend, 2),
                qualifying_outcomes=qualifying_count if primary_status == "confirmed" else None,
                primary_name=p_name,
                primary_value=p_val,
                primary_unit=p_unit,
                primary_status=primary_status,
                secondary_name=protected_name or None,
                secondary_value=item["protected_metric_value"],
                secondary_unit="percent" if use_pct_scale else "ratio",
                secondary_status=prot_status,
                secondary_operator=protected_op,
                secondary_limit=protected_limit,
                meets_limit=prot_compliant,
                metric_name="cost_per_confirmed_outcome",
                value=round(cost_per_outcome, 4) if cost_per_outcome is not None else None,
                unit="USD",
                numerator=round(spend, 2),
                denominator=float(qualifying_count),
                reporting_window=window_str,
                protected_limit=protected_limit,
                status=primary_status,
            )
        )

    tot_qual = totals["confirmed_outcomes"]
    tot_cpo = _safe_div(totals["spend_usd"], tot_qual)
    tot_ctr = _safe_div(totals["clicks"], totals["impressions"])
    tot_prot, _, _, _, _ = _extract_protected_observation(
        all_sec_rows,
        protected_name,
        totals["spend_usd"],
        totals["confirmed_outcomes"],
        totals["fulfilled_orders"],
        totals["qualified_downloads"],
        as_of_date=as_of_date,
        use_percent_scale=use_pct_scale,
    )

    return {
        "case_id": str(case_id),
        "totals": {
            **totals,
            "spend_usd": round(totals["spend_usd"], 2),
            "net_value_usd": round(totals["net_value_usd"], 2),
            "qualifying_outcomes": tot_qual,
            "ctr": round(tot_ctr, 6) if tot_ctr is not None else None,
            "cost_per_confirmed_outcome_usd": round(tot_cpo, 4) if tot_cpo is not None else None,
            "protected_metric_value": round(tot_prot, 2) if (tot_prot is not None and use_pct_scale) else (round(tot_prot, 6) if tot_prot is not None else None),
            "reporting_window": (
                f"{min(window_dates)}..{max(window_dates)}" if window_dates else "unspecified"
            ),
        },
        "pair_metrics": pair_metrics,
        "decision_metrics": decision_metrics,
        "deliveries_missing_outcomes": deliveries_missing_outcomes,
        "deliveries_missing_secondary": deliveries_missing_secondary,
        "post_cutoff_excluded_count": len(data.get("post_cutoff_excluded", [])),
        "evidence_gaps": gaps,
        "evidence_refs": evidence_refs,
    }
