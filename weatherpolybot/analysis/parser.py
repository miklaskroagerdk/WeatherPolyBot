from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime

from weatherpolybot.utils.geo import geocode, CITY_COORDS

# Month name -> number
MONTHS = {
    "january": 1, "february": 2, "march": 3, "april": 4,
    "may": 5, "june": 6, "july": 7, "august": 8,
    "september": 9, "october": 10, "november": 11, "december": 12,
    "jan": 1, "feb": 2, "mar": 3, "apr": 4,
    "jun": 6, "jul": 7, "aug": 8, "sep": 9, "sept": 9,
    "oct": 10, "nov": 11, "dec": 12,
}


@dataclass
class ParsedCondition:
    location: str
    lat: float
    lng: float
    metric: str  # "temperature_high", "temperature_low", "temperature", "precipitation", "wind_speed", "snowfall"
    threshold: float | None = None
    threshold_high: float | None = None  # For "between X-Y" ranges
    comparison: str = "gt"  # "gt", "lt", "gte", "lte", "eq", "between"
    unit: str = "F"  # "F", "C", "inches", "mph"
    target_date: date | None = None
    target_date_range: tuple[date, date] | None = None


def parse_weather_market(question: str, description: str = "") -> ParsedCondition | None:
    """
    Parse a Polymarket weather market question into a structured condition.

    Handles formats like:
      - "Will the highest temperature in London be 15°C on March 17?"
      - "Will the highest temperature in Dallas be between 58-59°F on March 17?"
      - "Will the highest temperature in Seoul be 13°C or higher on March 17?"
      - "Will the highest temperature in Toronto be -1°C or higher on March 17?"
      - "Will the lowest temperature in NYC be 30°F or below on March 18?"
    """
    text = question.strip()

    # Try the primary Polymarket format first (handles ~95% of markets)
    result = _parse_polymarket_temp(text)
    if result:
        return result

    # Try precipitation patterns
    result = _parse_precipitation(text)
    if result:
        return result

    # Fallback: find any known city + temperature number
    return _fallback_parse(text, description)


def _parse_polymarket_temp(text: str) -> ParsedCondition | None:
    """
    Parse the standard Polymarket temperature format:
    "Will the highest/lowest temperature in <City> be <condition> on <Date>?"
    """
    # Master pattern for Polymarket temperature questions
    # Handles: highest/lowest temperature in <City> be <condition> on <date>
    m = re.match(
        r"will\s+the\s+(highest|lowest)\s+temperature\s+in\s+(.+?)\s+be\s+"
        r"(.+?)\s+on\s+(.+?)(?:\s*\?)?$",
        text, re.IGNORECASE,
    )
    if not m:
        return None

    high_low = m.group(1).lower()
    location_str = m.group(2).strip()
    condition_str = m.group(3).strip()
    date_str = m.group(4).strip().rstrip("?")

    # Geocode the location
    coords = geocode(location_str)
    if not coords:
        return None

    metric = "temperature_high" if high_low == "highest" else "temperature_low"
    target_date = _parse_date_str(date_str)

    # Parse the condition part
    threshold, threshold_high, comparison, unit = _parse_condition(condition_str)
    if threshold is None:
        return None

    return ParsedCondition(
        location=location_str,
        lat=coords[0],
        lng=coords[1],
        metric=metric,
        threshold=threshold,
        threshold_high=threshold_high,
        comparison=comparison,
        unit=unit,
        target_date=target_date,
    )


def _parse_condition(s: str) -> tuple[float | None, float | None, str, str]:
    """
    Parse a condition string into (threshold, threshold_high, comparison, unit).

    Handles:
      "15°C"                   -> (15, None, "eq", "C")
      "-3°C"                   -> (-3, None, "eq", "C")
      "13°C or higher"         -> (13, None, "gte", "C")
      "-1°C or higher"         -> (-1, None, "gte", "C")
      "33°C or below"          -> (33, None, "lte", "C")
      "between 58-59°F"        -> (58, 59, "between", "F")
      "between 50-51°F"        -> (50, 51, "between", "F")
      "60°F or higher"         -> (60, None, "gte", "F")
      "55°F or below"          -> (55, None, "lte", "F")
    """
    s = s.strip()

    # Pattern: "between X-Y°U"
    m = re.match(r"between\s+(-?\d+)\s*[-–]\s*(-?\d+)\s*°?\s*(F|C)", s, re.IGNORECASE)
    if m:
        lo = float(m.group(1))
        hi = float(m.group(2))
        unit = m.group(3).upper()
        return (lo, hi, "between", unit)

    # Pattern: "X°U or higher" / "X°U or above"
    m = re.match(r"(-?\d+)\s*°?\s*(F|C)\s+or\s+(?:higher|above|more)", s, re.IGNORECASE)
    if m:
        threshold = float(m.group(1))
        unit = m.group(2).upper()
        return (threshold, None, "gte", unit)

    # Pattern: "X°U or below" / "X°U or lower"
    m = re.match(r"(-?\d+)\s*°?\s*(F|C)\s+or\s+(?:below|lower|less)", s, re.IGNORECASE)
    if m:
        threshold = float(m.group(1))
        unit = m.group(2).upper()
        return (threshold, None, "lte", unit)

    # Pattern: exact "X°U"
    m = re.match(r"(-?\d+)\s*°?\s*(F|C)", s, re.IGNORECASE)
    if m:
        threshold = float(m.group(1))
        unit = m.group(2).upper()
        return (threshold, None, "eq", unit)

    return (None, None, "gt", "F")


