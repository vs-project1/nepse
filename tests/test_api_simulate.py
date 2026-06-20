import pytest
import time
from fastapi.testclient import TestClient
from backend.main import app
from backend.db import init_db, save_cached_stock
from backend.realtime_sim import estimate_volatility, simulate_tick

client = TestClient(app)

def seed_test_stock(symbol: str, price: float):
    """Seed test stock cache data for testing simulation."""
    details = {
        "props": {
            "symbol": symbol,
            "isMarketOpen": False,
            "latestPrice": {
                "today_price": price,
                "percent_change": 0.0,
            }
        }
    }
    history = {
        "s": "ok",
        "t": [int(time.time()) - 86400 * i for i in range(10)],
        "o": [price] * 10,
        "h": [price] * 10,
        "l": [price] * 10,
        "c": [price] * 10,
        "v": [1000] * 10
    }
    save_cached_stock(symbol, details, history, False)

def test_estimate_volatility_edge_cases():
    # Less than 3 prices should fall back to 0.005
    assert estimate_volatility([]) == 0.005
    assert estimate_volatility([100.0]) == 0.005
    assert estimate_volatility([100.0, 101.0]) == 0.005
    
    # Static prices should have 0 variance, clamped to minimum 0.001
    assert estimate_volatility([100.0, 100.0, 100.0]) == 0.001
    
    # Sane volatility calculation for moving prices
    closes = [100.0, 102.0, 99.0, 101.0, 103.0]
    vol = estimate_volatility(closes)
    assert 0.001 <= vol <= 0.05

def test_simulate_tick_logic():
    # Invalid/empty base price returns fallback dictionary
    res_none = simulate_tick(None)
    assert res_none["simulated"] is True
    assert res_none["price"] is None
    assert res_none["change"] == 0.0
    
    res_zero = simulate_tick(0.0)
    assert res_zero["simulated"] is True
    assert res_zero["price"] == 0.0
    assert res_zero["change"] == 0.0

    # Valid base price produces tick within reasonable bounds
    base = 150.0
    vol = 0.02
    res = simulate_tick(base, vol, reason="test simulation")
    assert res["simulated"] is True
    assert res["base_price"] == base
    assert isinstance(res["price"], float)
    assert res["poll_interval_seconds"] == 7
    assert res["reason"] == "test simulation"
    # Simulated price should drift gently, not jump too far
    max_drift = base * vol * 0.25 * 4  # 4 standard deviations is extremely rare
    assert abs(res["price"] - base) <= max_drift + 2.0

def test_api_stock_simulate_endpoint():
    init_db()
    symbol = "SIMTEST"
    seed_test_stock(symbol, 200.0)
    
    response = client.get(f"/api/stock/{symbol}/simulate")
    assert response.status_code == 200
    data = response.json()
    
    assert data["simulated"] is True
    assert "price" in data
    assert isinstance(data["price"], float)
    assert "change" in data
    assert "change_pct" in data
    assert data["poll_interval_seconds"] == 7
    assert "reason" in data

def test_api_stock_simulate_invalid_symbol():
    init_db()
    # Requesting non-existent symbol simulation should return 404 (not found / fetch failed)
    response = client.get("/api/stock/NONEXISTENT/simulate")
    assert response.status_code == 404
