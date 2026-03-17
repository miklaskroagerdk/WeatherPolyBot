"""
WeatherNext 2 client using Google Earth Engine.

Fetches ensemble forecasts (50 members) for real probability distributions
instead of point forecasts with Gaussian approximation.

Dataset: projects/gcp-public-data-weathernext/assets/weathernext_2_0_0
Resolution: 0.25° (~28km), 6-hour time steps, up to 15 days ahead
Variables: 2m temperature, precipitation, wind, pressure, humidity, etc.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta, date

import ee
from cachetools import TTLCache

logger = logging.getLogger(__name__)

ASSET_ID = "projects/gcp-public-data-weathernext/assets/weathernext_2_0_0"
NUM_ENSEMBLE_MEMBERS = 50

# Cache ensemble results for 1 hour
_cache: TTLCache = TTLCache(maxsize=128, ttl=3600)


@dataclass
class EnsembleForecast:
    """Forecast from all ensemble members for a specific location and time."""
    lat: float
    lng: float
    forecast_date: str  # YYYY-MM-DD
    forecast_hour: int  # lead time in hours
    init_time: str  # forecast initialization time

    # Each list has one value per ensemble member (up to 50)
    temperature_2m_k: list[float] = field(default_factory=list)  # Kelvin
    precipitation_6h_m: list[float] = field(default_factory=list)  # meters
    wind_u_10m: list[float] = field(default_factory=list)  # m/s
    wind_v_10m: list[float] = field(default_factory=list)  # m/s
    msl_pressure_pa: list[float] = field(default_factory=list)  # Pascals

    @property
    def temperature_2m_f(self) -> list[float]:
        """Convert Kelvin temperatures to Fahrenheit."""
        return [round((k - 273.15) * 9 / 5 + 32, 1) for k in self.temperature_2m_k]

    @property
    def temperature_2m_c(self) -> list[float]:
        """Convert Kelvin temperatures to Celsius."""
        return [round(k - 273.15, 1) for k in self.temperature_2m_k]

    @property
    def wind_speed_mph(self) -> list[float]:
        """Calculate wind speed in mph from U/V components."""
        return [
            round((u ** 2 + v ** 2) ** 0.5 * 2.237, 1)
            for u, v in zip(self.wind_u_10m, self.wind_v_10m)
        ]

    @property
    def precipitation_6h_inches(self) -> list[float]:
        """Convert precipitation from meters to inches."""
        return [round(p * 39.3701, 3) for p in self.precipitation_6h_m]

    @property
    def n_members(self) -> int:
        return len(self.temperature_2m_k)

    def prob_temp_above_f(self, threshold_f: float) -> float:
        """Probability that temperature exceeds threshold (Fahrenheit)."""
        temps = self.temperature_2m_f
        if not temps:
            return 0.0
        return sum(1 for t in temps if t > threshold_f) / len(temps)

    def prob_temp_below_f(self, threshold_f: float) -> float:
        """Probability that temperature is below threshold (Fahrenheit)."""
        temps = self.temperature_2m_f
        if not temps:
            return 0.0
        return sum(1 for t in temps if t < threshold_f) / len(temps)

    def prob_temp_above_c(self, threshold_c: float) -> float:
        temps = self.temperature_2m_c
        if not temps:
            return 0.0
        return sum(1 for t in temps if t > threshold_c) / len(temps)

    def prob_precip(self, threshold_inches: float = 0.01) -> float:
        """Probability of precipitation above threshold."""
        precip = self.precipitation_6h_inches
        if not precip:
            return 0.0
        return sum(1 for p in precip if p > threshold_inches) / len(precip)

    def prob_wind_above_mph(self, threshold_mph: float) -> float:
        speeds = self.wind_speed_mph
        if not speeds:
            return 0.0
        return sum(1 for s in speeds if s > threshold_mph) / len(speeds)


class WeatherNext2Client:
    """Client for WeatherNext 2 ensemble forecasts via Earth Engine."""

    def __init__(self, project_id: str):
        """
        Initialize the Earth Engine client.

        Args:
            project_id: Google Cloud project ID for Earth Engine access.
        """
        self.project_id = project_id
        self._initialized = False

    def _ensure_initialized(self):
        if not self._initialized:
            try:
                ee.Initialize(project=self.project_id)
            except Exception:
                # Try authenticating first
                ee.Authenticate()
                ee.Initialize(project=self.project_id)
            self._initialized = True

    def get_ensemble_forecast(
        self,
        lat: float,
        lng: float,
        target_date: date,
        bands: list[str] | None = None,
    ) -> list[EnsembleForecast]:
        """
        Get ensemble forecasts for a location and target date.

        Returns a list of EnsembleForecast objects, one per forecast hour
        that falls on the target date (typically 4 forecasts at 6h intervals).

        Args:
            lat: Latitude
            lng: Longitude
            target_date: The date to forecast for
            bands: Specific bands to fetch (default: temperature, precip, wind)
        """
        cache_key = f"{round(lat, 2)},{round(lng, 2)},{target_date.isoformat()}"
        if cache_key in _cache:
            return _cache[cache_key]

        self._ensure_initialized()

        if bands is None:
            bands = [
                "temperature_2m",
                "total_precipitation_6hr",
                "u_component_of_wind_10m",
                "v_component_of_wind_10m",
            ]

        point = ee.Geometry.Point([lng, lat])
        dataset = ee.ImageCollection(ASSET_ID)

        # Calculate lead time: how many hours from now to target date
        now = datetime.utcnow()
        target_start = datetime(target_date.year, target_date.month, target_date.day, 0, 0)
        target_end = target_start + timedelta(days=1)

        # Get the most recent initialization time
        # Filter for forecasts valid on the target date
        # We want forecast_hour values that map to our target date
        lead_hours_start = max(0, int((target_start - now).total_seconds() / 3600))
        lead_hours_end = lead_hours_start + 24

        # Get recent forecast runs (last 24 hours of init times)
        recent_init_start = (now - timedelta(hours=24)).strftime("%Y-%m-%dT%H:%M:%S")
        recent_init_end = now.strftime("%Y-%m-%dT%H:%M:%S")

        forecasts_by_hour: dict[int, EnsembleForecast] = {}

        # Query each ensemble member
        for member_id in range(NUM_ENSEMBLE_MEMBERS):
            try:
                filtered = (
                    dataset
                    .filter(ee.Filter.eq("ensemble_member", str(member_id)))
                    .filter(ee.Filter.gte("forecast_hour", lead_hours_start))
                    .filter(ee.Filter.lte("forecast_hour", lead_hours_end))
                    .filterDate(recent_init_start, recent_init_end)
                    .select(bands)
                    .sort("system:time_start", False)  # Most recent init first
                    .limit(4)  # Up to 4 forecast hours per day (6h intervals)
                )

                # Sample at the point
                sampled = filtered.map(
                    lambda img: img.set(
                        "sampled",
                        img.sample(region=point, scale=27830).first().toDictionary(bands),
                    ).set("fh", img.get("forecast_hour"))
                )

                info = sampled.getInfo()
                if not info or not info.get("features"):
                    continue

                for feature in info["features"]:
                    props = feature.get("properties", {})
                    fh = props.get("fh", 0)
                    sampled_data = props.get("sampled", {})

                    if not sampled_data:
                        continue

                    if fh not in forecasts_by_hour:
                        forecasts_by_hour[fh] = EnsembleForecast(
                            lat=lat,
                            lng=lng,
                            forecast_date=target_date.isoformat(),
                            forecast_hour=fh,
                            init_time=recent_init_end,
                        )

                    ef = forecasts_by_hour[fh]

                    if "temperature_2m" in sampled_data:
                        ef.temperature_2m_k.append(sampled_data["temperature_2m"])
                    if "total_precipitation_6hr" in sampled_data:
                        ef.precipitation_6h_m.append(sampled_data["total_precipitation_6hr"])
                    if "u_component_of_wind_10m" in sampled_data:
                        ef.wind_u_10m.append(sampled_data["u_component_of_wind_10m"])
                    if "v_component_of_wind_10m" in sampled_data:
                        ef.wind_v_10m.append(sampled_data["v_component_of_wind_10m"])

            except Exception as e:
                logger.warning(f"Error fetching ensemble member {member_id}: {e}")
                continue

        result = sorted(forecasts_by_hour.values(), key=lambda x: x.forecast_hour)
        _cache[cache_key] = result
        return result

    def get_ensemble_forecast_batch(
        self,
        lat: float,
        lng: float,
        target_date: date,
    ) -> list[EnsembleForecast]:
        """
        Optimized batch query: fetch all ensemble members in fewer EE calls
        by querying the full collection and grouping client-side.
        """
        cache_key = f"batch_{round(lat, 2)},{round(lng, 2)},{target_date.isoformat()}"
        if cache_key in _cache:
            return _cache[cache_key]

        self._ensure_initialized()

        bands = [
            "temperature_2m",
            "total_precipitation_6hr",
            "u_component_of_wind_10m",
            "v_component_of_wind_10m",
        ]

        point = ee.Geometry.Point([lng, lat])

        now = datetime.utcnow()
        target_start = datetime(target_date.year, target_date.month, target_date.day)

        lead_hours_start = max(0, int((target_start - now).total_seconds() / 3600))
        lead_hours_end = lead_hours_start + 24

        recent_init_start = (now - timedelta(hours=24)).strftime("%Y-%m-%dT%H:%M:%S")
        recent_init_end = now.strftime("%Y-%m-%dT%H:%M:%S")

        dataset = ee.ImageCollection(ASSET_ID)

        # Fetch ALL ensemble members at once, filtering by forecast hour range
        filtered = (
            dataset
            .filterDate(recent_init_start, recent_init_end)
            .filter(ee.Filter.gte("forecast_hour", lead_hours_start))
            .filter(ee.Filter.lte("forecast_hour", lead_hours_end))
            .select(bands)
        )

        # Sample all images at the point and extract values + metadata
        def sample_image(img):
            sample = img.sample(region=point, scale=27830).first()
            return ee.Feature(None, {
                "forecast_hour": img.get("forecast_hour"),
                "ensemble_member": img.get("ensemble_member"),
                "values": sample.toDictionary(bands),
            })

        sampled = filtered.map(sample_image)

        try:
            results = sampled.getInfo()
        except Exception as e:
            logger.error(f"Batch query failed: {e}")
            # Fall back to per-member query
            return self.get_ensemble_forecast(lat, lng, target_date)

        if not results or not results.get("features"):
            return []

        # Group by forecast hour
        forecasts_by_hour: dict[int, EnsembleForecast] = {}

        for feature in results["features"]:
            props = feature.get("properties", {})
            fh = props.get("forecast_hour", 0)
            values = props.get("values", {})

            if not values:
                continue

            if fh not in forecasts_by_hour:
                forecasts_by_hour[fh] = EnsembleForecast(
                    lat=lat,
                    lng=lng,
                    forecast_date=target_date.isoformat(),
                    forecast_hour=fh,
                    init_time=recent_init_end,
                )

            ef = forecasts_by_hour[fh]
            if "temperature_2m" in values:
                ef.temperature_2m_k.append(values["temperature_2m"])
            if "total_precipitation_6hr" in values:
                ef.precipitation_6h_m.append(values["total_precipitation_6hr"])
            if "u_component_of_wind_10m" in values:
                ef.wind_u_10m.append(values["u_component_of_wind_10m"])
            if "v_component_of_wind_10m" in values:
                ef.wind_v_10m.append(values["v_component_of_wind_10m"])

        result = sorted(forecasts_by_hour.values(), key=lambda x: x.forecast_hour)
        _cache[cache_key] = result
        return result
