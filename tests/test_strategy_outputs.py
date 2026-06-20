import pytest
import time
from backend.strategies.trend import TrendMomentumStrategy
from backend.strategies.mean_reversion import MeanReversionStrategy

def test_tms_and_mrs_outputs():
    # Construct mock data with 210 days of closes
    closes = [100.0 + i * 0.5 for i in range(210)]
    highs = [c + 2.0 for c in closes]
    lows = [c - 2.0 for c in closes]
    opens = closes
    timestamps = [int(time.time()) - (210 - i) * 86400 for i in range(210)]
    
    data = {
        "symbol": "TEST",
        "details": {
            "props": {
                "stock_info": {"sector": "Investment"}
            }
        },
        "history": {
            "t": timestamps,
            "o": opens,
            "h": highs,
            "l": lows,
            "c": closes,
            "v": [10000.0] * 210
        }
    }
    
    tms = TrendMomentumStrategy()
    tms_res = tms.generate_signals(data)
    assert "signal" in tms_res
    assert tms_res["signal"] in ["BUY", "SELL", "NEUTRAL"]
    assert "confidence" in tms_res
    assert 0.0 <= tms_res["confidence"] <= 100.0
    
    mrs = MeanReversionStrategy()
    mrs_res = mrs.generate_signals(data)
    assert "signal" in mrs_res
    assert mrs_res["signal"] in ["BUY", "SELL", "NEUTRAL"]
    assert "confidence" in mrs_res
    assert 0.0 <= mrs_res["confidence"] <= 100.0
