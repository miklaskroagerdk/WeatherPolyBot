from __future__ import annotations

import requests

from weatherpolybot.polymarket.models import Market

GAMMA_BASE = "https://gamma-api.polymarket.com"

# Tag slugs that contain weather-related markets
WEATHER_TAG_SLUGS = ["temperature", "weather", "climate-weather"]


class GammaClient:
    def __init__(self):
        self.session = requests.Session()
        self.session.headers["Accept"] = "application/json"

    def get_weather_markets(self, max_events: int = 200) -> list[Market]:
        """Fetch all active weather-related markets from Polymarket."""
        seen_ids: set[str] = set()
        markets: list[Market] = []

        for tag_slug in WEATHER_TAG_SLUGS:
            events = self._fetch_events(tag_slug, max_events=max_events)
            for event in events:
                for raw_market in event.get("markets", []):
                    m = Market.from_gamma_response(raw_market)
                    if m.id in seen_ids:
                        continue
                    if not m.active or m.closed:
                        continue
                    # Skip markets with no price data (already resolved)
                    if not m.outcome_prices or all(p in (0.0, 1.0) for p in m.outcome_prices):
                        continue
                    seen_ids.add(m.id)
                    markets.append(m)

        return markets

    def _fetch_events(self, tag_slug: str, max_events: int = 200) -> list[dict]:
        """Fetch events from Gamma API by tag_slug with pagination."""
        events: list[dict] = []
        offset = 0
        limit = 100

        while len(events) < max_events:
            resp = self.session.get(
                f"{GAMMA_BASE}/events",
                params={
                    "tag_slug": tag_slug,
                    "active": "true",
                    "closed": "false",
                    "limit": limit,
                    "offset": offset,
                },
                timeout=15,
            )
            resp.raise_for_status()
            data = resp.json()
            if not data:
                break
            events.extend(data)
            if len(data) < limit:
                break
            offset += limit

        return events[:max_events]

    def get_market_by_id(self, condition_id: str) -> Market | None:
        resp = self.session.get(
            f"{GAMMA_BASE}/markets",
            params={"condition_id": condition_id},
            timeout=15,
        )
        resp.raise_for_status()
        data = resp.json()
        if data:
            item = data[0] if isinstance(data, list) else data
            return Market.from_gamma_response(item)
        return None

    def get_market_by_slug(self, slug: str) -> Market | None:
        resp = self.session.get(
            f"{GAMMA_BASE}/markets",
            params={"slug": slug},
            timeout=15,
        )
        resp.raise_for_status()
        data = resp.json()
        if data:
            item = data[0] if isinstance(data, list) else data
            return Market.from_gamma_response(item)
        return None
