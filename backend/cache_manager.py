"""
Advanced Cache System with LRU + TTL + SQLite Persistence

Storage Options:
- In-memory LRU cache (default, fast)
- Optional SQLite persistence layer (durable)

Cache Keys:
- stock:{symbol}:quote
- stock:{symbol}:history
- strategy:{symbol}:{strategy}

TTL Policy:
- Live price: 30-60 sec
- OHLC history: 6-12 hours
- Strategy signals: 5-15 min
- Backtest results: persistent
"""

import sqlite3
import json
import time
from datetime import datetime, timedelta
from typing import Dict, Optional, Any
from collections import OrderedDict


class CacheEntry:
    """Represents a cache entry with TTL."""
    
    def __init__(self, key: str, value: Any, ttl_seconds: int):
        self.key = key
        self.value = value
        self.ttl_seconds = ttl_seconds
        self.created_at = time.time()
    
    def is_expired(self) -> bool:
        """Check if entry has exceeded TTL."""
        return (time.time() - self.created_at) > self.ttl_seconds
    
    def time_to_live(self) -> float:
        """Get remaining TTL in seconds."""
        elapsed = time.time() - self.created_at
        remaining = max(0, self.ttl_seconds - elapsed)
        return remaining
    
    def is_stale(self, freshness_threshold: float = 0.5) -> bool:
        """Check if entry is approaching expiry (default: >50% TTL used)."""
        return self.time_to_live() / self.ttl_seconds < freshness_threshold


class InMemoryLRUCache:
    """LRU cache with TTL support (max 100 items by default)."""
    
    def __init__(self, max_size: int = 100):
        self.max_size = max_size
        self.cache = OrderedDict()
    
    def get(self, key: str) -> Optional[Any]:
        """Get value from cache if exists and not expired."""
        if key not in self.cache:
            return None
        
        entry = self.cache[key]
        if entry.is_expired():
            del self.cache[key]
            return None
        
        # Move to MRU (most recently used)
        self.cache.move_to_end(key)
        return entry.value
    
    def get_with_freshness(self, key: str) -> Optional[tuple]:
        """Get value and freshness status. Returns (value, is_fresh) or None."""
        if key not in self.cache:
            return None
        
        entry = self.cache[key]
        if entry.is_expired():
            del self.cache[key]
            return None
        
        self.cache.move_to_end(key)
        is_fresh = not entry.is_stale()
        return (entry.value, is_fresh)
    
    def set(self, key: str, value: Any, ttl_seconds: int = 60):
        """Set key-value with TTL. Evicts LRU item if at capacity."""
        if key in self.cache:
            del self.cache[key]
        
        entry = CacheEntry(key, value, ttl_seconds)
        self.cache[key] = entry
        
        # Evict LRU if over capacity
        if len(self.cache) > self.max_size:
            lru_key = next(iter(self.cache))
            del self.cache[lru_key]
    
    def delete(self, key: str):
        """Remove key from cache."""
        if key in self.cache:
            del self.cache[key]
    
    def clear(self):
        """Clear entire cache."""
        self.cache.clear()
    
    def cleanup_expired(self):
        """Remove all expired entries."""
        expired_keys = [k for k, v in self.cache.items() if v.is_expired()]
        for k in expired_keys:
            del self.cache[k]
    
    def stats(self) -> Dict:
        """Get cache statistics."""
        self.cleanup_expired()
        return {
            "size": len(self.cache),
            "max_size": self.max_size,
            "keys": list(self.cache.keys()),
        }


