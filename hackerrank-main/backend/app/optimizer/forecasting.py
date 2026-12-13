"""Nonlinear diminishing-returns outcome forecasting and uncertainty discounting."""

from __future__ import annotations

import math


def compute_diminishing_alpha(qualifying_outcomes: int, spend_usd: float) -> float:
    """Calibrate concavity exponent alpha in (0.65, 0.92] based on sample maturity."""
    if qualifying_outcomes >= 50 and spend_usd >= 1000:
        return 0.90
    if qualifying_outcomes >= 20:
        return 0.85
    if qualifying_outcomes >= 5:
        return 0.80
    return 0.72


def compute_confidence_haircut(
    qualifying_outcomes: int,
    missing_outcome_reports: int,
    missing_secondary_reports: int,
) -> float:
    """Conservative multiplier in [0.5, 1.0] reflecting report completeness."""
    sample_factor = min(1.0, 0.7 + 0.3 * (qualifying_outcomes / 20.0))
    penalty = 0.0
    if missing_outcome_reports > 0:
        penalty += 0.15
    if missing_secondary_reports > 0:
        penalty += 0.20
    return round(max(0.50, min(1.0, sample_factor - penalty)), 4)


def forecast_outcomes(
    allocated_spend: float,
    hist_spend: float,
    hist_outcomes: float,
    alpha: float,
    haircut: float = 1.0,
) -> float:
    """Concave response curve above historical spend; linear at or below historical scale."""
    if allocated_spend <= 0 or hist_spend <= 0 or hist_outcomes <= 0:
        return 0.0
    base_rate = hist_outcomes / hist_spend
    if allocated_spend <= hist_spend:
        raw_y = base_rate * allocated_spend
    else:
        raw_y = hist_outcomes * math.pow(allocated_spend / hist_spend, alpha)
    return max(0.0, raw_y * haircut)


def forecast_net_value(
    allocated_spend: float,
    expected_outcomes: float,
    hist_net_value: float,
    hist_outcomes: float,
    unit_net_value_usd: float | None = None,
) -> float:
    """Forecast expected net value using explicit unit value or empirical value per outcome."""
    if expected_outcomes <= 0:
        return -allocated_spend
    if unit_net_value_usd is not None:
        return expected_outcomes * unit_net_value_usd - allocated_spend
    if hist_outcomes > 0 and hist_net_value > 0:
        val_per_outcome = (hist_net_value + 0.0) / hist_outcomes
    else:
        val_per_outcome = 0.0
    return expected_outcomes * val_per_outcome - allocated_spend


def invert_fulfillment_cap_to_spend(
    fulfillment_limit: int | None,
    hist_spend: float,
    hist_outcomes: float,
    alpha: float,
    haircut: float = 1.0,
) -> float | None:
    """Convert max remaining capacity into maximum feasible spend cap."""
    if fulfillment_limit is None:
        return None
    if fulfillment_limit <= 0:
        return 0.0
    if hist_spend <= 0 or hist_outcomes <= 0:
        return 0.0
    effective_hist = hist_outcomes * haircut
    if effective_hist <= 0:
        return 0.0
    if fulfillment_limit <= effective_hist:
        return hist_spend * (fulfillment_limit / effective_hist)
    ratio = fulfillment_limit / effective_hist
    return hist_spend * math.pow(ratio, 1.0 / max(alpha, 0.5))


def infer_objective_mode(primary_objective: str) -> str:
    """Map request objective string onto standardized mathematical objective mode."""
    low = (primary_objective or "").lower()
    if any(k in low for k in ("net_value", "net value", "profit", "roas", "margin", "contribution")):
        return "maximize_net_value"
    if any(k in low for k in ("max_confirmed", "maximize", "volume", "total downloads", "qualified downloads", "scale")):
        return "maximize_confirmed_outcomes"
    if any(k in low for k in ("cost_per_outcome", "reduce", "minimize", "lower", "cost per", "cpo", "cpa", "efficiency")):
        return "minimize_cost_per_outcome"
    return "minimize_cost_per_outcome"
