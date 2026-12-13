"""Constrained budget optimization engine powered by NumPy and SciPy."""

from __future__ import annotations

import math
from collections import defaultdict
from decimal import Decimal, ROUND_DOWN
from typing import Any

import numpy as np
from scipy.optimize import minimize

from app.models.decision_models import AllocationItem
from app.optimizer.constraints import CandidateArm, evaluate_candidates
from app.optimizer.forecasting import (
    forecast_net_value,
    forecast_outcomes,
    infer_objective_mode,
)


def _round_allocations_safely(
    raw_allocs: np.ndarray,
    candidates: list[CandidateArm],
    client_budget_usd: float,
    score_fn: Any,
) -> list[float]:
    """Round allocations to cents without ever violating budget, scope, or ad caps."""
    budget_cents = int(
        (Decimal(str(round(client_budget_usd, 2))) * 100).to_integral_value(rounding=ROUND_DOWN)
    )
    rounded = [0.0] * len(candidates)

    scope_caps: dict[str, float] = {}
    ad_caps: dict[str, float] = {}
    for c in candidates:
        if c.scope_spend_limit_usd is not None:
            scope_caps[c.scope_id] = c.scope_spend_limit_usd
        # Note: ad_spend_limit_usd is per-(scope_id, ad_id) in official ad_limits.sqlite,
        # which is already enforced via c.max_spend_usd!

    scope_used: dict[str, float] = defaultdict(float)
    used_cents = 0

    order = sorted(
        range(len(candidates)),
        key=lambda i: (score_fn(candidates[i]), float(raw_allocs[i])),
        reverse=True,
    )
    for idx in order:
        val = max(0.0, float(raw_allocs[idx]))
        if val < 1.0:
            continue
        c = candidates[idx]
        max_allow = c.max_spend_usd
        if c.scope_id in scope_caps:
            max_allow = min(max_allow, max(0.0, scope_caps[c.scope_id] - scope_used[c.scope_id]))
        remaining_budget = max(0.0, (budget_cents - used_cents) / 100.0)
        capped = min(val, max_allow, remaining_budget)
        # Snap near-integer values cleanly
        if abs(capped - round(capped)) < 0.02:
            capped = float(round(capped))
        cents = int((Decimal(str(capped)) * 100).to_integral_value(rounding=ROUND_DOWN))
        final_val = cents / 100.0
        if final_val <= 0:
            continue
        rounded[idx] = final_val
        used_cents += cents
        scope_used[c.scope_id] += final_val

    return rounded


