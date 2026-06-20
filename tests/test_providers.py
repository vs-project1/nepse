import time
import pytest
from unittest.mock import patch
from backend.providers.chain import get_provider_chain
from backend.db import init_db, save_cached_stock, get_cached_stock, get_conn
import json

MOCK_DETAILS = {
    "props": {
        "symbol": "NIFRA",
        "isMarketOpen": False,
        "latestPrice": {
            "percent_change": 0.5
        },
        "stock_info": {
            "full_name": "Nepal Infrastructure Bank Limited",
            "sector": "Investment"
        },
        "masterData": {
            "eps": 12.0,
            "book_value": 140.0
        },
        "all_stock_name": [
            {"symbol": "NIFRA", "full_name": "Nepal Infrastructure Bank Limited", "sector": "Investment"}
        ]
    }
}

MOCK_HISTORY = {
    "s": "ok",
    "t": [1700000000],
    "o": [100.0],
    "h": [101.0],
    "l": [99.0],
    "c": [100.0],
    "v": [10000.0]
}

def seed_mock_nifra():
    save_cached_stock("NIFRA", MOCK_DETAILS, MOCK_HISTORY, False)

def seed_custom_cache(symbol: str, details: dict, history: dict, last_updated: int):
    symbol = symbol.upper().strip()
    details_str = json.dumps(details) if details else None
    history_str = json.dumps(history) if history else None
    
    with get_conn() as conn:
        conn.execute("""
            INSERT OR REPLACE INTO stock_cache (symbol, details_json, history_json, is_market_open, last_updated)
            VALUES (?, ?, ?, ?, ?)
        """, (symbol, details_str, history_str, 0, last_updated))
        conn.commit()

def test_provider_chain():
    init_db()
    # Seed NIFRA so it fetches from cache immediately
    seed_mock_nifra()
    
    details, history, meta = get_provider_chain().fetch("NIFRA")
    assert details is not None
    assert history is not None
    assert details.get("props", {}).get("symbol") == "NIFRA"
    assert "c" in history
    assert "source" in meta
    assert meta["source"] == "cache"
    assert meta["confidence"] == 0.9

def test_fresh_cache_hit():
    symbol = "NIFRA"
    now = int(time.time())
    # Seed cache as fresh (last_updated = now)
    seed_custom_cache(symbol, MOCK_DETAILS, MOCK_HISTORY, now)
    
    # Mock providers to raise error if called to guarantee no network call
    with patch("backend.providers.nepsealpha.NepseAlphaProvider.fetch_details", side_effect=Exception("Should not be called")), \
         patch("backend.providers.tradingview.TradingViewProvider.fetch_history", side_effect=Exception("Should not be called")):
         
         details, history, meta = get_provider_chain().fetch(symbol)
         
         assert details == MOCK_DETAILS
         assert history == MOCK_HISTORY
         assert meta["source"] == "cache"
         assert meta["confidence"] == 0.9
         assert meta["timestamp"] == now

def test_live_success():
    symbol = "NIFRA"
    now = int(time.time())
    
    # No cache exists initially
    assert get_cached_stock(symbol) is None
    
    with patch("backend.providers.nepsealpha.NepseAlphaProvider.fetch_details", return_value=MOCK_DETAILS) as mock_details_fetch, \
         patch("backend.providers.tradingview.TradingViewProvider.fetch_history", return_value=MOCK_HISTORY) as mock_history_fetch:
         
         details, history, meta = get_provider_chain().fetch(symbol)
         
         assert details == MOCK_DETAILS
         assert history == MOCK_HISTORY
         assert meta["source"] == "live"
         assert meta["confidence"] == 1.0
         assert meta["timestamp"] >= now
         
         # Check SQLite cache
         cached = get_cached_stock(symbol)
         assert cached is not None
         assert cached["details"] == MOCK_DETAILS
         assert cached["history"] == MOCK_HISTORY
         assert cached["last_updated"] >= now

    # Expired cache exists, and live fetch returns data
    old_time = now - 100000
    seed_custom_cache(symbol, MOCK_DETAILS, MOCK_HISTORY, old_time)
    assert get_cached_stock(symbol)["last_updated"] == old_time
    
    with patch("backend.providers.nepsealpha.NepseAlphaProvider.fetch_details", return_value=MOCK_DETAILS) as mock_details_fetch, \
         patch("backend.providers.tradingview.TradingViewProvider.fetch_history", return_value=MOCK_HISTORY) as mock_history_fetch:
         
         new_now = int(time.time())
         details, history, meta = get_provider_chain().fetch(symbol)
         
         assert details == MOCK_DETAILS
         assert history == MOCK_HISTORY
         assert meta["source"] == "live"
         assert meta["confidence"] == 1.0
         assert meta["timestamp"] >= new_now
         
         # Check SQLite cache was updated with new timestamp
         cached = get_cached_stock(symbol)
         assert cached["last_updated"] >= new_now

