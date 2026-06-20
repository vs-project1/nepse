import time
import pytest
import threading
from unittest.mock import patch
import sqlite3
import backend.db
from backend.db import save_cached_stock, get_cached_stock, init_db, get_conn
from backend.providers.chain import get_provider_chain

# A helper to run functions in parallel
def run_in_parallel(target_fn, num_threads):
    threads = []
    errors = []
    
    def worker(*args):
        try:
            target_fn(*args)
        except Exception as e:
            errors.append(e)
            
    for i in range(num_threads):
        t = threading.Thread(target=worker, args=(f"SYM_{i}",))
        threads.append(t)
        t.start()
        
    for t in threads:
        t.join()
        
    return errors

def test_concurrent_writes_sqlite():
    """
    Stress tests SQLite lock safety and concurrency by running concurrent writes
    across multiple threads for different symbols.
    """
    init_db()
    print(f"\n[Writes Test] DB_FILE is: {backend.db.DB_FILE}")
    
    # 50 concurrent writes to different symbols
    errors = run_in_parallel(
        lambda sym: save_cached_stock(sym, {"name": f"Company {sym}", "props": {}}, {"s": "ok"}, False),
        50
    )
    
    print(f"[Writes Test] Total concurrent write errors: {len(errors)}")
    for err in errors:
        print(f"[Writes Test] Error encountered: {err}")
        
    assert len(errors) == 0, f"Encountered concurrency errors: {errors}"

def test_concurrent_reads_writes_sqlite():
    """
    Stress tests mixed concurrent reads and writes.
    """
    init_db()
    print(f"\n[Reads/Writes Test] DB_FILE is: {backend.db.DB_FILE}")
    
    # Pre-seed some symbols
    for i in range(50):
        save_cached_stock(f"SYM_{i}", {"name": f"Company {i}", "props": {}}, {"s": "ok"}, False)
        
    # Check if pre-seeded data exists in the database
    with get_conn() as conn:
        rows = conn.execute("SELECT symbol FROM stock_cache").fetchall()
        print(f"[Reads/Writes Test] Seeding count: {len(rows)}")
        for r in rows[:5]:
            print(f"[Reads/Writes Test] Pre-seeded symbol in DB: {r['symbol']}")
            
    errors = []
    threads = []
    
    # Define a reader worker
    def reader_worker(sym):
        try:
            db_name = backend.db.DB_FILE
            res = get_cached_stock(sym)
            if res is None:
                # Let's inspect what symbols are currently in the DB from this thread's perspective
                with get_conn() as conn:
                    rows = conn.execute("SELECT symbol FROM stock_cache").fetchall()
                    symbols_in_db = [r['symbol'] for r in rows]
                raise AssertionError(f"Symbol {sym} returned None in thread. DB_FILE={db_name}. Symbols in DB: {symbols_in_db}")
        except Exception as e:
            errors.append(e)
            
    # Define a writer worker
    def writer_worker(sym):
        try:
            save_cached_stock(sym, {"name": f"Updated {sym}", "props": {}}, {"s": "ok"}, True)
        except Exception as e:
            errors.append(e)

    # Spawn 25 readers and 25 writers
    for i in range(25):
        t_r = threading.Thread(target=reader_worker, args=(f"SYM_{i}",))
        t_w = threading.Thread(target=writer_worker, args=(f"SYM_{i+25}",))
        threads.extend([t_r, t_w])
        t_r.start()
        t_w.start()
        
    for t in threads:
        t.join()
        
    for err in errors:
        print(f"[Reads/Writes Test] Thread error: {err}")
        
    assert len(errors) == 0, f"Mixed concurrency errors: {errors}"

