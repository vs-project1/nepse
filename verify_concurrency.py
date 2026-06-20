import os
import time
import threading
import sqlite3
import json
from backend.db import get_conn, init_db, save_cached_stock, get_cached_stock
import backend.db

def cleanup_db(db_file):
    if os.path.exists(db_file):
        try:
            os.remove(db_file)
        except PermissionError:
            import gc
            gc.collect()
            try:
                os.remove(db_file)
            except Exception as e:
                # Silent discard
                pass

def test_sqlite_concurrency_failures():
    db_file = "verify_concurrency_fail.db"
    cleanup_db(db_file)
    backend.db.DB_FILE = db_file
    init_db()
    
    errors = []
    threads = []
    
    def worker(i):
        try:
            symbol = f"STOCK_{i}"
            get_cached_stock(symbol)
            # Simulate a small write delay inside SQLite by sleeping slightly between operations if we could,
            # or just write 5 times in a loop per thread to increase write contention.
            for _ in range(5):
                save_cached_stock(symbol, {"price": 100 + i}, {"history": []}, False)
        except Exception as e:
            errors.append(e)
            
    # Spawn 300 concurrent threads, each doing 5 writes (total 1500 writes)
    start_time = time.time()
    for i in range(300):
        t = threading.Thread(target=worker, args=(i,))
        threads.append(t)
        t.start()
        
    for t in threads:
        t.join()
        
    duration = time.time() - start_time
    print(f"\n--- SQLite Concurrency Test (300 Threads x 5 Writes) ---")
    print(f"Duration: {duration:.4f} seconds")
    print(f"Total Errors: {len(errors)}")
    
    locked_errors = [e for e in errors if "locked" in str(e).lower()]
    print(f"Database Locked Errors: {len(locked_errors)}")
    for e in errors[:5]:
        print(f"Sample error: {type(e).__name__}: {e}")
        
    cleanup_db(db_file)
    return len(errors)

def test_sqlite_concurrency_with_wal():
    db_file = "verify_concurrency_wal_fail.db"
    cleanup_db(db_file)
    backend.db.DB_FILE = db_file
    init_db()
    
    # Enable WAL mode
    with get_conn() as conn:
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.commit()
        
    errors = []
    threads = []
    
    def worker(i):
        try:
            symbol = f"STOCK_{i}"
            get_cached_stock(symbol)
            for _ in range(5):
                save_cached_stock(symbol, {"price": 100 + i}, {"history": []}, False)
        except Exception as e:
            errors.append(e)
            
    start_time = time.time()
    for i in range(300):
        t = threading.Thread(target=worker, args=(i,))
        threads.append(t)
        t.start()
        
    for t in threads:
        t.join()
        
    duration = time.time() - start_time
    print(f"\n--- SQLite WAL Mode Concurrency Test (300 Threads x 5 Writes) ---")
    print(f"Duration: {duration:.4f} seconds")
    print(f"Total Errors: {len(errors)}")
    
    locked_errors = [e for e in errors if "locked" in str(e).lower()]
    print(f"Database Locked Errors: {len(locked_errors)}")
    for e in errors[:5]:
        print(f"Sample error: {type(e).__name__}: {e}")
        
    cleanup_db(db_file)
    cleanup_db(db_file + "-wal")
    cleanup_db(db_file + "-shm")
    return len(errors)

if __name__ == "__main__":
    print("Starting empirical high-load concurrency tests...")
    test_sqlite_concurrency_failures()
    test_sqlite_concurrency_with_wal()
