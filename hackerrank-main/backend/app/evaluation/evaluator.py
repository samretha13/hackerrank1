"""Independent 15-check evaluator verifying every decision against raw DB records."""

from __future__ import annotations

import json
from collections import defaultdict
from datetime import date
from typing import Any

from app.database.repositories import (
    ChallengeRepository,
    extract_record_date,
    pick_field,
    to_bool,
    to_float,
    to_int,
)
from app.evaluation.validation import validate_output_row_schema
from app.models.decision_models import (
    CaseDecisionPlan,
    CaseEvaluationResult,
    CheckVerdict,
)
from app.optimizer.constraints import _passes_protected
from app.services.llm_service import LLMService
from app.tools.campaign_tools import analyze_campaign_performance


class IndependentEvaluator:
    """Independently re-queries repository data to audit agent plans without trusting agent explanations."""

    def __init__(
        self, repo: ChallengeRepository, llm_service: LLMService | None = None
    ) -> None:
        self.repo = repo
        self.llm_service = llm_service

    def evaluate_case(
        self,
        plan: CaseDecisionPlan,
        source: str | None = None,
        run_ai_qualitative_check: bool = False,
    ) -> CaseEvaluationResult:
        """Execute all 15 deterministic verification checks (plus optional AI qualitative check)."""
        case_id = str(plan.case_id)
        bundle = self.repo.get_case_bundle(case_id, source=source)
        checks: list[CheckVerdict] = []

        if not bundle.get("found"):
            checks.append(
                CheckVerdict(
                    check_id="15_case_coverage",
                    check_name="Case Data Availability",
                    status="BLOCKED",
                    details=f"Case {case_id} not found in marketing_requests or case_scopes.",
                )
            )
            return CaseEvaluationResult(
                case_id=case_id,
                verdict="BLOCKED",
                checks=checks,
                summary=f"BLOCKED: Missing dataset records for case_id={case_id}.",
            )

        # 1. Client brief retrieval accuracy
        expected_camp = bundle.get("campaign_id")
        expected_obj = bundle.get("primary_objective")
        expected_budget = float(bundle.get("budget_usd") or 0.0)
        brief_ok = (
            (plan.campaign_id == expected_camp)
            and abs(plan.client_budget_usd - expected_budget) <= 0.01
            and bool(expected_obj)
        )
        checks.append(
            CheckVerdict(
                check_id="01_client_brief",
                check_name="Client Brief Retrieval",
                status="PASS" if brief_ok else ("BLOCKED" if not expected_obj else "FAIL"),
                details=(
                    f"campaign_id={plan.campaign_id} (expected {expected_camp}), "
                    f"budget=${plan.client_budget_usd:,.2f} (expected ${expected_budget:,.2f}), "
                    f"objective='{expected_obj}'"
                ),
            )
        )

        # 2. Scope retrieval & eligibility accuracy
        raw_scopes = bundle.get("client_scopes", [])
        scope_map: dict[str, dict[str, Any]] = {}
        eligible_ids: set[str] = set()
        for s in raw_scopes:
            sid = str(pick_field(s, "scope_id", "id", default=""))
            elig_raw = pick_field(s, "eligible", "is_eligible", "allowed", "status", default=True)
            is_elig = (
                False
                if str(elig_raw).strip().lower() in {"ineligible", "blocked", "false", "0", "no", "disallowed"}
                else to_bool(elig_raw, True)
            )
            scope_map[sid] = s
            if is_elig:
                eligible_ids.add(sid)

        bad_alloc_scopes = [
            a.scope_id
            for a in plan.allocations
            if a.allocated_budget_usd > 0 and a.scope_id not in eligible_ids
        ]
        checks.append(
            CheckVerdict(
                check_id="02_scope_eligibility",
                check_name="Scope Retrieval & Eligibility",
                status=(
                    "BLOCKED"
                    if not raw_scopes
                    else ("FAIL" if bad_alloc_scopes else "PASS")
                ),
                details=(
                    f"Client scopes={len(raw_scopes)}, eligible={len(eligible_ids)}, "
                    f"ineligible_allocated={bad_alloc_scopes}"
                ),
            )
        )

        # 3. Ad & delivery joins (never fund peer ads!)
        client_ad_ids = {
            str(pick_field(a, "ad_id"))
            for a in bundle.get("client_ads", [])
            if pick_field(a, "ad_id") is not None
        }
        deliv_pairs = {
            (str(pick_field(d, "scope_id")), str(pick_field(d, "ad_id")))
            for d in bundle.get("deliveries", [])
        }
        unmatched_allocs = [
            f"{a.scope_id}:{a.ad_id}"
            for a in plan.allocations
            if a.allocated_budget_usd > 0
            and (a.ad_id not in client_ad_ids or (a.scope_id, a.ad_id) not in deliv_pairs)
        ]
        checks.append(
            CheckVerdict(
                check_id="03_ad_delivery_joins",
                check_name="Ad & Delivery Join Integrity",
                status="FAIL" if unmatched_allocs else "PASS",
                details=(
                    f"Client ads={len(client_ad_ids)}, deliveries={len(bundle.get('deliveries', []))}, "
                    f"unmatched_or_peer_allocations={unmatched_allocs}"
                ),
            )
        )

        # 4. Report matching (delivery_id -> outcome & secondary reports)
        delivery_ids = {
            str(pick_field(d, "delivery_id", "id"))
            for d in bundle.get("deliveries", [])
            if pick_field(d, "delivery_id", "id") is not None
        }
        out_delivs = {
            str(pick_field(o, "delivery_id"))
            for o in bundle.get("outcome_reports", [])
            if pick_field(o, "delivery_id") is not None
        }
        sec_delivs = {
            str(pick_field(s, "delivery_id"))
            for s in bundle.get("secondary_reports", [])
            if pick_field(s, "delivery_id") is not None
        }
        orphan_outcomes = out_delivs - delivery_ids
        orphan_secondary = sec_delivs - delivery_ids
        checks.append(
            CheckVerdict(
                check_id="04_report_matching",
                check_name="Outcome & Secondary Report Matching",
                status="FAIL" if (orphan_outcomes or orphan_secondary) else "PASS",
                details=(
                    f"Matched outcomes for {len(out_delivs)}/{len(delivery_ids)} deliveries; "
                    f"secondary for {len(sec_delivs)}/{len(delivery_ids)} deliveries."
                ),
            )
        )

        # 5. Evidence cutoff compliance (no post-cutoff IDs referenced as evidence)
        as_of_date = bundle.get("as_of_date")
        post_cutoff_record_ids: set[str] = set()
        post_cutoff_delivery_ids: set[str] = set()
        for rec in bundle.get("post_cutoff_excluded", []):
            src_db = str(rec.get("_source_db", "")).lower()
            primary_id = pick_field(
                rec, "report_id", "limit_id", "segment_report_id", "comparison_id", "test_id", "id"
            )
            if primary_id is not None:
                post_cutoff_record_ids.add(str(primary_id))
            if "delivery_report" in src_db:
                did = pick_field(rec, "delivery_id", "id")
                if did is not None:
                    post_cutoff_delivery_ids.add(str(did))
                    post_cutoff_record_ids.add(str(did))

        cited_post_cutoff = [
            ref.source_id or ref.record_id
            for ref in plan.evidence_refs
            if (
                (ref.delivery_id and ref.delivery_id in post_cutoff_delivery_ids)
                or (ref.record_id and ref.record_id in post_cutoff_record_ids)
                or (
                    as_of_date is not None
                    and ref.report_date
                    and extract_record_date({"date": ref.report_date})[0] is not None
                    and extract_record_date({"date": ref.report_date})[0] > as_of_date
                )
            )
        ]
        checks.append(
            CheckVerdict(
                check_id="05_cutoff_compliance",
                check_name="Evidence Cutoff Compliance",
                status="FAIL" if cited_post_cutoff else "PASS",
                details=(
                    f"as_of={bundle.get('as_of')}, excluded_post_cutoff_records={len(bundle.get('post_cutoff_excluded', []))}, "
                    f"leaked_post_cutoff_refs={cited_post_cutoff}"
                ),
            )
        )

        # 6. Independent performance metric verification
        indep_perf = analyze_campaign_performance(self.repo, case_id, bundle=bundle)
        indep_by_pair = {
            (p["scope_id"], p["ad_id"]): p for p in indep_perf.get("pair_metrics", [])
        }
        metric_mismatch: list[str] = []
        for dm in plan.decision_metrics:
            if dm.scope_id and dm.ad_id:
                raw_pair = indep_by_pair.get((dm.scope_id, dm.ad_id))
                if raw_pair is not None and dm.primary_name == "cost_per_outcome":
                    expected_cpo = raw_pair.get("cost_per_confirmed_outcome_usd")
                    if expected_cpo is not None and (
                        dm.primary_value is None or abs(float(dm.primary_value) - float(expected_cpo)) > 0.05
                    ):
                        metric_mismatch.append(
                            f"{dm.scope_id}/{dm.ad_id}: got {dm.primary_value}, expected {expected_cpo}"
                        )
        checks.append(
            CheckVerdict(
                check_id="06_metric_accuracy",
                check_name="Performance Metric Calculations",
                status="FAIL" if metric_mismatch else "PASS",
                details=(
                    "Recomputed CPO and protected metrics match underlying pre-cutoff snapshots."
                    if not metric_mismatch
                    else f"Metric discrepancies: {metric_mismatch}"
                ),
            )
        )

        # 7. Valid creative claims
        known_creative_ids: set[str] = set()
        for a in bundle.get("client_ads", []) + bundle.get("competitor_ads", []):
            aid = pick_field(a, "ad_id")
            cid = pick_field(a, "creative_id")
            if aid is not None:
                known_creative_ids.add(str(aid))
            if cid is not None:
                known_creative_ids.add(str(cid))
        invalid_creatives = [
            cr.ad_id or cr.creative_id
            for cr in plan.creative_recommendations
            if (cr.ad_id and cr.ad_id not in known_creative_ids)
            or (cr.creative_id and cr.creative_id not in known_creative_ids and cr.creative_id != "new_creative")
        ]
        checks.append(
            CheckVerdict(
                check_id="07_creative_claims",
                check_name="Creative Claim Traceability",
                status="FAIL" if invalid_creatives else "PASS",
                details=(
                    f"Checked {len(plan.creative_recommendations)} creative recommendations against "
                    f"{len(known_creative_ids)} catalog ads; unknown_refs={invalid_creatives}"
                ),
            )
        )

        # 8. Completed A/B test interpretation
        ab_ids = {
            str(pick_field(t, "comparison_id", "test_id", "ab_test_id", "id", default=t.get("_source_rowid")))
            for t in bundle.get("ab_tests", [])
        }
        completed_comps = [c for c in plan.comparisons if c.status in ("analyzed", "completed")]
        ab_errors: list[str] = []
        for comp in completed_comps:
            if comp.comparison_id and comp.comparison_id not in ab_ids:
                ab_errors.append(f"Unknown completed A/B test ID {comp.comparison_id}")
            if comp.confounded and comp.changes_recommendation:
                ab_errors.append(
                    f"Confounded test {comp.comparison_id} was marked as driving single-variable change."
                )
        checks.append(
            CheckVerdict(
                check_id="08_ab_test_interpretation",
                check_name="Completed A/B Test Interpretation",
                status="FAIL" if ab_errors else "PASS",
                details=(
                    f"Verified {len(completed_comps)} completed A/B comparisons against ab_tests.sqlite."
                    if not ab_errors
                    else "; ".join(ab_errors)
                ),
            )
        )

        # 9 & 10. Future test design & test cost math
        future_tests = [c for c in plan.comparisons if c.status in ("proposed", "proposed_future")]
        test_design_errs: list[str] = []
        test_cost_errs: list[str] = []
        for ft in future_tests:
            if not ft.arms or not (ft.decision_rule or ft.hypothesis):
                test_design_errs.append("Future test missing arms or decision rule.")
            if ft.arm_a_cost_usd is not None and ft.arm_b_cost_usd is not None:
                expected_cost = round(
                    float(ft.arm_a_cost_usd) + float(ft.arm_b_cost_usd) + float(ft.one_time_fees_usd or 0.0),
                    2,
                )
                if ft.estimated_test_cost_usd is None or abs(ft.estimated_test_cost_usd - expected_cost) > 0.02:
                    test_cost_errs.append(
                        f"Test cost mismatch: {ft.estimated_test_cost_usd} vs {expected_cost}"
                    )
            if (
                ft.remaining_budget_after_rollout_usd is not None
                and abs(ft.remaining_budget_after_rollout_usd - plan.unallocated_budget_usd) > 0.02
            ):
                test_cost_errs.append(
                    "Future test cost appears subtracted from or mismatched with unallocated_budget_usd."
                )

        checks.append(
            CheckVerdict(
                check_id="09_future_test_design",
                check_name="Future A/B Test Design Completeness",
                status="FAIL" if test_design_errs else "PASS",
                details=(
                    f"Validated {len(future_tests)} future test proposals."
                    if not test_design_errs
                    else "; ".join(test_design_errs)
                ),
            )
        )
        checks.append(
            CheckVerdict(
                check_id="10_test_cost_math",
                check_name="Future Test Cost Arithmetic",
                status="FAIL" if test_cost_errs else "PASS",
                details=(
                    "Arm A + Arm B + fees match estimated_test_cost_usd and remain separate from unallocated_budget_usd."
                    if not test_cost_errs
                    else "; ".join(test_cost_errs)
                ),
            )
        )

        # 11. Budget arithmetic & total budget constraint
        alloc_sum = round(sum(a.allocated_budget_usd for a in plan.allocations), 2)
        budget_ok = (
            alloc_sum <= expected_budget + 0.01
            and plan.unallocated_budget_usd >= -0.01
            and abs((alloc_sum + plan.unallocated_budget_usd) - expected_budget) <= 0.02
        )
        checks.append(
            CheckVerdict(
                check_id="11_budget_constraints",
                check_name="Total Budget & Unallocated Arithmetic",
                status="PASS" if budget_ok else "FAIL",
                details=(
                    f"allocated=${alloc_sum:,.2f} + unallocated=${plan.unallocated_budget_usd:,.2f} "
                    f"vs client_budget=${expected_budget:,.2f}"
                ),
            )
        )

        # 12. Ad & scope spend and capacity limits (latest per (scope_id, ad_id))
        scope_spend: dict[str, float] = defaultdict(float)
        pair_spend: dict[tuple[str, str], float] = defaultdict(float)
        pair_outcomes: dict[tuple[str, str], float] = defaultdict(float)
        for a in plan.allocations:
            scope_spend[a.scope_id] += a.allocated_budget_usd
            pair_spend[(a.scope_id, a.ad_id)] += a.allocated_budget_usd
            pair_outcomes[(a.scope_id, a.ad_id)] += a.expected_outcomes

        limit_violations: list[str] = []
        for sid, total_s in scope_spend.items():
            s_row = scope_map.get(sid, {})
            s_lim = to_float(
                pick_field(s_row, "max_spend_usd", "spend_limit_usd", "scope_limit_usd", "max_budget_usd", "spend_cap")
            )
            if s_lim is not None and total_s > s_lim + 0.02:
                limit_violations.append(f"Scope {sid} spend ${total_s:,.2f} > limit ${s_lim:,.2f}")

        # Latest ad_limit per (scope_id, ad_id)
        latest_limits: dict[tuple[str, str], tuple[tuple[date, str], dict[str, Any]]] = {}
        for lim in bundle.get("ad_limits", []):
            sid = str(pick_field(lim, "scope_id", default=""))
            aid = str(pick_field(lim, "ad_id", default=""))
            dt_val, _ = extract_record_date(lim)
            lid = str(pick_field(lim, "limit_id", default=""))
            sk = (dt_val or date.min, lid)
            if (sid, aid) not in latest_limits or sk > latest_limits[(sid, aid)][0]:
                latest_limits[(sid, aid)] = (sk, lim)

        for (sid, aid), (_, lim) in latest_limits.items():
            a_lim = to_float(pick_field(lim, "max_spend_usd", "spend_limit_usd", "budget_limit_usd", "ad_limit_usd"))
            f_lim = to_int(pick_field(lim, "remaining_capacity", "fulfillment_limit", "max_fulfillments", "max_orders"))
            spent = pair_spend.get((sid, aid), 0.0) if sid else sum(v for (_, a), v in pair_spend.items() if a == aid)
            outs = pair_outcomes.get((sid, aid), 0.0) if sid else sum(v for (_, a), v in pair_outcomes.items() if a == aid)
            if a_lim is not None and spent > a_lim + 0.02:
                limit_violations.append(f"Ad {sid}/{aid} spend ${spent:,.2f} > limit ${a_lim:,.2f}")
            if f_lim is not None and outs > f_lim + 0.5:
                limit_violations.append(f"Ad {sid}/{aid} expected outcomes {outs:.1f} > remaining capacity {f_lim}")

        checks.append(
            CheckVerdict(
                check_id="12_ad_scope_limits",
                check_name="Ad & Scope Spend/Fulfillment Limits",
                status="FAIL" if limit_violations else "PASS",
                details="All scope, ad, and capacity caps respected." if not limit_violations else "; ".join(limit_violations),
            )
        )

        # 13. Protected metric compliance (supporting both <= and >= and blocking pending!)
        prot_limit = bundle.get("protected_metric_limit")
        prot_op = bundle.get("protected_metric_operator", "<=")
        prot_breaches: list[str] = []
        for a in plan.allocations:
            if a.allocated_budget_usd <= 0:
                continue
            raw_pair = indep_by_pair.get((a.scope_id, a.ad_id), {})
            obs_prot = raw_pair.get("protected_metric_value")
            sec_status = raw_pair.get("secondary_status", "confirmed")
            if prot_limit is not None:
                if sec_status != "confirmed" or obs_prot is None:
                    prot_breaches.append(
                        f"{a.scope_id}/{a.ad_id}: funded despite {sec_status} secondary report"
                    )
                elif not _passes_protected(obs_prot, prot_op, prot_limit):
                    prot_breaches.append(
                        f"{a.scope_id}/{a.ad_id}: protected={obs_prot} fails {prot_op} {prot_limit}"
                    )
        checks.append(
            CheckVerdict(
                check_id="13_protected_metric",
                check_name="Protected Secondary Metric Compliance",
                status="FAIL" if prot_breaches else "PASS",
                details=(
                    f"All allocated pairs verified {prot_op} {prot_limit}."
                    if not prot_breaches
                    else "; ".join(prot_breaches)
                ),
            )
        )

        # 14. Strict output row schema validity
        from app.services.report_service import ReportService

        row_dict = ReportService.plan_to_csv_row(plan)
        schema_errs = validate_output_row_schema(row_dict)
        checks.append(
            CheckVerdict(
                check_id="14_output_schema",
                check_name="Output Row Schema & JSON Validity",
                status="FAIL" if schema_errs else "PASS",
                details="Valid 8-column schema and JSON arrays." if not schema_errs else "; ".join(schema_errs),
            )
        )

        # 15. Evidence coverage completeness
        coverage_status = "BLOCKED" if not bundle.get("deliveries") and not bundle.get("client_ads") else "PASS"
        checks.append(
            CheckVerdict(
                check_id="15_case_coverage",
                check_name="Evidence Coverage Completeness",
                status=coverage_status,
                details=(
                    "Case has pre-cutoff deliveries and ad evidence."
                    if coverage_status == "PASS"
                    else "Blocked: no pre-cutoff deliveries or ads exist in database to evaluate performance."
                ),
            )
        )

        if run_ai_qualitative_check and self.llm_service is not None:
            ai_text, _ = self.llm_service.invoke_text(
                system_prompt=(
                    "You are an independent marketing audit AI. Verify whether the rationale aligns "
                    "with the numerical evidence and protected metric limits. Reply concisely with OK or ISSUE: <reason>."
                ),
                user_prompt=(
                    f"Case {case_id}: objective={expected_obj}, budget={expected_budget}, "
                    f"allocations={len(plan.allocations)}, unallocated={plan.unallocated_budget_usd}, "
                    f"rationale={plan.rationale[:1200]}"
                ),
                case_id=case_id,
                purpose="independent_evaluator_qualitative_audit",
            )
            if ai_text:
                is_issue = ai_text.strip().upper().startswith("ISSUE")
                checks.append(
                    CheckVerdict(
                        check_id="16_ai_qualitative_audit",
                        check_name="AI Qualitative Coherence Audit",
                        status="FAIL" if is_issue else "PASS",
                        details=ai_text.strip()[:500],
                    )
                )

        statuses = {c.status for c in checks}
        if "FAIL" in statuses:
            verdict = "FAIL"
        elif "BLOCKED" in statuses:
            verdict = "BLOCKED"
        else:
            verdict = "PASS"

        def _is_pass(cid: str) -> bool:
            return any(c.check_id == cid and c.status == "PASS" for c in checks)

        return CaseEvaluationResult(
            case_id=case_id,
            verdict=verdict,
            checks=checks,
            evidence_retrieval_accurate=(
                _is_pass("01_client_brief")
                and _is_pass("03_ad_delivery_joins")
                and _is_pass("04_report_matching")
                and _is_pass("05_cutoff_compliance")
                and _is_pass("06_metric_accuracy")
            ),
            budget_compliant=(
                _is_pass("02_scope_eligibility")
                and _is_pass("11_budget_constraints")
                and _is_pass("12_ad_scope_limits")
            ),
            protected_metric_compliant=_is_pass("13_protected_metric"),
            creative_checks_valid=_is_pass("07_creative_claims"),
            comparison_checks_valid=(
                _is_pass("08_ab_test_interpretation")
                and _is_pass("09_future_test_design")
                and _is_pass("10_test_cost_math")
            ),
            summary=f"{verdict}: {sum(1 for c in checks if c.status == 'PASS')}/{len(checks)} checks passed.",
        )
