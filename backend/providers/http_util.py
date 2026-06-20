"""
Shared HTTP helper for scraping providers.

Implements the scraping-engine behaviour rules from the system spec (§4):
- Max retries: 2-3 (default 3 attempts)
- Sequential scraping (no aggressive concurrency)
- Soft rate limiting (~1 request/sec across all providers)
- Exponential-ish backoff between retries

Callers use it exactly like urllib.request.urlopen:

    with throttled_urlopen(req, timeout=8) as resp:
        body = resp.read()
"""

import time
import urllib.request
import threading

# Minimum spacing between outbound requests (~1 req/sec soft limit).
MIN_REQUEST_INTERVAL = 1.0

# Module-level timestamp of the last request (single-process soft throttle).
_last_request_ts = 0.0

# Thread lock to protect _throttle and ensure sequential request spacing.
_throttle_lock = threading.Lock()


def _throttle():
    """Sleep just enough to keep requests spaced ~MIN_REQUEST_INTERVAL apart."""
    global _last_request_ts
    with _throttle_lock:
        now = time.time()
        elapsed = now - _last_request_ts
        if elapsed < MIN_REQUEST_INTERVAL:
            time.sleep(MIN_REQUEST_INTERVAL - elapsed)
            now = time.time()
        _last_request_ts = now


def throttled_urlopen(req, timeout: int = 8, retries: int = 3, backoff: float = 0.8):
    """
    Open a request with soft rate limiting and bounded retries.

    Args:
        req: A urllib.request.Request (or URL string).
        timeout: Per-attempt socket timeout in seconds.
        retries: Total number of attempts (2-3 per spec).
        backoff: Base backoff seconds; attempt N waits backoff * N.

    Returns:
        The urlopen response object (supports the context-manager protocol).

    Raises:
        The last exception encountered if every attempt fails.
    """
    last_err = None
    for attempt in range(1, max(1, retries) + 1):
        _throttle()
        try:
            return urllib.request.urlopen(req, timeout=timeout)
        except Exception as e:  # noqa: BLE001 - surface the final error to caller
            last_err = e
            if attempt < retries:
                time.sleep(backoff * attempt)
    raise last_err
