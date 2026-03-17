from __future__ import annotations

from datetime import datetime
from pydantic import BaseModel

from weatherpolybot.utils.units import c_to_f, kph_to_mph


class HourlyForecast(BaseModel):
    start_time: datetime
    temperature_c: float
    temperature_f: float
    precip_probability: float  # 0-1
    wind_speed_kph: float
    wind_speed_mph: float
    humidity_percent: float = 0.0
    timezone: str = "UTC"

    @classmethod
    def from_api_response(cls, hour_data: dict) -> HourlyForecast:
        temp = hour_data.get("temperature", {})
        temp_c = temp.get("degrees", 0.0)
        temp_unit = temp.get("unit", "CELSIUS")
        if temp_unit == "FAHRENHEIT":
            temp_f = temp_c
            temp_c = (temp_f - 32) * 5 / 9
        else:
            temp_f = c_to_f(temp_c)

        precip = hour_data.get("precipitation", {})
        precip_prob = precip.get("probability", {}).get("percent", 0) / 100.0

        wind = hour_data.get("wind", {})
        wind_speed = wind.get("speed", {})
        wind_kph = wind_speed.get("value", 0.0)
        wind_unit = wind_speed.get("unit", "KILOMETERS_PER_HOUR")
        if wind_unit == "MILES_PER_HOUR":
            wind_mph = wind_kph
            wind_kph = wind_mph / 0.621371
        else:
            wind_mph = kph_to_mph(wind_kph)

        humidity = hour_data.get("relativeHumidity", 0)

        interval = hour_data.get("interval", {})
        start_time_str = interval.get("startTime", "")
        tz = hour_data.get("timeZone", {}).get("id", "UTC")

        return cls(
            start_time=datetime.fromisoformat(start_time_str) if start_time_str else datetime.now(),
            temperature_c=round(temp_c, 1),
            temperature_f=round(temp_f, 1),
            precip_probability=round(precip_prob, 3),
            wind_speed_kph=round(wind_kph, 1),
            wind_speed_mph=round(wind_mph, 1),
            humidity_percent=humidity,
            timezone=tz,
        )


class DailyForecast(BaseModel):
    date: str  # YYYY-MM-DD
    high_c: float
    low_c: float
    high_f: float
    low_f: float
    precip_probability: float  # 0-1
    wind_speed_kph: float = 0.0
    wind_speed_mph: float = 0.0

    @classmethod
    def from_api_response(cls, day_data: dict) -> DailyForecast:
        day_info = day_data.get("daytimeForecast", day_data)
        night_info = day_data.get("nighttimeForecast", {})

        temp = day_info.get("temperature", {})
        high_c = temp.get("high", {}).get("degrees", 0.0)
        low_c = temp.get("low", {}).get("degrees", 0.0)

        precip = day_info.get("precipitation", {})
        precip_prob = precip.get("probability", {}).get("percent", 0) / 100.0

        date_str = day_data.get("interval", {}).get("startTime", "")[:10]

        return cls(
            date=date_str,
            high_c=round(high_c, 1),
            low_c=round(low_c, 1),
            high_f=round(c_to_f(high_c), 1),
            low_f=round(c_to_f(low_c), 1),
            precip_probability=round(precip_prob, 3),
        )
