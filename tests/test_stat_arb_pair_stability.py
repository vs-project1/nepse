import pytest
import time
from backend.db import init_db, save_cached_stock
from backend.strategies.stat_arb import StatisticalArbitrageStrategy

def test_stat_arb_stability_rejections():
    init_db()
    
    # 1. Seed Y details & history (NIFRA)
    now = int(time.time())
    timestamps = [now - (100 - i) * 86400 for i in range(100)]
    closes_y = [100.0 + i * 0.1 for i in range(100)]
    
    det_y = {
        "props": {
            "stock_info": {"sector": "Investment"}
        }
    }
    hist_y = {
        "t": timestamps,
        "o": closes_y,
        "h": [c + 1.0 for c in closes_y],
        "l": [c - 1.0 for c in closes_y],
        "c": closes_y,
        "v": [5000.0] * 100
    }
    save_cached_stock("NIFRA", det_y, hist_y, False)
    
    # 2. Seed X details & history (AHPC) - same sector but let's make it borderline or non-cointegrated
    # Price moves randomly so it fails cointegration ADF stationarity
    closes_x = [100.0 + (i % 2) * 5.0 for i in range(100)]
    det_x = {
        "props": {
            "stock_info": {"sector": "Investment"}
        }
    }
    hist_x = {
        "t": timestamps,
        "o": closes_x,
        "h": [c + 1.0 for c in closes_x],
        "l": [c - 1.0 for c in closes_x],
        "c": closes_x,
        "v": [5000.0] * 100
    }
    save_cached_stock("AHPC", det_x, hist_x, False)
    
    sas = StatisticalArbitrageStrategy()
    data = {
        "symbol": "NIFRA",
        "details": det_y,
        "history": hist_y
    }
    
    # Run signal evaluation - should return NEUTRAL because AHPC and NIFRA are not cointegrated
    res = sas.generate_signals(data)
    assert res["signal"] == "NEUTRAL"
    assert res["confidence"] == 0.0
    assert "No cointegrated" in res["reason"]
