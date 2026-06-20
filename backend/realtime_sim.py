"""
Lightweight Real-Time Simulation Layer (spec §10).

This is a UX enhancement, NOT a real market feed. When the market is idle or the
scraped data is stale, it nudges the last known price with a small random-walk
noise term so the dashboard feels live:

    price(t+1) = price(t) + small_volatility_noise

It is intentionally conservative: the noise is a fraction of the estimated
volatility so simulated ticks stay close to the last real price.
"""

import math
import random
from typing import Dict, List, Optional


def estimate_volatility(closes: List[float], lookback: int = 20) -> float:
    """
    Estimate a relative daily volatility (std of returns) from recent closes.

    Returns a fraction (e.g. 0.012 == 1.2%); falls back to 0.5% when there is
    not enough data.
    """
    prices = [c for c in closes if c and c > 0]
    if len(prices) < 3:
        return 0.005

    window = prices[-lookback:]
    returns = []
    for i in range(1, len(window)):
        prev = window[i - 1]
        if prev > 0:
            returns.append((window[i] - prev) / prev)

    if not returns:
        return 0.005

    mean = sum(returns) / len(returns)
    variance = sum((r - mean) ** 2 for r in returns) / len(returns)
    vol = math.sqrt(variance)
    # Clamp to a sane intraday range.
    return max(0.001, min(0.05, vol))


def simulate_tick(
    base_price: float,
    volatility: float = 0.005,
    reason: str = "market idle",
) -> Dict:
    """
    Produce a single simulated price tick around base_price.

    The noise is scaled to ~25% of the per-step volatility so simulated ticks
    drift gently rather than jumping.
    """
    if base_price is None or base_price <= 0:
        return {
            "simulated": True,
            "price": base_price,
            "change": 0.0,
            "change_pct": 0.0,
            "reason": "no base price available",
        }

    step_sigma = volatility * 0.25 * base_price
    noise = random.gauss(0.0, step_sigma)
    sim_price = max(0.01, base_price + noise)
    change = sim_price - base_price

    return {
        "simulated": True,
        "price": round(sim_price, 2),
        "base_price": round(base_price, 2),
        "change": round(change, 2),
        "change_pct": round((change / base_price) * 100.0, 3) if base_price else 0.0,
        "volatility": round(volatility, 4),
        "reason": reason,
        "poll_interval_seconds": 7,  # spec §10: update every 5-10 seconds
    }