class PersistentSQLiteCache:
    """Optional SQLite persistence layer for long-term cache."""
    
    def __init__(self, db_file: str = "cache.db"):
        self.db_file = db_file
        self._init_db()
    
    def _init_db(self):
        """Initialize SQLite tables."""
        with sqlite3.connect(self.db_file) as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS cache_entries (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL,
                    ttl_seconds INTEGER,
                    created_at REAL,
                    data_type TEXT
                )
            """)
            conn.commit()
    
    def get(self, key: str) -> Optional[Any]:
        """Get value from persistent cache if exists and not expired."""
        with sqlite3.connect(self.db_file) as conn:
            row = conn.execute(
                "SELECT value, ttl_seconds, created_at, data_type FROM cache_entries WHERE key = ?",
                (key,)
            ).fetchone()
        
        if not row:
            return None
        
        value_str, ttl_seconds, created_at, data_type = row
        
        # Check expiry
        if ttl_seconds and (time.time() - created_at) > ttl_seconds:
            self.delete(key)
            return None
        
        # Deserialize
        try:
            return json.loads(value_str)
        except json.JSONDecodeError:
            return value_str
    
    def set(self, key: str, value: Any, ttl_seconds: Optional[int] = None):
        """Set key-value with optional TTL in persistent cache."""
        value_str = json.dumps(value) if not isinstance(value, str) else value
        data_type = type(value).__name__
        created_at = time.time()
        
        with sqlite3.connect(self.db_file) as conn:
            conn.execute("""
                INSERT OR REPLACE INTO cache_entries (key, value, ttl_seconds, created_at, data_type)
                VALUES (?, ?, ?, ?, ?)
            """, (key, value_str, ttl_seconds, created_at, data_type))
            conn.commit()
    
    def delete(self, key: str):
        """Remove key from persistent cache."""
        with sqlite3.connect(self.db_file) as conn:
            conn.execute("DELETE FROM cache_entries WHERE key = ?", (key,))
            conn.commit()
    
    def cleanup_expired(self):
        """Remove all expired entries."""
        with sqlite3.connect(self.db_file) as conn:
            conn.execute("""
                DELETE FROM cache_entries 
                WHERE ttl_seconds IS NOT NULL 
                AND (? - created_at) > ttl_seconds
            """, (time.time(),))
            conn.commit()


# TTL Configuration
TTL_CONFIG = {
    "stock:quote": 45,           # 45 seconds
    "stock:history": 6 * 3600,   # 6 hours
    "strategy:signal": 10 * 60,  # 10 minutes
    "backtest:result": None,     # No expiry (persistent)
}


class CacheManager:
    """Unified cache manager combining in-memory + persistent layers."""
    
    def __init__(self, use_persistence: bool = True, max_memory_size: int = 100):
        self.memory_cache = InMemoryLRUCache(max_size=max_memory_size)
        self.persistent_cache = PersistentSQLiteCache() if use_persistence else None
    
    def get(self, key: str) -> Optional[Any]:
        """Get from memory first, then persistent."""
        # Try memory
        value = self.memory_cache.get(key)
        if value is not None:
            return value
        
        # Try persistent
        if self.persistent_cache:
            value = self.persistent_cache.get(key)
            if value is not None:
                # Restore to memory
                ttl = TTL_CONFIG.get(self._get_prefix(key), 60)
                self.memory_cache.set(key, value, ttl)
                return value
        
        return None
    
    def get_with_freshness(self, key: str) -> Optional[tuple]:
        """Get value with freshness indicator. Returns (value, is_fresh) or None."""
        result = self.memory_cache.get_with_freshness(key)
        if result:
            return result
        
        # Try persistent
        if self.persistent_cache:
            value = self.persistent_cache.get(key)
            if value is not None:
                ttl = TTL_CONFIG.get(self._get_prefix(key), 60)
                self.memory_cache.set(key, value, ttl)
                # Consider persistent data as stale
                return (value, False)
        
        return None
    
    def set(self, key: str, value: Any, ttl_seconds: Optional[int] = None):
        """Set in both memory and persistent cache."""
        # Use config TTL if not specified
        if ttl_seconds is None:
            prefix = self._get_prefix(key)
            ttl_seconds = TTL_CONFIG.get(prefix, 60)
        
        # Set in memory
        self.memory_cache.set(key, value, ttl_seconds)
        
        # Set in persistent (if enabled and has TTL)
        if self.persistent_cache and ttl_seconds:
            self.persistent_cache.set(key, value, ttl_seconds)
    
    def delete(self, key: str):
        """Remove from both layers."""
        self.memory_cache.delete(key)
        if self.persistent_cache:
            self.persistent_cache.delete(key)
    
    def clear_all(self):
        """Clear all caches."""
        self.memory_cache.clear()
        if self.persistent_cache:
            with sqlite3.connect(self.persistent_cache.db_file) as conn:
                conn.execute("DELETE FROM cache_entries")
                conn.commit()
    
    def cleanup(self):
        """Clean expired entries from both layers."""
        self.memory_cache.cleanup_expired()
        if self.persistent_cache:
            self.persistent_cache.cleanup_expired()
    
    def stats(self) -> Dict:
        """Get comprehensive cache stats."""
        return {
            "memory": self.memory_cache.stats(),
            "persistent_enabled": self.persistent_cache is not None,
        }
    
    @staticmethod
    def _get_prefix(key: str) -> str:
        """Extract cache prefix from key (e.g., 'stock:quote' from 'stock:NABIL:quote')."""
        parts = key.split(":")
        if len(parts) >= 2:
            return f"{parts[0]}:{parts[-1]}"
        return key


# Global cache instance
_cache_manager: Optional[CacheManager] = None


def get_cache_manager() -> CacheManager:
    """Get or initialize global cache manager."""
    global _cache_manager
    if _cache_manager is None:
        _cache_manager = CacheManager(use_persistence=True, max_memory_size=100)
    return _cache_manager


def init_cache(use_persistence: bool = True, max_memory_size: int = 100):
    """Initialize cache manager."""
    global _cache_manager
    _cache_manager = CacheManager(use_persistence=use_persistence, max_memory_size=max_memory_size)