def test_complete_failure_with_fallback():
    symbol = "NIFRA"
    old_time = int(time.time()) - 100000
    seed_custom_cache(symbol, MOCK_DETAILS, MOCK_HISTORY, old_time)
    
    with patch("backend.providers.nepsealpha.NepseAlphaProvider.fetch_details", side_effect=Exception("Live Details Error")), \
         patch("backend.providers.tradingview.TradingViewProvider.fetch_history", side_effect=Exception("Live History Error")):
         
         details, history, meta = get_provider_chain().fetch(symbol)
         
         assert details == MOCK_DETAILS
         assert history == MOCK_HISTORY
         assert meta["source"] == "stale"
         assert meta["confidence"] == 0.5
         assert meta["timestamp"] == old_time
         
         # Verify cache was NOT updated in SQLite
         cached = get_cached_stock(symbol)
         assert cached["last_updated"] == old_time

def test_partial_failure_with_fallback():
    symbol = "NIFRA"
    old_time = int(time.time()) - 100000
    seed_custom_cache(symbol, MOCK_DETAILS, MOCK_HISTORY, old_time)
    
    # Scenario A: NepseAlpha (details) fails, TradingView (history) succeeds
    updated_history = dict(MOCK_HISTORY)
    updated_history["v"] = [20000.0]
    
    with patch("backend.providers.nepsealpha.NepseAlphaProvider.fetch_details", side_effect=Exception("Live Details Error")), \
         patch("backend.providers.tradingview.TradingViewProvider.fetch_history", return_value=updated_history):
         
         details, history, meta = get_provider_chain().fetch(symbol)
         
         assert details == MOCK_DETAILS # falls back to cache
         assert history == updated_history # uses live history
         assert meta["source"] == "stale"
         assert meta["confidence"] == 0.7
         assert meta["timestamp"] == old_time
         
         # Verify cache was NOT updated in SQLite
         cached = get_cached_stock(symbol)
         assert cached["last_updated"] == old_time
         
    # Scenario B: NepseAlpha (details) succeeds, TradingView (history) fails
    updated_details = dict(MOCK_DETAILS)
    updated_details["props"] = dict(MOCK_DETAILS["props"])
    updated_details["props"]["latestPrice"] = {"percent_change": 1.2}
    
    with patch("backend.providers.nepsealpha.NepseAlphaProvider.fetch_details", return_value=updated_details), \
         patch("backend.providers.tradingview.TradingViewProvider.fetch_history", side_effect=Exception("Live History Error")):
         
         details, history, meta = get_provider_chain().fetch(symbol)
         
         assert details == updated_details # uses live details
         assert history == MOCK_HISTORY # falls back to cache
         assert meta["source"] == "stale"
         assert meta["confidence"] == 0.7
         assert meta["timestamp"] == old_time
         
         # Verify cache was NOT updated in SQLite
         cached = get_cached_stock(symbol)
         assert cached["last_updated"] == old_time

def test_complete_failure_without_cache():
    symbol = "NIFRA"
    
    # Verify no cache exists
    assert get_cached_stock(symbol) is None
    
    with patch("backend.providers.nepsealpha.NepseAlphaProvider.fetch_details", side_effect=Exception("Live Details Error")), \
         patch("backend.providers.tradingview.TradingViewProvider.fetch_history", side_effect=Exception("Live History Error")):
         
         with pytest.raises(RuntimeError) as exc_info:
             get_provider_chain().fetch(symbol)
         assert "Failed to fetch data" in str(exc_info.value)

def test_partial_failure_without_cache():
    symbol = "NIFRA"
    
    # Verify no cache exists
    assert get_cached_stock(symbol) is None
    
    # Scenario A: NepseAlpha succeeds, TradingView fails
    with patch("backend.providers.nepsealpha.NepseAlphaProvider.fetch_details", return_value=MOCK_DETAILS), \
         patch("backend.providers.tradingview.TradingViewProvider.fetch_history", side_effect=Exception("Live History Error")):
         
         with pytest.raises(RuntimeError) as exc_info:
             get_provider_chain().fetch(symbol)
         assert "Failed to fetch data" in str(exc_info.value)

    # Scenario B: NepseAlpha fails, TradingView succeeds
    with patch("backend.providers.nepsealpha.NepseAlphaProvider.fetch_details", side_effect=Exception("Live Details Error")), \
         patch("backend.providers.tradingview.TradingViewProvider.fetch_history", return_value=MOCK_HISTORY):
         
         with pytest.raises(RuntimeError) as exc_info:
             get_provider_chain().fetch(symbol)
         assert "Failed to fetch data" in str(exc_info.value)
