from __future__ import annotations

from datetime import datetime
from pydantic import BaseModel


class Token(BaseModel):
    token_id: str
    outcome: str


class Market(BaseModel):
    id: str
    question: str
    condition_id: str = ""
    slug: str = ""
    outcomes: list[str] = []
    outcome_prices: list[float] = []
    tokens: list[Token] = []
    end_date: datetime | None = None
    active: bool = True
    closed: bool = False
    volume: float = 0.0
    liquidity: float = 0.0
    description: str = ""
    resolution_source: str = ""
    group_slug: str = ""

    @property
    def yes_price(self) -> float:
        if self.outcome_prices and len(self.outcome_prices) >= 1:
            return self.outcome_prices[0]
        return 0.5

    @property
    def no_price(self) -> float:
        if self.outcome_prices and len(self.outcome_prices) >= 2:
            return self.outcome_prices[1]
        return 1.0 - self.yes_price

    @property
    def yes_token_id(self) -> str | None:
        for t in self.tokens:
            if t.outcome.lower() == "yes":
                return t.token_id
        return self.tokens[0].token_id if self.tokens else None

    @property
    def url(self) -> str:
        """Polymarket URL for this market."""
        if self.slug:
            return f"https://polymarket.com/event/{self.slug}"
        if self.condition_id:
            return f"https://polymarket.com/event/{self.condition_id}"
        return "https://polymarket.com"

    @property
    def no_token_id(self) -> str | None:
        for t in self.tokens:
            if t.outcome.lower() == "no":
                return t.token_id
        return self.tokens[1].token_id if len(self.tokens) > 1 else None

    @classmethod
    def from_gamma_response(cls, data: dict) -> Market:
        tokens = []
        outcomes = data.get("outcomes", [])
        if isinstance(outcomes, str):
            import json
            outcomes = json.loads(outcomes)

        raw_tokens = data.get("tokens", [])
        if isinstance(raw_tokens, str):
            import json
            raw_tokens = json.loads(raw_tokens)

        for t in raw_tokens:
            tokens.append(Token(
                token_id=t.get("token_id", ""),
                outcome=t.get("outcome", ""),
            ))

        prices_raw = data.get("outcomePrices", [])
        if isinstance(prices_raw, str):
            import json
            prices_raw = json.loads(prices_raw)
        prices = [float(p) for p in prices_raw] if prices_raw else []

        end_date = None
        if data.get("endDate"):
            try:
                end_date = datetime.fromisoformat(data["endDate"].replace("Z", "+00:00"))
            except (ValueError, AttributeError):
                pass

        return cls(
            id=data.get("id", ""),
            question=data.get("question", ""),
            condition_id=data.get("conditionId", data.get("condition_id", "")),
            slug=data.get("slug", ""),
            outcomes=outcomes,
            outcome_prices=prices,
            tokens=tokens,
            end_date=end_date,
            active=data.get("active", True),
            closed=data.get("closed", False),
            volume=float(data.get("volume", 0) or 0),
            liquidity=float(data.get("liquidity", 0) or 0),
            description=data.get("description", ""),
            resolution_source=data.get("resolutionSource", ""),
            group_slug=data.get("groupItemSlug", data.get("group_slug", "")),
        )
