import time
import numpy as np
import pytest
from fastapi.testclient import TestClient
from backend.main import app
from backend.db import init_db, save_cached_stock

client = TestClient(app)

def seed_mock_stock(symbol: str, sector: str, eps: float, book_value: float):
    details = {
        "props": {
            "symbol": symbol,
            "stock_info": {
                "full_name": f"Mock {symbol} Corp",
                "sector": sector
            },
            "latestPrice": {
                "today_price": 100.0,
                "percent_change": 0.5,
                "open": 99.5,
                "high": 101.0,
                "low": 99.0,
                "close": 100.0,
                "volume": 50000.0,
                "turn_over": 5000000.0
            },
            "masterData": {
                "eps": eps,
                "book_value": book_value,
                "shares_outstnading": 10000000.0
            },
            "all_stock_name": [
                {"symbol": "NIFRA", "full_name": "NIFRA Corp", "sector": "Investment"},
                {"symbol": "AHPC", "full_name": "AHPC Hydro", "sector": "Investment"}
            ]
        }
    }
    
    # 120 days of prices
    now_ts = int(time.time())
    timestamps = [now_ts - (120 - i) * 86400 for i in range(120)]
    closes = [100.0 + np.sin(i / 10.0) * 10.0 for i in range(120)]
    highs = [c + 1.0 for c in closes]
    lows = [c - 1.0 for c in closes]
    opens = closes
    volumes = [10000.0 + (i % 5) * 1000.0 for i in range(120)]
    
    history = {
        "s": "ok",
        "t": timestamps,
        "o": opens,
        "h": highs,
        "l": lows,
        "c": closes,
        "v": volumes
    }
    
    save_cached_stock(symbol, details, history, False)

def test_pairs_scan_endpoint():
    init_db()
    # Seed mock data to run offline
    seed_mock_stock("NIFRA", "Investment", 12.5, 140.0)
    seed_mock_stock("AHPC", "Investment", 8.0, 110.0)
    
    # Scan sector
    response = client.get("/api/pairs/scan?sector=Investment")
    assert response.status_code == 200
    data = response.json()
    assert isinstance(data, list)
    assert len(data) > 0
    assert data[0]["symbol1"] in ["NIFRA", "AHPC"]
    assert data[0]["symbol2"] in ["NIFRA", "AHPC"]
    assert "correlation" in data[0]
    assert "adf_tstat" in data[0]

def test_pairs_analyze_endpoint():
    init_db()
    # Seed mock data
    seed_mock_stock("NIFRA", "Investment", 12.5, 140.0)
    seed_mock_stock("AHPC", "Investment", 8.0, 110.0)
    
    response = client.get("/api/pairs/analyze?symbol1=NIFRA&symbol2=AHPC")
    assert response.status_code == 200
    data = response.json()
    assert data["symbol1"] == "NIFRA"
    assert data["symbol2"] == "AHPC"
    assert "spread" in data
    assert "zscores" in data
    assert "betas" in data
    assert "backtest" in data
    
    bt = data["backtest"]
    assert "total_return" in bt
    assert "sharpe_ratio" in bt
    assert "max_drawdown" in bt

def test_pairs_backtest_endpoint():
    init_db()
    # Seed mock data
    seed_mock_stock("NIFRA", "Investment", 12.5, 140.0)
    seed_mock_stock("AHPC", "Investment", 8.0, 110.0)
    
    response = client.get("/api/pairs/backtest?symbol1=NIFRA&symbol2=AHPC")
    assert response.status_code == 200
    data = response.json()
    assert "total_return" in data
    assert "sharpe_ratio" in data
    assert "max_drawdown" in data
