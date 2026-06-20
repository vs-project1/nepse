import sqlite3
import json
import time

DB_FILE = "cache.db"

def get_conn():
    conn = sqlite3.connect(DB_FILE)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    with get_conn() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS stock_cache (
                symbol TEXT PRIMARY KEY,
                details_json TEXT,
                history_json TEXT,
                is_market_open INTEGER,
                last_updated INTEGER
            )
        """)
        conn.commit()

def get_cached_stock(symbol: str) -> dict:
    symbol = symbol.upper().strip()
    with get_conn() as conn:
        row = conn.execute(
            "SELECT details_json, history_json, is_market_open, last_updated FROM stock_cache WHERE symbol = ?",
            (symbol,)
        ).fetchone()
        
        if not row:
            return None
            
        return {
            "symbol": symbol,
            "details": json.loads(row["details_json"]) if row["details_json"] else None,
            "history": json.loads(row["history_json"]) if row["history_json"] else None,
            "is_market_open": bool(row["is_market_open"]),
            "last_updated": row["last_updated"]
        }

def save_cached_stock(symbol: str, details: dict, history: dict, is_market_open: bool):
    symbol = symbol.upper().strip()
    details_str = json.dumps(details) if details else None
    history_str = json.dumps(history) if history else None
    now = int(time.time())
    
    with get_conn() as conn:
        conn.execute("""
            INSERT OR REPLACE INTO stock_cache (symbol, details_json, history_json, is_market_open, last_updated)
            VALUES (?, ?, ?, ?, ?)
        """, (symbol, details_str, history_str, 1 if is_market_open else 0, now))
        conn.commit()
