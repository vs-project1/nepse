# backend/cache.py
"""TTL‑based SQLite cache for market data.
Provides async get/set helpers that store JSON‑serializable values
with an expiry timestamp. Used by the scraper and strategy engine.
"""
import json
import datetime
import aiosqlite
from typing import Any, Optional

DB_PATH = "../backend/data/cache.db"

async def init_cache_db() -> None:
    """Create the cache table if it does not exist."""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """
            CREATE TABLE IF NOT EXISTS cache (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL,
                expires_at DATETIME NOT NULL
            );
            """
        )
        await db.commit()

async def set_data(key: str, value: Any, ttl_minutes: int = 60) -> None:
    """Store *value* under *key* for *ttl_minutes*.
    The value is JSON‑serialized.
    """
    expires = datetime.datetime.utcnow() + datetime.timedelta(minutes=ttl_minutes)
    value_json = json.dumps(value, default=str)
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT OR REPLACE INTO cache (key, value, expires_at) VALUES (?, ?, ?)",
            (key, value_json, expires.isoformat()),
        )
        await db.commit()

async def get_data(key: str) -> Optional[Any]:
    """Retrieve cached value for *key* if not expired, else ``None``.
    Returns the deserialized JSON object.
    """
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT value, expires_at FROM cache WHERE key = ?", (key,)
        ) as cursor:
            row = await cursor.fetchone()
            if not row:
                return None
            value_json, expires_at = row
            expires = datetime.datetime.fromisoformat(expires_at)
            if datetime.datetime.utcnow() > expires:
                # Expired – delete entry
                await db.execute("DELETE FROM cache WHERE key = ?", (key,))
                await db.commit()
                return None
            return json.loads(value_json)
