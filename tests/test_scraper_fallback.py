import pytest
import time
from unittest.mock import patch
from backend.providers.chain import ProviderChain, get_provider_chain
from backend.db import init_db, save_cached_stock, get_cached_stock, get_conn

@pytest.fixture(autouse=True)
def clean_db():
    init_db()
    yield

def expire_cache(symbol: str):
    """Manually update the database cache record to be expired so live fetch is triggered."""
    with get_conn() as conn:
        conn.execute("UPDATE stock_cache SET last_updated = ? WHERE symbol = ?", (int(time.time()) - 100000, symbol))
        conn.commit()

def test_chain_success_saves_to_cache():
    mock_details = {"props": {"symbol": "TESTOK", "latestPrice": {"percent_change": 1.5}}}
    mock_history = {"s": "ok", "t": [1000], "c": [100.0]}
    
    chain = ProviderChain()
    
    with patch.object(chain.details_provider, "fetch_details", return_value=mock_details) as mock_d, \
         patch.object(chain.history_provider, "fetch_history", return_value=mock_history) as mock_h:
         
        details, history, meta = chain.fetch("TESTOK")
        
        # Verify providers were called
        mock_d.assert_called_once_with("TESTOK")
        mock_h.assert_called_once_with("TESTOK")
        
        # Verify return values and meta
        assert details == mock_details
        assert history == mock_history
        assert meta["source"] == "live"
        assert meta["confidence"] == 1.0
        
        # Verify saved to cache
        cached = get_cached_stock("TESTOK")
        assert cached is not None
        assert cached["details"] == mock_details
        assert cached["history"] == mock_history

def test_chain_partial_failure_with_cache_backup():
    # Seed cache
    cached_details = {"props": {"symbol": "TESTPARTIAL", "latestPrice": {"percent_change": 0.5}}}
    cached_history = {"s": "ok", "t": [1000], "c": [90.0]}
    save_cached_stock("TESTPARTIAL", cached_details, cached_history, False)
    expire_cache("TESTPARTIAL")
    
    chain = ProviderChain()
    
    # Details provider fails (raises Exception), history succeeds
    mock_history = {"s": "ok", "t": [2000], "c": [95.0]}
    with patch.object(chain.details_provider, "fetch_details", side_effect=Exception("API offline")) as mock_d, \
         patch.object(chain.history_provider, "fetch_history", return_value=mock_history) as mock_h:
         
        details, history, meta = chain.fetch("TESTPARTIAL")
        
        # Details should fall back to cached
        assert details == cached_details
        # History should be live
        assert history == mock_history
        # Meta shows source is stale
        assert meta["source"] == "stale"
        assert meta["confidence"] == 0.7

def test_chain_complete_failure_with_cache_backup():
    # Seed cache
    cached_details = {"props": {"symbol": "TESTFAIL", "latestPrice": {"percent_change": 0.2}}}
    cached_history = {"s": "ok", "t": [1000], "c": [80.0]}
    save_cached_stock("TESTFAIL", cached_details, cached_history, False)
    expire_cache("TESTFAIL")
    
    chain = ProviderChain()
    
    # Both providers fail
    with patch.object(chain.details_provider, "fetch_details", side_effect=Exception("Service Down")) as mock_d, \
         patch.object(chain.history_provider, "fetch_history", side_effect=RuntimeError("Timeout")) as mock_h:
         
        details, history, meta = chain.fetch("TESTFAIL")
        
        # Both fall back to cache
        assert details == cached_details
        assert history == cached_history
        assert meta["source"] == "stale"
        assert meta["confidence"] == 0.5

def test_chain_failure_no_cache_raises_error():
    chain = ProviderChain()
    
    # Both fail and no cached data exists
    with patch.object(chain.details_provider, "fetch_details", side_effect=Exception("API offline")), \
         patch.object(chain.history_provider, "fetch_history", side_effect=Exception("TV offline")):
         
        with pytest.raises(RuntimeError) as exc_info:
            chain.fetch("NOCACHE")
        
        assert "no cached backup exists" in str(exc_info.value)
