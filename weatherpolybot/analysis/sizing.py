from __future__ import annotations


def kelly_fraction(
    model_prob: float,
    market_prob: float,
    multiplier: float = 0.25,
) -> float:
    """
    Calculate fractional Kelly bet size.

    For a binary market where you can buy YES at `market_prob` price:
      Full Kelly f = (model_prob / market_prob - 1) * market_prob / (1 - market_prob)
      Simplified: f = (model_prob - market_prob) / (1 - market_prob)  [for YES bets]
      For NO bets: f = (market_prob - model_prob) / market_prob

    We apply a fractional multiplier (default 0.25 = quarter Kelly) for safety.
    """
    if model_prob <= 0 or model_prob >= 1:
        return 0.0
    if market_prob <= 0 or market_prob >= 1:
        return 0.0

    edge = model_prob - market_prob

    if edge > 0:
        # Bet YES
        f = edge / (1.0 - market_prob)
    else:
        # Bet NO
        f = abs(edge) / market_prob

    f = max(0.0, f)
    return f * multiplier


def position_size(
    kelly_f: float,
    bankroll: float,
    max_fraction: float = 0.05,
) -> float:
    """Calculate dollar position size, capped at max_fraction of bankroll."""
    size = kelly_f * bankroll
    cap = max_fraction * bankroll
    return round(min(size, cap), 2)