def _parse_precipitation(text: str) -> ParsedCondition | None:
    """Parse precipitation/rain/snow market questions."""
    # "Will there be rain/precipitation/snow in <City> on <Date>?"
    m = re.match(
        r"will\s+(?:there\s+be\s+)?(?:any\s+)?(rain|precipitation|snow(?:fall)?)\s+in\s+(.+?)\s+"
        r"(?:on|this|next)\s+(.+?)(?:\s*\?)?$",
        text, re.IGNORECASE,
    )
    if m:
        weather_type = m.group(1).lower()
        location_str = m.group(2).strip()
        date_str = m.group(3).strip().rstrip("?")
        coords = geocode(location_str)
        if not coords:
            return None
        metric = "snowfall" if "snow" in weather_type else "precipitation"
        return ParsedCondition(
            location=location_str, lat=coords[0], lng=coords[1],
            metric=metric, comparison="gt",
            target_date=_parse_date_str(date_str),
        )

    # "precipitation in <City> in/during <month>"
    m = re.match(
        r".*precipitation\s+in\s+(.+?)\s+(?:in|during|for)\s+(\w+(?:\s+\d{4})?)\s*\??$",
        text, re.IGNORECASE,
    )
    if m:
        location_str = m.group(1).strip()
        coords = geocode(location_str)
        if not coords:
            return None
        date_range = _parse_month_str(m.group(2).strip())
        return ParsedCondition(
            location=location_str, lat=coords[0], lng=coords[1],
            metric="precipitation", comparison="gt",
            target_date_range=date_range,
        )

    return None


def _fallback_parse(question: str, description: str) -> ParsedCondition | None:
    """Last-resort extraction: find a known city and a temperature number."""
    q_lower = question.lower()

    # Find location (longest match first, word boundary)
    found_location = None
    found_coords = None
    for city_name in sorted(CITY_COORDS.keys(), key=len, reverse=True):
        # Use word boundary to avoid matching "la" inside "Milan"
        pattern = r'\b' + re.escape(city_name) + r'\b'
        if re.search(pattern, q_lower):
            found_location = city_name
            found_coords = CITY_COORDS[city_name]
            break

    if not found_location or not found_coords:
        return None

    # Find a date
    target_date = None
    date_match = re.search(
        r"(?:on|by)\s+((?:january|february|march|april|may|june|july|august|"
        r"september|october|november|december|jan|feb|mar|apr|jun|jul|aug|sep|"
        r"sept|oct|nov|dec)\s+\d{1,2}(?:,?\s*\d{4})?)",
        q_lower,
    )
    if date_match:
        target_date = _parse_date_str(date_match.group(1))

    # Find temperature with unit
    temp_match = re.search(r"(-?\d+)\s*°?\s*(F|C|fahrenheit|celsius)", question, re.IGNORECASE)
    if temp_match:
        threshold = float(temp_match.group(1))
        unit = temp_match.group(2)[0].upper()

        metric = "temperature_high"
        comparison = "gt"
        if any(w in q_lower for w in ["below", "under", "drop", "low", "cold", "lowest"]):
            metric = "temperature_low"
            comparison = "lt"
        elif any(w in q_lower for w in ["highest", "high", "above", "over", "exceed"]):
            metric = "temperature_high"
            comparison = "gt"

        return ParsedCondition(
            location=found_location, lat=found_coords[0], lng=found_coords[1],
            metric=metric, threshold=threshold,
            comparison=comparison, unit=unit,
            target_date=target_date,
        )

    # Check for precipitation
    if any(w in q_lower for w in ["rain", "precipitation", "snow", "snowfall"]):
        metric = "snowfall" if "snow" in q_lower else "precipitation"
        return ParsedCondition(
            location=found_location, lat=found_coords[0], lng=found_coords[1],
            metric=metric, comparison="gt",
            target_date=target_date,
        )

    return None


def _parse_date_str(s: str | None) -> date | None:
    """Try to parse a date string like 'March 20', 'March 20, 2026', 'tomorrow'."""
    if not s:
        return None
    s = s.strip().rstrip("?").strip()

    today = date.today()

    if s.lower() == "tomorrow":
        from datetime import timedelta
        return today + timedelta(days=1)

    if s.lower() == "today":
        return today

    # Try "Month Day" or "Month Day, Year"
    for fmt in ("%B %d, %Y", "%B %d %Y", "%B %d", "%b %d, %Y", "%b %d %Y", "%b %d"):
        try:
            parsed = datetime.strptime(s, fmt).date()
            if parsed.year == 1900:  # No year provided
                parsed = parsed.replace(year=today.year)
                if parsed < today:
                    parsed = parsed.replace(year=today.year + 1)
            return parsed
        except ValueError:
            continue

    return None


def _parse_month_str(s: str) -> tuple[date, date] | None:
    """Parse a month string like 'March' or 'March 2026' into date range."""
    parts = s.lower().split()
    month_name = parts[0]
    month_num = MONTHS.get(month_name)
    if not month_num:
        return None

    year = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else date.today().year

    from calendar import monthrange
    _, last_day = monthrange(year, month_num)

    return (date(year, month_num, 1), date(year, month_num, last_day))
