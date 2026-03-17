from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv


@dataclass(frozen=True)
class Settings:
    # Google Earth Engine (WeatherNext 2 ensembles - primary)
    gcp_project_id: str = ""
    # Google Maps Weather API (point forecasts - fallback)
    google_weather_api_key: str = ""
    # Polymarket CLOB trading
    polymarket_api_key: str = ""
    polymarket_api_secret: str = ""
    polymarket_api_passphrase: str = ""
    polymarket_private_key: str = ""
    polymarket_chain_id: int = 137  # Polygon mainnet
    # Trading
    dry_run: bool = True
    min_edge_threshold: float = 0.05
    max_position_fraction: float = 0.05
    bankroll: float = 1000.0
    kelly_multiplier: float = 0.25  # Quarter-Kelly
    forecast_cache_ttl: int = 3600  # 1 hour

    @property
    def has_earth_engine(self) -> bool:
        return bool(self.gcp_project_id)

    @property
    def has_weather_api(self) -> bool:
        return bool(self.google_weather_api_key)


def load_config(env_path: str | Path | None = None) -> Settings:
    """Load settings from .env file and environment variables."""
    if env_path:
        load_dotenv(env_path)
    else:
        load_dotenv()

    return Settings(
        gcp_project_id=os.getenv("GCP_PROJECT_ID", ""),
        google_weather_api_key=os.getenv("GOOGLE_MAPS_WEATHER_API_KEY", ""),
        polymarket_api_key=os.getenv("POLYMARKET_API_KEY", ""),
        polymarket_api_secret=os.getenv("POLYMARKET_API_SECRET", ""),
        polymarket_api_passphrase=os.getenv("POLYMARKET_API_PASSPHRASE", ""),
        polymarket_private_key=os.getenv("POLYMARKET_PRIVATE_KEY", ""),
        dry_run=os.getenv("DRY_RUN", "true").lower() in ("true", "1", "yes"),
        min_edge_threshold=float(os.getenv("MIN_EDGE_THRESHOLD", "0.05")),
        max_position_fraction=float(os.getenv("MAX_POSITION_FRACTION", "0.05")),
        bankroll=float(os.getenv("BANKROLL", "1000.0")),
    )