def optimize_budget(
    client_budget_usd: float,
    primary_objective: str,
    enriched_pairs: list[dict[str, Any]],
    protected_metric_limit: float | None = None,
    protected_metric_operator: str = "<=",
    excluded_scope_ids: set[str] | None = None,
    excluded_ad_ids: set[str] | None = None,
    allow_low_confidence_exploration: bool = False,
) -> dict[str, Any]:
    """Solve constrained marketing budget allocation with SciPy SLSQP & exact efficiency ranking."""
    budget = round(max(0.0, float(client_budget_usd or 0.0)), 2)
    objective_mode = infer_objective_mode(primary_objective)

    candidates, rejected = evaluate_candidates(
        client_budget_usd=budget,
        enriched_pairs=enriched_pairs,
        protected_metric_limit=protected_metric_limit,
        protected_metric_operator=protected_metric_operator,
        excluded_scope_ids=excluded_scope_ids,
        excluded_ad_ids=excluded_ad_ids,
        allow_low_confidence_exploration=allow_low_confidence_exploration,
    )

    if budget <= 0 or not candidates:
        return {
            "objective_mode": objective_mode,
            "solver_status": "no_feasible_rollout_candidates",
            "allocations": [],
            "allocated_total_usd": 0.0,
            "unallocated_budget_usd": budget,
            "rejected_candidates": rejected,
            "total_expected_outcomes": 0.0,
        }

    # Special rule: full-budget exclusive single-arm alternatives ("Use at most one and leave unallocated if negative net value")
    if any(c.exclusive_single_arm for c in candidates):
        best_cand: CandidateArm | None = None
        best_net = 0.0
        best_outcomes = 0
        for c in candidates:
            reserve_price = c.max_spend_usd
            proj_outcomes = math.floor(reserve_price * (c.hist_outcomes / c.hist_spend_usd))
            unit_val = c.unit_net_value_usd if c.unit_net_value_usd is not None else (c.hist_net_value_usd / c.hist_outcomes)
            proj_net = proj_outcomes * unit_val - reserve_price
            if proj_net > best_net:
                best_net = proj_net
                best_cand = c
                best_outcomes = proj_outcomes
            else:
                if proj_net <= 0:
                    rejected.append(
                        {
                            "scope_id": c.scope_id,
                            "ad_id": c.ad_id,
                            "market": c.market,
                            "placement": c.placement,
                            "reasons": [
                                f"Projected full-block net value ${proj_net:,.2f} <= $0 (projected {proj_outcomes} outcomes)."
                            ],
                        }
                    )

        if best_cand is None:
            return {
                "objective_mode": objective_mode,
                "solver_status": "no_positive_net_value_reservation",
                "allocations": [],
                "allocated_total_usd": 0.0,
                "unallocated_budget_usd": budget,
                "rejected_candidates": rejected,
                "total_expected_outcomes": 0.0,
            }

        alloc_amt = round(best_cand.max_spend_usd, 2)
        unalloc = round(max(0.0, budget - alloc_amt), 2)
        return {
            "objective_mode": objective_mode,
            "solver_status": "exclusive_net_value_selected",
            "allocations": [
                AllocationItem(
                    scope_id=best_cand.scope_id,
                    ad_id=best_cand.ad_id,
                    market=best_cand.market,
                    audience=best_cand.audience,
                    placement=best_cand.placement,
                    allocated_budget_usd=alloc_amt,
                    expected_outcomes=float(best_outcomes),
                    expected_cost_per_outcome_usd=round(alloc_amt / max(1, best_outcomes), 2),
                    expected_protected_metric=best_cand.protected_metric_value,
                    confidence_label=best_cand.confidence_label,
                    rationale=(
                        f"Exclusive full-block reservation ${alloc_amt:,.2f}: projected {best_outcomes} outcomes, "
                        f"projected net value ${best_net:,.2f}."
                    ),
                )
            ],
            "allocated_total_usd": alloc_amt,
            "unallocated_budget_usd": unalloc,
            "rejected_candidates": rejected,
            "total_expected_outcomes": float(best_outcomes),
        }

    # Standard multi-placement constrained optimization:
    # Within the same scope, pick efficiency winner(s) first and allocate up to scope/ad caps
    def arm_efficiency_score(c: CandidateArm) -> float:
        if objective_mode == "maximize_net_value":
            if c.unit_net_value_usd is not None:
                return (c.hist_outcomes * c.unit_net_value_usd - c.hist_spend_usd) / max(1e-6, c.hist_spend_usd)
            if c.hist_net_value_usd != 0:
                return c.hist_net_value_usd / max(1e-6, c.hist_spend_usd)
        if objective_mode == "maximize_confirmed_outcomes":
            return c.hist_outcomes / max(1e-6, c.hist_spend_usd)
        # cost_per_outcome: higher outcomes per dollar == lower CPO
        return c.hist_outcomes / max(1e-6, c.hist_spend_usd)

    n = len(candidates)
    bounds = [(0.0, max(0.0, c.max_spend_usd)) for c in candidates]
    constraints: list[dict[str, Any]] = [
        {"type": "ineq", "fun": lambda x, b=budget: b - float(np.sum(x))},
    ]

    scope_indices: dict[str, list[int]] = defaultdict(list)
    for idx, c in enumerate(candidates):
        scope_indices[c.scope_id].append(idx)

    for sid, idxs in scope_indices.items():
        cap = candidates[idxs[0]].scope_spend_limit_usd
        if cap is not None:
            constraints.append(
                {
                    "type": "ineq",
                    "fun": lambda x, i_list=idxs, lim=cap: lim - float(sum(x[i] for i in i_list)),
                }
            )

    if protected_metric_limit is not None:
        observed_idxs = [i for i, c in enumerate(candidates) if c.protected_metric_value is not None]
        if observed_idxs:
            if (protected_metric_operator or "<=").strip() == ">=":
                constraints.append(
                    {
                        "type": "ineq",
                        "fun": lambda x, i_list=observed_idxs, lim=protected_metric_limit: sum(
                            (float(candidates[i].protected_metric_value or 0.0) - lim)
                            * (float(x[i]) / max(1e-6, candidates[i].hist_cpo_usd))
                            for i in i_list
                        ),
                    }
                )
            else:
                constraints.append(
                    {
                        "type": "ineq",
                        "fun": lambda x, i_list=observed_idxs, lim=protected_metric_limit: sum(
                            (lim - float(candidates[i].protected_metric_value or 0.0))
                            * (float(x[i]) / max(1e-6, candidates[i].hist_cpo_usd))
                            for i in i_list
                        ),
                    }
                )

    def objective_fn(x: np.ndarray) -> float:
        total_val = 0.0
        for i, c in enumerate(candidates):
            spend = max(0.0, float(x[i]))
            rate = arm_efficiency_score(c)
            # Mild concave regularization breaks ties toward highest-efficiency arm first
            total_val += rate * spend - 1e-4 * (spend ** 2) / max(1.0, c.max_spend_usd)
        return -total_val

    # Greedy efficiency-ordered waterfilling starting point (already exact feasible optimum for linear caps!)
    ranked_indices = sorted(range(n), key=lambda i: arm_efficiency_score(candidates[i]), reverse=True)
    x0 = np.zeros(n, dtype=float)
    rem = budget
    scope_rem: dict[str, float] = {
        sid: (
            candidates[idxs[0]].scope_spend_limit_usd
            if candidates[idxs[0]].scope_spend_limit_usd is not None
            else budget
        )
        for sid, idxs in scope_indices.items()
    }
    for idx in ranked_indices:
        c = candidates[idx]
        give = min(rem, c.max_spend_usd, scope_rem[c.scope_id])
        if give > 0:
            x0[idx] = give
            rem -= give
            scope_rem[c.scope_id] -= give

    res = minimize(
        objective_fn,
        x0,
        method="SLSQP",
        bounds=bounds,
        constraints=constraints,
        options={"maxiter": 250, "ftol": 1e-6},
    )

    best_x = res.x if res.success and np.all(np.isfinite(res.x)) else x0
    # Guard against SLSQP under-allocating feasible positive-value budget relative to x0
    if float(np.sum(best_x)) + 1.0 < float(np.sum(x0)) and objective_fn(x0) <= objective_fn(best_x) + 1e-4:
        best_x = x0

    final_spends = _round_allocations_safely(best_x, candidates, budget, arm_efficiency_score)

    allocations: list[AllocationItem] = []
    allocated_total = 0.0
    total_expected_outcomes = 0.0

    for c, spend in zip(candidates, final_spends):
        if spend <= 0:
            continue
        exp_y = forecast_outcomes(
            spend, c.hist_spend_usd, c.hist_outcomes, c.alpha, c.haircut
        )
        exp_cpo = round(spend / exp_y, 2) if exp_y > 0 else None
        allocated_total = round(allocated_total + spend, 2)
        total_expected_outcomes += exp_y

        rationale_parts = [
            f"Pre-cutoff empirical CPO=${c.hist_cpo_usd:,.2f} ({int(c.hist_outcomes)} outcomes on ${c.hist_spend_usd:,.2f} spend)",
            f"alpha={c.alpha}",
        ]
        if c.protected_metric_value is not None:
            rationale_parts.append(
                f"protected={c.protected_metric_value:.4g} ({c.protected_metric_operator} {c.protected_metric_limit})"
            )
        if c.reasons:
            rationale_parts.append("caps: " + "; ".join(c.reasons))

        allocations.append(
            AllocationItem(
                scope_id=c.scope_id,
                ad_id=c.ad_id,
                market=c.market,
                audience=c.audience,
                placement=c.placement,
                allocated_budget_usd=round(spend, 2),
                expected_outcomes=round(exp_y, 2),
                expected_cost_per_outcome_usd=exp_cpo,
                expected_protected_metric=c.protected_metric_value,
                confidence_label=c.confidence_label,
                rationale=". ".join(rationale_parts),
            )
        )

    unallocated = round(max(0.0, budget - allocated_total), 2)

    return {
        "objective_mode": objective_mode,
        "solver_status": "converged" if res.success else f"greedy_feasible_fallback ({res.message})",
        "allocations": allocations,
        "allocated_total_usd": allocated_total,
        "unallocated_budget_usd": unallocated,
        "rejected_candidates": rejected,
        "total_expected_outcomes": round(total_expected_outcomes, 2),
    }
