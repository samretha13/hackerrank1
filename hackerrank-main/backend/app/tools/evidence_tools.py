"""Agent 5/7 Tooling: Evidence confidence scoring, uncertainty detection, and counterfactuals."""

from __future__ import annotations

from typing import Any

from app.models.decision_models import CounterfactualScenario, EvidenceConfidence


def assess_evidence_and_confidence(
    bundle: dict[str, Any],
    client_context: dict[str, Any],
    performance_data: dict[str, Any],
    delivery_dims: dict[str, Any],
    comparisons_data: dict[str, Any],
) -> EvidenceConfidence:
    """Produce an explainable heuristic evidence quality assessment (not calibrated probability)."""
    flags: list[str] = []

    deliveries = bundle.get("deliveries", [])
    total_deliveries = len(deliveries)
    missing_out = performance_data.get("deliveries_missing_outcomes", 0)
    missing_sec = performance_data.get("deliveries_missing_secondary", 0)
    post_cutoff_cnt = len(bundle.get("post_cutoff_excluded", []))

    if post_cutoff_cnt > 0:
        flags.append("post_cutoff_records_excluded")
    if missing_out > 0:
        flags.append("delayed_outcomes")
    if missing_sec > 0 or not deliveries or not client_context.get("brief", True):
        flags.append("missing_reports")

    # 1. Completeness
    if total_deliveries == 0:
        completeness = 0.0
    else:
        out_ratio = max(0.0, (total_deliveries - missing_out) / total_deliveries)
        sec_ratio = max(0.0, (total_deliveries - missing_sec) / total_deliveries)
        brief_bonus = 1.0 if bundle.get("brief") else 0.5
        completeness = round(((out_ratio + sec_ratio) / 2.0) * brief_bonus, 3)

    eligible_scopes = client_context.get("eligible_scopes", [])
    observed_eligible_scopes = {
        p["scope_id"] for p in delivery_dims.get("enriched_pairs", []) if p.get("eligible")
    }
    if eligible_scopes and len(observed_eligible_scopes) < len(eligible_scopes):
        flags.append("incomplete_markets")

    # 2. Sample size adequacy
    tot_outcomes = performance_data.get("totals", {}).get("qualifying_outcomes", 0)
    if tot_outcomes < 15:
        flags.append("low_sample_size")
    sample_size_adequacy = round(min(1.0, tot_outcomes / 60.0), 3)

    # 3. Freshness (whether any pre-cutoff records exist and whether post-cutoff lag exists)
    if total_deliveries == 0:
        freshness = 0.0
    elif post_cutoff_cnt > 0 and missing_out > 0:
        freshness = 0.65
    else:
        freshness = 0.9

    # 4. Measurement consistency (check conflicting performance or protected breaches)
    pairs = delivery_dims.get("enriched_pairs", [])
    cpos = [
        p["cost_per_confirmed_outcome_usd"]
        for p in pairs
        if p.get("cost_per_confirmed_outcome_usd") is not None
    ]
    breaches = [p for p in pairs if p.get("protected_metric_compliant") is False]
    if len(cpos) >= 2 and min(cpos) > 0 and (max(cpos) / min(cpos) > 3.0) and breaches:
        flags.append("conflicting_performance")
        measurement_consistency = 0.55
    elif total_deliveries == 0:
        measurement_consistency = 0.0
    else:
        measurement_consistency = 0.85 if missing_sec == 0 else 0.6

    # 5. Comparison reliability
    comps = comparisons_data.get("comparisons", [])
    confounded_comps = [c for c in comps if c.confounded]
    if confounded_comps or comparisons_data.get("ab_warnings"):
        flags.append("unreliable_comparisons")
        comparison_reliability = 0.45
    elif comps:
        comparison_reliability = 0.85
    else:
        comparison_reliability = 0.4

    weighted = (
        0.30 * completeness
        + 0.25 * sample_size_adequacy
        + 0.15 * freshness
        + 0.15 * measurement_consistency
        + 0.15 * comparison_reliability
    )
    score = round(weighted * 100.0, 1)

    if total_deliveries == 0 or completeness < 0.25 or tot_outcomes == 0:
        label = "insufficient"
    elif score >= 75.0 and "low_sample_size" not in flags:
        label = "high"
    elif score >= 50.0:
        label = "medium"
    else:
        label = "low"

    dedup_flags = sorted(set(flags))
    explanation = (
        f"Heuristic evidence score {score}/100 ({label}; not a calibrated probability). "
        f"Pre-cutoff deliveries={total_deliveries}, qualifying_outcomes={tot_outcomes}, "
        f"post_cutoff_excluded={post_cutoff_cnt}, uncertainty_flags={dedup_flags}."
    )

    return EvidenceConfidence(
        overall_label=label,
        heuristic_score_0_to_100=score,
        is_calibrated_probability=False,
        completeness=completeness,
        sample_size_adequacy=sample_size_adequacy,
        freshness=freshness,
        measurement_consistency=measurement_consistency,
        comparison_reliability=comparison_reliability,
        uncertainty_flags=dedup_flags,
        explanation=explanation,
    )


