from __future__ import annotations

from datetime import date
from statistics import NormalDist

from weatherpolybot.analysis.parser import ParsedCondition
from weatherpolybot.utils.units import c_to_f
from weatherpolybot.weather.openmeteo_ensemble import MultiModelForecast


# ---------------------------------------------------------------------------
# Primary: Multi-model ensemble probability (Open-Meteo)
# ---------------------------------------------------------------------------

def calculate_multimodel_probability(
    forecast: MultiModelForecast,
    condition: ParsedCondition,
) -> float | None:
    """
    Calculate probability from multi-model ensemble members.
    140+ members across ECMWF, GFS, ICON, GEM — real distributions.
    """
    if condition.metric == "hurricane_category":
        return None

    if not forecast:
        return None

    if condition.metric in ("temperature_high", "temperature_low", "temperature"):
        return _multimodel_temp_prob(forecast, condition)

    if condition.metric in ("precipitation", "snowfall"):
        return _multimodel_precip_prob(forecast, condition)

    if condition.metric == "wind_speed":
        return _multimodel_wind_prob(forecast, condition)

    return None


def _multimodel_temp_prob(
    forecast: MultiModelForecast,
    condition: ParsedCondition,
) -> float | None:
    if condition.threshold is None:
        return None

    threshold = condition.threshold
    threshold_high = condition.threshold_high

    # Get the right temperature list based on high vs low
    if condition.metric == "temperature_low":
        if condition.unit == "C":
            temps = forecast.temp_min_c
        else:
            temps = forecast.temp_min_f
    else:
        if condition.unit == "C":
            temps = forecast.temp_max_c
        else:
            temps = forecast.temp_max_f

    if not temps:
        return None

    n = len(temps)
    matches = 0

    for t in temps:
        if condition.comparison == "between" and threshold_high is not None:
            if threshold <= t <= threshold_high:
                matches += 1
        elif condition.comparison == "eq":
            if round(t) == round(threshold):
                matches += 1
        elif condition.comparison in ("gt", "gte"):
            if t >= threshold:
                matches += 1
        elif condition.comparison in ("lt", "lte"):
            if t <= threshold:
                matches += 1

    prob = matches / n
    return max(0.01, min(0.99, prob))


def _multimodel_precip_prob(
    forecast: MultiModelForecast,
    condition: ParsedCondition,
) -> float | None:
    if not forecast.precip_sum_mm:
        return None

    threshold_mm = 0.25  # Default: any measurable precip
    if condition.threshold is not None:
        # Convert inches to mm if needed
        threshold_mm = condition.threshold * 25.4 if condition.unit == "inches" else condition.threshold

    n = len(forecast.precip_sum_mm)
    matches = sum(1 for p in forecast.precip_sum_mm if p > threshold_mm)
    prob = matches / n
    return max(0.01, min(0.99, prob))


def _multimodel_wind_prob(
    forecast: MultiModelForecast,
    condition: ParsedCondition,
) -> float | None:
    if condition.threshold is None or not forecast.wind_max_mph:
        return None

    n = len(forecast.wind_max_mph)
    matches = 0
    for w in forecast.wind_max_mph:
        if condition.comparison in ("gt", "gte"):
            if w >= condition.threshold:
                matches += 1
        elif condition.comparison in ("lt", "lte"):
            if w <= condition.threshold:
                matches += 1

    prob = matches / n
    return max(0.01, min(0.99, prob))


# ---------------------------------------------------------------------------
# Common helpers
# ---------------------------------------------------------------------------

def calculate_edge(model_prob: float, market_prob: float) -> float:
    """
    Edge = model probability - market implied probability.
    Positive = YES is undervalued, Negative = NO is undervalued.
    """
    return model_prob - market_prob


def suggested_side(edge: float) -> str:
    """Which side to bet based on edge sign."""
    return "YES" if edge > 0 else "NO"
