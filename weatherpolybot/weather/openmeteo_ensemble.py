"""
Open-Meteo multi-model ensemble client.

Fetches ensemble forecasts from multiple independent weather models:
  - ECMWF IFS (51 members)
  - GFS Ensemble (31 members)
  - ICON Ensemble (40 members)
  - GEM Ensemble (21 members)

Combined: 140+ ensemble members across 4 independent models.
No API key required. Free. No restrictions on commercial use.

Endpoint: https://ensemble-api.open-meteo.com/v1/ensemble
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from datetime import date

import requests
from cachetools import TTLCache

logger = logging.getLogger(__name__)

API_URL = "https://ensemble-api.open-meteo.com/v1/ensemble"

# Models and their approximate member counts
ENSEMBLE_MODELS = [
    "ecmwf_ifs025",     # ECMWF IFS 0.25° — 51 members
    "gfs_seamless",     # GFS Ensemble — 31 members
    "icon_seamless",    # ICON Global — 40 members
    "gem_global",       # GEM Canada — 21 members
]

# Cache results for 1 hour
_cache: TTLCache = TTLCache(maxsize=256, ttl=3600)


@dataclass
class MultiModelForecast:
    """Aggregated ensemble forecast from multiple models for one date."""
    lat: float
    lng: float
    forecast_date: str  # YYYY-MM-DD
    models_used: list[str] = field(default_factory=list)

    # Each list has one value per ensemble member across all models
    temp_max_c: list[float] = field(default_factory=list)  # Daily max temp °C
    temp_min_c: list[float] = field(default_factory=list)  # Daily min temp °C
    precip_sum_mm: list[float] = field(default_factory=list)  # Daily precip mm
    wind_max_ms: list[float] = field(default_factory=list)  # Daily max wind m/s

    @property
    def temp_max_f(self) -> list[float]:
        return [round(c * 9 / 5 + 32, 1) for c in self.temp_max_c]

    @property
    def temp_min_f(self) -> list[float]:
        return [round(c * 9 / 5 + 32, 1) for c in self.temp_min_c]

    @property
    def wind_max_mph(self) -> list[float]:
        return [round(ms * 2.237, 1) for ms in self.wind_max_ms]

    @property
    def precip_inches(self) -> list[float]:
        return [round(mm / 25.4, 3) for mm in self.precip_sum_mm]

    @property
    def n_members(self) -> int:
        return len(self.temp_max_c)

    # --- Probability methods ---

    def prob_temp_max_above_c(self, threshold: float) -> float:
        if not self.temp_max_c:
            return 0.0
        return sum(1 for t in self.temp_max_c if t > threshold) / len(self.temp_max_c)

    def prob_temp_max_above_f(self, threshold: float) -> float:
        if not self.temp_max_f:
            return 0.0
        return sum(1 for t in self.temp_max_f if t > threshold) / len(self.temp_max_f)

    def prob_temp_max_eq_c(self, threshold: float) -> float:
        """P(rounded max temp == threshold)."""
        if not self.temp_max_c:
            return 0.0
        return sum(1 for t in self.temp_max_c if round(t) == round(threshold)) / len(self.temp_max_c)

    def prob_precip(self, threshold_mm: float = 0.25) -> float:
        if not self.precip_sum_mm:
            return 0.0
        return sum(1 for p in self.precip_sum_mm if p > threshold_mm) / len(self.precip_sum_mm)


def _fetch_with_retry(params: dict, max_attempts: int = 8) -> dict | None:
    """Fetch from Open-Meteo with exponential backoff."""
    import time
    for attempt in range(max_attempts):
        try:
            resp = requests.get(API_URL, params=params, timeout=30)
            if resp.status_code == 429:
                wait = 3 + (2 ** min(attempt, 5))  # 4s, 5s, 7s, 11s, 19s, 35s, 35s, 35s
                logger.debug(f"Rate limited (attempt {attempt+1}/{max_attempts}), waiting {wait}s...")
                time.sleep(wait)
                continue
            resp.raise_for_status()
            return resp.json()
        except requests.exceptions.HTTPError as e:
            if resp.status_code == 429 or "429" in str(e):
                wait = 3 + (2 ** min(attempt, 5))
                time.sleep(wait)
                continue
            logger.error(f"Open-Meteo API error: {e}")
            return None
        except (requests.exceptions.ConnectionError, requests.exceptions.Timeout):
            wait = 3 + (2 ** min(attempt, 4))
            logger.debug(f"Connection issue (attempt {attempt+1}/{max_attempts}), retrying in {wait}s...")
            time.sleep(wait)
            continue
        except Exception as e:
            logger.error(f"Open-Meteo unexpected error: {e}")
            return None
    return None


def fetch_ensemble_forecasts(
    lat: float,
    lng: float,
    forecast_days: int = 16,
    models: list[str] | None = None,
) -> dict[str, MultiModelForecast]:
    """
    Fetch multi-model ensemble forecasts for a location.

    Returns dict mapping date string (YYYY-MM-DD) -> MultiModelForecast.
    Uses aggressive caching: rounds lat/lng to 2 decimal places so all
    markets for the same city share one API call.
    """
    if models is None:
        models = ENSEMBLE_MODELS

    # Round to 2 decimals — all markets for same city hit cache
    lat_r = round(lat, 2)
    lng_r = round(lng, 2)
    cache_key = f"{lat_r},{lng_r}"
    if cache_key in _cache:
        return _cache[cache_key]

    params = {
        "latitude": round(lat, 4),
        "longitude": round(lng, 4),
        "models": ",".join(models),
        "daily": "temperature_2m_max,temperature_2m_min,precipitation_sum,wind_speed_10m_max",
        "timezone": "auto",
        "forecast_days": min(forecast_days, 16),
    }

    data = _fetch_with_retry(params)
    if data is None:
        logger.warning("Open-Meteo: max retries exceeded — skipping this location")
        return {}

    daily = data.get("daily", {})
    dates = daily.get("time", [])

    if not dates:
        return {}

    # Parse all ensemble member columns
    # Keys look like: temperature_2m_max_member01_icon_seamless_eps
    # or the mean: temperature_2m_max_icon_seamless_eps

    results: dict[str, MultiModelForecast] = {}

    for i, date_str in enumerate(dates):
        forecast = MultiModelForecast(
            lat=lat,
            lng=lng,
            forecast_date=date_str,
        )

        for key, values in daily.items():
            if key == "time" or values is None:
                continue
            if i >= len(values) or values[i] is None:
                continue

            val = values[i]

            # Extract model name from key
            model_name = _extract_model(key)
            if model_name and model_name not in forecast.models_used:
                forecast.models_used.append(model_name)

            # Only take member columns (skip the mean/control)
            is_member = "member" in key

            if not is_member:
                # This is the control run — still include it as one member
                if "temperature_2m_max" in key and key.startswith("temperature_2m_max_"):
                    # Skip - this is the control, we'll use members
                    # Actually include control as member 0
                    if key.count("_") <= 5:  # control run (not a member key)
                        forecast.temp_max_c.append(val)
                elif "temperature_2m_min" in key and key.startswith("temperature_2m_min_"):
                    if key.count("_") <= 5:
                        forecast.temp_min_c.append(val)
                elif "precipitation_sum" in key and key.startswith("precipitation_sum_"):
                    if key.count("_") <= 4:
                        forecast.precip_sum_mm.append(val)
                elif "wind_speed_10m_max" in key and key.startswith("wind_speed_10m_max_"):
                    if key.count("_") <= 6:
                        forecast.wind_max_ms.append(val)
                continue

            # Member column
            if "temperature_2m_max" in key:
                forecast.temp_max_c.append(val)
            elif "temperature_2m_min" in key:
                forecast.temp_min_c.append(val)
            elif "precipitation_sum" in key:
                forecast.precip_sum_mm.append(val)
            elif "wind_speed_10m_max" in key:
                forecast.wind_max_ms.append(val)

        results[date_str] = forecast

    _cache[cache_key] = results
    return results


def get_forecast_for_date(
    lat: float,
    lng: float,
    target_date: date,
) -> MultiModelForecast | None:
    """Convenience: get ensemble forecast for a specific date."""
    forecasts = fetch_ensemble_forecasts(lat, lng)
    return forecasts.get(target_date.isoformat())


def _extract_model(key: str) -> str | None:
    """Extract model name from a column key."""
    for model in ENSEMBLE_MODELS:
        # Model names in keys use underscores and _eps suffix
        model_key = model.replace(".", "")
        if model_key in key:
            return model
    # Check common suffixes
    if "icon_seamless" in key:
        return "icon_seamless"
    if "gfs" in key:
        return "gfs_seamless"
    if "ecmwf" in key:
        return "ecmwf_ifs025"
    if "gem" in key:
        return "gem_global"
    return None