def build_counterfactuals(
    client_context: dict[str, Any],
    allocations: list[dict[str, Any]],
    unallocated_usd: float,
    confidence: EvidenceConfidence,
    delivery_dims: dict[str, Any],
) -> list[CounterfactualScenario]:
    """Generate explicitly labeled hypothetical sensitivity counterfactuals."""
    prot_name = client_context.get("protected_metric_name") or "protected metric"
    prot_limit = client_context.get("protected_metric_limit")
    budget = client_context.get("budget_usd", 0.0)
    scenarios: list[CounterfactualScenario] = []

    scenarios.append(
        CounterfactualScenario(
            scenario_name="Protected Metric Breach",
            trigger_condition=f"{prot_name} exceeds limit ({prot_limit})",
            hypothetical_assumption=(
                f"[HYPOTHETICAL] If top-allocated ad's {prot_name} rises above {prot_limit} "
                f"in subsequent reports"
            ),
            impact_on_allocation=(
                "Optimizer immediately disqualifies the breaching (scope, ad) pair and shifts "
                "budget to the next lowest-CPO compliant eligible pair."
            ),
            impact_on_unallocated_budget=(
                "Unallocated budget increases if no compliant alternative has spare spend capacity."
            ),
        )
    )

    if "delayed_outcomes" in confidence.uncertainty_flags or unallocated_usd > 0:
        scenarios.append(
            CounterfactualScenario(
                scenario_name="Delayed Outcomes Arrive",
                trigger_condition="Missing outcome or secondary reports publish before next decision",
                hypothetical_assumption=(
                    "[HYPOTHETICAL] If pending deliveries confirm qualifying outcomes within "
                    f"the {prot_name} <= {prot_limit} guardrail"
                ),
                impact_on_allocation=(
                    "Newly validated scopes qualify for rollout up to their scope/ad spend limits."
                ),
                impact_on_unallocated_budget=(
                    f"Currently unallocated ${unallocated_usd:,.2f} could be deployed into validated scopes."
                ),
            )
        )

    scenarios.append(
        CounterfactualScenario(
            scenario_name="Budget Expansion or Contraction",
            trigger_condition="Client budget changes by +/- 25%",
            hypothetical_assumption=(
                f"[HYPOTHETICAL] If client budget shifts from ${budget:,.2f} to "
                f"${budget * 1.25:,.2f} (or ${budget * 0.75:,.2f})"
            ),
            impact_on_allocation=(
                "Under diminishing returns and fixed ad/scope caps, an increase funds secondary "
                "eligible pairs while a decrease trims highest-CPO marginal placements first."
            ),
            impact_on_unallocated_budget=(
                "Extra budget above eligible spend caps remains unallocated rather than violating limits."
            ),
        )
    )

    if any(p.get("eligible") and p.get("qualifying_outcomes", 0) == 0 for p in delivery_dims.get("enriched_pairs", [])):
        scenarios.append(
            CounterfactualScenario(
                scenario_name="Creative / Market A/B Experiment Succeeds",
                trigger_condition="Proposed future A/B test reaches >=30 outcomes/arm",
                hypothetical_assumption=(
                    "[HYPOTHETICAL] If the variant arm reduces CPO by >=15% while maintaining "
                    f"{prot_name} compliance"
                ),
                impact_on_allocation=(
                    "Variant creative replaces control in the primary scope and unlocks expansion "
                    "into previously untested eligible markets."
                ),
                impact_on_unallocated_budget=(
                    "Reduces conservative unallocated reserve once statistical confidence improves."
                ),
            )
        )

    return scenarios
