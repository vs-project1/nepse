import time
from contextlib import contextmanager
from typing import Generator, Optional
import redis
from src.config.settings import settings
import structlog

logger = structlog.get_logger()

# Global Redis client
_redis_client: Optional[redis.Redis] = None

def get_redis_client() -> redis.Redis:
    global _redis_client
    if _redis_client is None:
        _redis_client = redis.Redis.from_url(settings.REDIS_URL, decode_responses=True)
    return _redis_client

@contextmanager
def redis_lock(lock_name: str, expire_seconds: int = 300) -> Generator[bool, None, None]:
    """Acquires a distributed lock using Redis. Yields True if acquired, False otherwise."""
    r = get_redis_client()
    lock_key = f"lock:{lock_name}"
    identifier = str(time.time())
    
    # Try to set key only if it does not exist (NX) with an expiration (EX)
    acquired = r.set(lock_key, identifier, ex=expire_seconds, nx=True)
    
    try:
        if acquired:
            logger.debug("Acquired Redis lock", lock_name=lock_name)
            yield True
        else:
            logger.warn("Failed to acquire Redis lock, resource is busy", lock_name=lock_name)
            yield False
    finally:
        if acquired:
            # Release lock only if we own it
            current_val = r.get(lock_key)
            if current_val == identifier:
                r.delete(lock_key)
                logger.debug("Released Redis lock", lock_name=lock_name)
