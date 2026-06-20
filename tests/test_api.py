import time
import numpy as np
import pytest
from fastapi.testclient import TestClient
from backend.main import app
from backend.db import init_db, save_cached_stock

client = TestClient(app)

def seed_mock_nifra():
    details = {
        "props": {
            "symbol": "NIFRA",
            "isMarketOpen": False,
            "latestPrice": {
                "today_price": 240.0,
                "percent_change": 0.5,
                "open": 239.5,
                "high": 241.0,
                "low": 238.0,
                "close": 240.0,
                "volume": 25000.0,
                "turn_over": 6000000.0
            },
            "stock_info": {
                "full_name": "Nepal Infrastructure Bank Limited",
                "sector": "Investment"
            },
            "masterData": {
                "eps": 12.0,
                "book_value": 140.0,
                "shares_outstnading": 10000000.0
            },
            "all_stock_name": [
                {"symbol": "NIFRA", "full_name": "Nepal Infrastructure Bank Limited", "sector": "Investment"}
            ],
            "quartesGrowths": [
                {"particulars": "netprofitttmqtrl_yoy_growth", "value": 0.08, "financial_date": "2026-03-31", "fiscal_year": "82/83", "quarter": 3},
                {"particulars": "netprofitqtrly_yoy_growth", "value": 0.08, "financial_date": "2026-03-31", "fiscal_year": "82/83", "quarter": 3}
            ]
        }
    }
    
    # 210 days of prices
    now_ts = int(time.time())
    timestamps = [now_ts - (210 - i) * 86400 for i in range(210)]
    closes = [200.0 + i * 0.2 for i in range(210)]
    highs = [c + 2.0 for c in closes]
    lows = [c - 2.0 for c in closes]
    opens = closes
    volumes = [10000.0 for _ in range(210)]
    
    history = {
        "s": "ok",
        "t": timestamps,
        "o": opens,
        "h": highs,
        "l": lows,
        "c": closes,
        "v": volumes
    }
    save_cached_stock("NIFRA", details, history, False)

def test_api_stock_details():
    init_db()
    seed_mock_nifra()
    
    # Fetch NIFRA detail
    response = client.get("/api/stock/NIFRA")
    assert response.status_code == 200
    data = response.json()
    assert data["symbol"] == "NIFRA"
    assert "name" in data
    assert "price" in data
    
    # Valuation range check
    assert "valuation_range" in data
    assert "floor" in data["valuation_range"]
    assert "ceiling" in data["valuation_range"]
    
    # Source tagging and confidence check
    assert "source" in data
    assert data["source"] in ["live", "cache", "stale"]
    assert "confidence" in data
    assert data["confidence"] in [1.0, 0.9, 0.5]
    assert "timestamp" in data
    
    # Financial history check (Option A logic)
    assert "financial_history" in data
    assert isinstance(data["financial_history"], list)
    assert len(data["financial_history"]) == 1
    q_hist = data["financial_history"][0]
    assert q_hist["fiscal_year"] == "82/83"
    assert q_hist["quarter"] == 3
    assert q_hist["netprofitqtrly_yoy_growth"] == 0.08
    assert q_hist["financial_date"] == "2026-03-31"
    
    # Dividend yield and Payout ratio check
    assert "dividend_yield" in data
    assert "payout_ratio" in data
    
    # Check history endpoint structure
    history_resp = client.get("/api/stock/NIFRA/history")
    assert history_resp.status_code == 200
    hist_data = history_resp.json()
    assert "dates" in hist_data
    assert "prices" in hist_data
    assert "bb_upper" in hist_data
    assert "atr" in hist_data
    assert "signals" in hist_data

def test_get_all_stocks():
    init_db()
    seed_mock_nifra()
    
    # Fetch autocomplete stocks list
    response = client.get("/api/stocks")
    assert response.status_code == 200
    data = response.json()
    assert isinstance(data, list)
    assert len(data) > 0
    assert "symbol" in data[0]
    assert "name" in data[0]


def test_api_simulate():
    init_db()
    seed_mock_nifra()
    
    response = client.get("/api/simulate/NIFRA")
    assert response.status_code == 200
    data = response.json()
    assert data["simulated"] is True
    assert "price" in data
    assert "change" in data
    assert "change_pct" in data
    assert "volatility" in data


def test_structure_quarterly_financials():
    from backend.main import structure_quarterly_financials
    growths = [
        {"particulars": "revenue_ttm", "value": 1000.0, "financial_date": "2026-03-31", "fiscal_year": "82/83", "quarter": 3},
        {"particulars": "net_profit_ttm", "value": 150.0, "financial_date": "2026-03-31", "fiscal_year": "82/83", "quarter": 3},
        # Different quarter
        {"particulars": "revenue_ttm", "value": 800.0, "financial_date": "2025-12-31", "fiscal_year": "82/83", "quarter": 2},
        # Different fiscal year
        {"particulars": "eps_ttm", "value": 10.0, "financial_date": "2025-09-30", "fiscal_year": "81/82", "quarter": 1},
    ]
    
    result = structure_quarterly_financials(growths)
    
    # Check that sorting is chronological:
    # 1st: 81/82 Q1
    # 2nd: 82/83 Q2
    # 3rd: 82/83 Q3
    assert len(result) == 3
    
    assert result[0]["fiscal_year"] == "81/82"
    assert result[0]["quarter"] == 1
    assert result[0]["eps_ttm"] == 10.0
    assert result[0]["revenue_ttm"] is None
    
    assert result[1]["fiscal_year"] == "82/83"
    assert result[1]["quarter"] == 2
    assert result[1]["revenue_ttm"] == 800.0
    
    assert result[2]["fiscal_year"] == "82/83"
    assert result[2]["quarter"] == 3
    assert result[2]["revenue_ttm"] == 1000.0
    assert result[2]["net_profit_ttm"] == 150.0

