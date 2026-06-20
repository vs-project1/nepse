import pytest
import math
from backend.quant import (
    compute_sma,
    compute_rsi,
    compute_bollinger_bands,
    compute_atr,
    get_quant_analysis
)

def test_indicators_math():
    prices = [100.0 + i for i in range(250)]
    
    # SMA 200
    sma200 = compute_sma(prices, 200)
    assert len(sma200) == len(prices)
    assert sma200[198] is None
    assert sma200[199] is not None
    
    # SMA with less data points than period should return all Nones
    sma_short = compute_sma([100.0, 101.0], 5)
    assert all(x is None for x in sma_short)
    
    # RSI should be between 0 and 100
    rsi14 = compute_rsi(prices, 14)
    assert len(rsi14) == len(prices)
    assert rsi14[0] is None
    for val in rsi14:
        if val is not None:
            assert 0.0 <= val <= 100.0

    # Bollinger Bands
    upper, mid, lower = compute_bollinger_bands(prices, 20, 2.0)
    assert len(upper) == len(prices)
    assert len(mid) == len(prices)
    assert len(lower) == len(prices)
    for u, m, l in zip(upper, mid, lower):
        if u is not None:
            assert u >= m >= l

    # ATR
    highs = [p + 2.0 for p in prices]
    lows = [p - 2.0 for p in prices]
    closes = prices
    atr14 = compute_atr(highs, lows, closes, 14)
    assert len(atr14) == len(prices)
    assert atr14[0] is None
    for val in atr14:
        if val is not None:
            assert val >= 0.0

def test_get_quant_analysis():
    # Fetch quant signals for NIFRA
    analysis = get_quant_analysis("NIFRA")
    assert "dates" in analysis
    assert "prices" in analysis
    assert "sma20" in analysis
    assert "bb_upper" in analysis
    assert "bb_middle" in analysis
    assert "bb_lower" in analysis
    assert "atr" in analysis
    assert "signals" in analysis
    
    signals = analysis["signals"]
    assert "overall_rating" in signals
    assert "rsi" in signals
    assert "atr" in signals
    assert "bb_upper" in signals
    assert "bb_lower" in signals
    assert "volume_confirmed" in signals
    assert "trend_score" in signals
    assert "momentum_score" in signals
    assert "value_score" in signals
    assert 0.0 <= signals["overall_score_pct"] <= 100.0
