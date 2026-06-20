import os
import pytest
from backend.db import init_db, get_cached_stock, save_cached_stock

def test_sqlite_db_cache(monkeypatch):
    # Use a separate test database file
    monkeypatch.setattr("backend.db.DB_FILE", "test_cache.db")
    if os.path.exists("test_cache.db"):
        try:
            os.remove("test_cache.db")
        except PermissionError:
            pass
            
    init_db()
    
    # Try fetching non-existent stock
    assert get_cached_stock("TEST") is None
    
    # Save dummy record
    dummy_details = {"name": "Test Company", "props": {}}
    dummy_history = {"s": "ok", "c": [100.0, 101.0]}
    save_cached_stock("TEST", dummy_details, dummy_history, False)
    
    # Fetch back and assert correct attributes
    cached = get_cached_stock("TEST")
    assert cached is not None
    assert cached["symbol"] == "TEST"
    assert cached["details"]["name"] == "Test Company"
    assert cached["history"]["c"] == [100.0, 101.0]
    assert cached["is_market_open"] is False
    assert isinstance(cached["last_updated"], int)
