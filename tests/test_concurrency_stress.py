import os
import time
import pytest
import threading
import sqlite3
import json
from unittest.mock import patch
from backend.providers.chain import get_provider_chain, ProviderChain
from backend.db import init_db, save_cached_stock, get_cached_stock, get_conn, DB_FILE

MOCK_DETAILS = {
    "props": {
        "symbol": "NIFRA",
        "isMarketOpen": False,
        "latestPrice": {"percent_change": 0.5}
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

def test_stampede_protection():
    """
    Test that when multiple threads request the same symbol concurrently,
    only 1 thread performs the live fetch (stampede protection) and the
    others get the cached results.
    """
    chain = ProviderChain() # fresh instance to avoid shared lock states
    symbol = "STAMPEDE"
    
    # Ensure cache is clean for this symbol
    with get_conn() as conn:
        conn.execute("DELETE FROM stock_cache WHERE symbol = ?", (symbol,))
        conn.commit()

    live_call_count = 0
    call_lock = threading.Lock()

    def mock_fetch_details(sym):
        nonlocal live_call_count
        with call_lock:
            live_call_count += 1
        time.sleep(0.1)  # Simulate some network latency
        return MOCK_DETAILS

    def mock_fetch_history(sym):
        return MOCK_HISTORY

    # Spawn 10 threads to fetch the same symbol
    threads = []
    results = []

    def worker():
        try:
            details, history, meta = chain.fetch(symbol)
            results.append((details, history, meta))
        except Exception as e:
            results.append(e)

    with patch.object(chain.details_provider, "fetch_details", side_effect=mock_fetch_details), \
         patch.object(chain.history_provider, "fetch_history", side_effect=mock_fetch_history):
        
        for _ in range(10):
            t = threading.Thread(target=worker)
            threads.append(t)
            t.start()

        for t in threads:
            t.join()

    # Check results
    assert len(results) == 10
    for r in results:
        assert not isinstance(r, Exception), f"Thread failed with: {r}"
        details, history, meta = r
        assert details == MOCK_DETAILS
        assert history == MOCK_HISTORY
        # The first might be 'live', subsequent ones might be 'cache'
        assert meta["source"] in ["live", "cache"]

    # Since the first thread holds the lock and does the fetch + save,
    # the subsequent threads should wait and hit the cache.
    # Therefore, live_call_count should be exactly 1.
    assert live_call_count == 1, f"Expected 1 live fetch, got {live_call_count}"


def test_concurrent_different_symbols_write():
    """
    Test that multiple threads fetching different symbols concurrently do not crash
    with sqlite3.OperationalError (database is locked), and measure throughput.
    """
    chain = ProviderChain()
    num_threads = 30
    symbols = [f"SYM_{i}" for i in range(num_threads)]
    
    # Ensure cache is clean
    with get_conn() as conn:
        conn.execute("DELETE FROM stock_cache WHERE symbol LIKE 'SYM_%'")
        conn.commit()

    errors = []
    latencies = []

    def mock_fetch_details(sym):
        return {
            "props": {
                "symbol": sym,
                "isMarketOpen": False,
                "latestPrice": {"percent_change": 1.0}
            }
        }

    def mock_fetch_history(sym):
        return MOCK_HISTORY

    def worker(sym):
        start_time = time.time()
        try:
            # Fetch will perform live fetch and save to cache because the cache is empty
            details, history, meta = chain.fetch(sym)
            assert meta["source"] == "live"
            latencies.append(time.time() - start_time)
        except Exception as e:
            errors.append((sym, e))

    with patch.object(chain.details_provider, "fetch_details", side_effect=mock_fetch_details), \
         patch.object(chain.history_provider, "fetch_history", side_effect=mock_fetch_history):
         
        threads = [threading.Thread(target=worker, args=(sym,)) for sym in symbols]
        
        start_test = time.time()
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        duration = time.time() - start_test

    print(f"\nConcurrency load test duration for {num_threads} symbols: {duration:.4f}s")
    print(f"Average latency per request: {sum(latencies)/len(latencies):.4f}s" if latencies else "N/A")
    print(f"Errors encountered: {len(errors)}")
    for sym, err in errors:
        print(f"Error for {sym}: {err}")

    assert len(errors) == 0, f"Encountered {len(errors)} SQLite lock or fetch errors: {errors}"


def test_database_connection_management():
    """
    Verify if using SQLite with context manager leaks open connections.
    """
    conn = get_conn()
    with conn:
        row = conn.execute("SELECT 1").fetchone()
        assert row[0] == 1
    
    # After exiting block, connection is NOT closed.
    try:
        conn.execute("SELECT 2")
        closed = False
    except sqlite3.ProgrammingError:
        closed = True
        
    assert not closed, "sqlite3 connection was automatically closed by context manager."
    conn.close()


def test_throttling_overhead():
    """
    Verify that because of the soft rate limiter (MIN_REQUEST_INTERVAL = 1.0s),
    a single cache-miss fetch (which triggers 3 HTTP requests: version hash, details, and history)
    takes at least 2.0 seconds (since throttle spaces them out by 1.0s each).
    """
    chain = ProviderChain()
    symbol = "THROTTLE_TEST"

    # Clean cache
    with get_conn() as conn:
        conn.execute("DELETE FROM stock_cache WHERE symbol = ?", (symbol,))
        conn.commit()

    # Mock urllib.request.urlopen to return dummy response immediately
    class DummyResponse:
        def __init__(self, data):
            self.data = data
        def read(self):
            return self.data
        def __enter__(self):
            return self
        def __exit__(self, exc_type, exc_val, exc_tb):
            pass

    def mock_urlopen(req, timeout=None):
        url = req.full_url if hasattr(req, 'full_url') else str(req)
        if "info" in url:
            # check headers case-insensitively
            is_inertia = False
            if hasattr(req, 'get_header'):
                is_inertia = req.get_header("X-inertia") == "true" or req.get_header("X-Inertia") == "true"
            
            if is_inertia:
                return DummyResponse(json.dumps(MOCK_DETAILS).encode('utf-8'))
            else:
                html = 'data-page="{&quot;version&quot;:&quot;12345&quot;}"'
                return DummyResponse(html.encode('utf-8'))
        elif "history" in url:
            return DummyResponse(json.dumps(MOCK_HISTORY).encode('utf-8'))
        raise ValueError(f"Unexpected URL: {url}")

    # Reset last request timestamp to avoid inheriting delay from other tests
    import backend.providers.http_util
    backend.providers.http_util._last_request_ts = 0.0

    start_time = time.time()
    with patch("urllib.request.urlopen", side_effect=mock_urlopen):
        details, history, meta = chain.fetch(symbol)
    elapsed = time.time() - start_time

    print(f"\nSingle cache miss fetch elapsed time with urlopen mock: {elapsed:.4f}s")
    # There are 3 requests:
    # 1. get_version_hash: spaces from _last_request_ts=0 -> no sleep, sets _last_request_ts=now_1
    # 2. fetch_details: spaces from now_1 -> sleeps 1.0s, sets _last_request_ts=now_2
    # 3. fetch_history: spaces from now_2 -> sleeps 1.0s, sets _last_request_ts=now_3
    # Total sleeps = 2.0s
    assert elapsed >= 2.0, f"Expected elapsed time to be >= 2.0s due to rate limiting, got {elapsed:.4f}s"


def test_sqlite_write_lock_contention():
    """
    Stress test SQLite write lock contention by performing concurrent updates
    directly and forcing transaction delay to test if SQLite's default busy timeout
    handles it.
    """
    errors = []
    
    def slow_writer(worker_id):
        try:
            conn = get_conn()
            with conn:
                conn.execute("BEGIN IMMEDIATE TRANSACTION")
                conn.execute(
                    "INSERT OR REPLACE INTO stock_cache (symbol, details_json, last_updated) VALUES (?, ?, ?)",
                    (f"CONTEND_{worker_id}", "{}", int(time.time()))
                )
                time.sleep(0.05)  # hold the lock briefly
            conn.close()
        except Exception as e:
            errors.append(e)

    # Spawn 15 threads to write concurrently
    threads = [threading.Thread(target=slow_writer, args=(i,)) for i in range(15)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    print(f"\nSQLite write contention errors: {len(errors)}")
    for err in errors:
        print(f"Contention error: {err}")
        
    assert len(errors) == 0, f"SQLite contention failed with errors: {errors}"


def test_dynamic_ttl_handles_none_latest_price():
    """
    Test that get_dynamic_ttl handles latestPrice being None or missing props safely
    without raising AttributeError.
    """
    from backend.providers.chain import get_dynamic_ttl
    
    # 1. latestPrice is None
    details_none_price = {
        "props": {
            "isMarketOpen": True,
            "latestPrice": None
        }
    }
    # If this raises AttributeError, the test will fail.
    try:
        ttl = get_dynamic_ttl(details_none_price)
        assert ttl == 180  # should fall back to normal volatility
    except AttributeError as e:
        pytest.fail(f"get_dynamic_ttl crashed with AttributeError when latestPrice is None: {e}")

    # 2. props is None
    details_none_props = {
        "props": None
    }
    try:
        ttl = get_dynamic_ttl(details_none_props)
        assert ttl == 43200  # should fall back to closed market/default
    except AttributeError as e:
        pytest.fail(f"get_dynamic_ttl crashed with AttributeError when props is None: {e}")