def test_provider_chain_concurrency_and_fallback():
    """
    Verify behavior under concurrent requests to ProviderChain.fetch.
    Also mocks API calls with delays to check per-symbol locks and verify if:
    1. Simultaneous fetches for the same symbol are serialized.
    2. Fallback logic functions correctly during network issues under load.
    """
    init_db()
    chain = get_provider_chain()
    
    # Mock data
    mock_details = {
        "props": {
            "symbol": "CONC_SYM",
            "isMarketOpen": True,
            "latestPrice": {"percent_change": 2.5}
        }
    }
    mock_history = {"s": "ok", "c": [100.0]}
    
    # We will track active calls to fetch_details to verify serialization
    active_fetches = 0
    max_active_fetches = 0
    fetch_lock = threading.Lock()
    
    def slow_fetch_details(symbol):
        nonlocal active_fetches, max_active_fetches
        with fetch_lock:
            active_fetches += 1
            if active_fetches > max_active_fetches:
                max_active_fetches = active_fetches
        # Simulate network latency
        time.sleep(0.05)
        with fetch_lock:
            active_fetches -= 1
        return mock_details

    # Mock the providers
    with patch("backend.providers.nepsealpha.NepseAlphaProvider.fetch_details", side_effect=slow_fetch_details) as mock_details_fetch, \
         patch("backend.providers.tradingview.TradingViewProvider.fetch_history", return_value=mock_history) as mock_history_fetch:
         
        threads = []
        results = []
        errors = []
        
        # Fire 10 concurrent requests for the SAME symbol "CONC_SYM"
        def worker():
            try:
                res = chain.fetch("CONC_SYM")
                results.append(res)
            except Exception as e:
                errors.append(e)

        for _ in range(10):
            t = threading.Thread(target=worker)
            threads.append(t)
            t.start()
            
        for t in threads:
            t.join()
            
        # Verify no errors occurred
        assert len(errors) == 0, f"Fetch errors occurred: {errors}"
        print(f"Max active fetches observed (same symbol): {max_active_fetches}")
        assert max_active_fetches == 1, f"Expected 1 active fetch due to locking, but got {max_active_fetches}"
        
        # Also details should only be fetched from network once if cache is hit.
        assert mock_details_fetch.call_count == 1
        assert mock_history_fetch.call_count == 1

def test_concurrent_fallback_under_failure():
    """
    Test fallback logic correctness under concurrent load when live fetches fail.
    We seed the cache, mock live failures, and make concurrent requests.
    """
    init_db()
    symbol = "FAIL_SYM"
    
    # Pre-seed cache with old data
    old_details = {
        "props": {
            "symbol": symbol,
            "isMarketOpen": False,
            "latestPrice": {"percent_change": 0.1}
        }
    }
    old_history = {"s": "ok", "c": [50.0]}
    # Seed as stale (last updated 1 hour ago)
    save_cached_stock(symbol, old_details, old_history, False)
    
    # Force last_updated to be extremely old (more than 12 hours, e.g. 24 hours ago) so it exceeds the 12-hour TTL
    with get_conn() as conn:
        conn.execute("UPDATE stock_cache SET last_updated = ? WHERE symbol = ?", (int(time.time()) - 90000, symbol))
        conn.commit()
        
    chain = get_provider_chain()
    
    errors = []
    results = []
    
    def worker():
        try:
            res = chain.fetch(symbol)
            results.append(res)
        except Exception as e:
            errors.append(e)

    # Mock both providers to fail
    with patch("backend.providers.nepsealpha.NepseAlphaProvider.fetch_details", side_effect=Exception("API details offline")), \
         patch("backend.providers.tradingview.TradingViewProvider.fetch_history", side_effect=Exception("API history offline")):
         
        threads = []
        for _ in range(10):
            t = threading.Thread(target=worker)
            threads.append(t)
            t.start()
            
        for t in threads:
            t.join()
            
    assert len(errors) == 0, f"Errors occurred during fallback: {errors}"
    assert len(results) == 10
    
    for details, history, meta in results:
        assert details == old_details
        assert history == old_history
        assert meta["source"] == "stale"
        assert meta["confidence"] == 0.5
