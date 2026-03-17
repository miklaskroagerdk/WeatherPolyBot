from __future__ import annotations

import requests
from cachetools import TTLCache

from weatherpolybot.config import Settings
from weatherpolybot.weather.models import DailyForecast, HourlyForecast

# Cache: (lat_rounded, lng_rounded, forecast_type) -> response
_cache: TTLCache = TTLCache(maxsize=256, ttl=3600)

BASE_URL = "https://weather.googleapis.com/v1"


class WeatherClient:
    def __init__(self, settings: Settings):
        self.api_key = settings.google_weather_api_key
        self.session = requests.Session()

    def _cache_key(self, lat: float, lng: float, kind: str) -> str:
        return f"{round(lat, 2)},{round(lng, 2)},{kind}"

    def get_hourly_forecast(
        self, lat: float, lng: float, hours: int = 240
    ) -> list[HourlyForecast]:
        """Fetch hourly forecast (up to 10 days)."""
        cache_key = self._cache_key(lat, lng, f"hourly_{hours}")
        if cache_key in _cache:
            return _cache[cache_key]

        all_hours: list[HourlyForecast] = []
        page_token = None

        while True:
            params: dict = {
                "key": self.api_key,
                "location.latitude": lat,
                "location.longitude": lng,
                "hours": hours,
            }
            if page_token:
                params["pageToken"] = page_token

            resp = self.session.get(f"{BASE_URL}/forecast/hours:lookup", params=params)
            resp.raise_for_status()
            data = resp.json()

            for hour_data in data.get("forecastHours", []):
                all_hours.append(HourlyForecast.from_api_response(hour_data))

            page_token = data.get("nextPageToken")
            if not page_token:
                break

        _cache[cache_key] = all_hours
        return all_hours

    def get_daily_forecast(
        self, lat: float, lng: float, days: int = 10
    ) -> list[DailyForecast]:
        """Fetch daily forecast (up to 10 days)."""
        cache_key = self._cache_key(lat, lng, f"daily_{days}")
        if cache_key in _cache:
            return _cache[cache_key]

        params = {
            "key": self.api_key,
            "location.latitude": lat,
            "location.longitude": lng,
            "days": days,
        }
        resp = self.session.get(f"{BASE_URL}/forecast/days:lookup", params=params)
        resp.raise_for_status()
        data = resp.json()

        forecasts = [
            DailyForecast.from_api_response(d)
            for d in data.get("forecastDays", [])
        ]

        _cache[cache_key] = forecasts
        return forecasts
