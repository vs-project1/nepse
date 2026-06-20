# Fail Loud & Observability Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make backend failures and degradation observable — logged with context and surfaced in the API response — without weakening existing resilience/fallback behavior.

**Architecture:** Add a central stdlib-logging config (console + rotating file) and a small degradation-event model. The provider chain accumulates degradation events into the `meta` dict it already returns; the API layer copies them into the JSON response. Dangerous silent `except` blocks are narrowed and logged; `print()` diagnostics are replaced with module loggers; dead code is removed.

**Tech Stack:** Python 3, FastAPI, stdlib `logging` + `logging.handlers.RotatingFileHandler`, pytest.

## Global Constraints

- **No new runtime dependencies.** Logging uses the stdlib only.
- **Resilience is preserved.** Every existing fallback path keeps its current behavior; we add logging + warnings, we do not convert recoverable failures into user-facing errors (except where narrowing a catch that masks a real bug).
- **`meta` shape is stable:** every `meta` returned by `chain.fetch()` contains `warnings: list[dict]` (possibly empty) and `degraded: bool` (default `False`).
- **Warning dict shape:** `{"code": str, "message": str, "detail": dict}`.
- **Logging:** stdlib `logging`; level from `LOG_LEVEL` env (default `INFO`); handlers = console (stderr) + `logs/app.log` (RotatingFileHandler, `maxBytes=5_000_000`, `backupCount=3`).
- **All 75 existing tests must stay green.**
- **Git:** the repo is NOT under version control. The "Checkpoint" step at the end of each task runs the full test suite instead of `git commit`. If you choose to `git init`, replace checkpoints with commits using the suggested messages.
- **Refinement vs. spec:** the spec named the new module `backend/warnings.py`; this plan uses `backend/degradation.py` instead to avoid shadowing Python's stdlib `warnings` module. Behavior is identical.

---

## File Structure

- **Create** `backend/logging_config.py` — central logging setup (`configure_logging()`).
- **Create** `backend/degradation.py` — degradation-event model, stable codes, `add_warning()` / `ensure_warning_fields()` helpers.
- **Create** `tests/test_logging_config.py` — logging config behavior.
- **Create** `tests/test_degradation.py` — degradation model behavior.
- **Create** `tests/test_http_util.py` — throttle/retry/logging (module currently untested).
- **Create** `tests/test_chain_warnings.py` — `meta` warnings/degraded population.
- **Create** `tests/test_live_fetch.py` — opt-in live data-fetch smoke test.
- **Modify** `backend/providers/http_util.py` — per-attempt + final-failure logging.
- **Modify** `backend/providers/chain.py` — logger, warnings in `meta`, market-status resolver.
- **Modify** `backend/main.py` — startup logging, surface warnings, stale-cache copy fix, replace `print()`.
- **Modify** `backend/data_quality.py` — narrow bare `except:`, log it.
- **Modify** `backend/data_normalization.py` — log `TIMESTAMP_FALLBACK`.
- **Modify** `tests/test_api.py` — assert response carries `warnings`/`degraded`.
- **Modify** `.gitignore` — add `logs/`.
- **Delete** `backend/cache.py` — dead, broken module.

---

## Task 1: Logging infrastructure

**Files:**
- Create: `backend/logging_config.py`
- Test: `tests/test_logging_config.py`
- Modify: `.gitignore`

**Interfaces:**
- Consumes: nothing.
- Produces: `configure_logging() -> None` (idempotent; sets up root logger with console + rotating-file handlers; level from `LOG_LEVEL`).

- [ ] **Step 1: Write the failing test**

```python
# tests/test_logging_config.py
import logging
import os
from pathlib import Path
import importlib


def _reset_logging_module():
    import backend.logging_config as lc
    importlib.reload(lc)
    return lc


def test_configure_logging_is_idempotent(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    lc = _reset_logging_module()
    lc.configure_logging()
    count_after_first = len(logging.getLogger().handlers)
    lc.configure_logging()
    count_after_second = len(logging.getLogger().handlers)
    assert count_after_first == count_after_second
    assert count_after_first >= 2  # console + file


def test_configure_logging_respects_env_level(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("LOG_LEVEL", "DEBUG")
    lc = _reset_logging_module()
    lc.configure_logging()
    assert logging.getLogger().level == logging.DEBUG


def test_configure_logging_creates_log_file(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    lc = _reset_logging_module()
    lc.configure_logging()
    logging.getLogger("test").warning("hello")
    for h in logging.getLogger().handlers:
        h.flush()
    assert (Path(tmp_path) / "logs" / "app.log").exists()
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_logging_config.py -v`
Expected: FAIL (`ModuleNotFoundError: backend.logging_config`).

- [ ] **Step 3: Write minimal implementation**

```python
# backend/logging_config.py
"""Central logging configuration for the NEPSE backend.

Console (stderr) + rotating file at logs/app.log. Level from LOG_LEVEL
(default INFO). Idempotent so tests / reloads don't duplicate handlers.
"""
import logging
import os
from logging.handlers import RotatingFileHandler
from pathlib import Path

_configured = False
_FORMAT = "%(asctime)s %(levelname)s %(name)s: %(message)s"


def configure_logging() -> None:
    global _configured
    if _configured:
        return

    level_name = os.environ.get("LOG_LEVEL", "INFO").upper()
    level = getattr(logging, level_name, logging.INFO)
    if not isinstance(level, int):
        level = logging.INFO

    log_dir = Path("logs")
    log_dir.mkdir(parents=True, exist_ok=True)

    formatter = logging.Formatter(_FORMAT)

    console = logging.StreamHandler()  # stderr by default
    console.setFormatter(formatter)

    file_handler = RotatingFileHandler(
        log_dir / "app.log",
        maxBytes=5_000_000,
        backupCount=3,
        encoding="utf-8",
    )
    file_handler.setFormatter(formatter)

    root = logging.getLogger()
    root.setLevel(level)
    root.addHandler(console)
    root.addHandler(file_handler)

    _configured = True
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_logging_config.py -v`
Expected: PASS (3 passed).

- [ ] **Step 5: Add `logs/` to `.gitignore`**

Append this line to `.gitignore`:

```
logs/
```

- [ ] **Step 6: Checkpoint**

Run: `python -m pytest -q`
Expected: all previously-passing tests still pass, plus 3 new. (Suggested commit message if using git: `feat: add central logging configuration`.)

---

## Task 2: Degradation-event model

**Files:**
- Create: `backend/degradation.py`
- Test: `tests/test_degradation.py`

**Interfaces:**
- Consumes: nothing.
- Produces:
  - Constants: `PROVIDER_DETAILS_FAILED`, `PROVIDER_HISTORY_FAILED`, `SERVING_STALE_CACHE`, `MARKET_STATUS_UNKNOWN`, `TIMESTAMP_FALLBACK` (all `str`).
  - `add_warning(meta: dict, code: str, message: str, detail: dict | None = None) -> dict` — appends `{"code","message","detail"}` to `meta["warnings"]` and sets `meta["degraded"] = True`.
  - `ensure_warning_fields(meta: dict) -> dict` — sets `meta.setdefault("warnings", [])` and `meta.setdefault("degraded", False)`.

- [ ] **Step 1: Write the failing test**

```python
# tests/test_degradation.py
from backend.degradation import (
    add_warning,
    ensure_warning_fields,
    PROVIDER_DETAILS_FAILED,
    MARKET_STATUS_UNKNOWN,
)


def test_ensure_warning_fields_sets_defaults():
    meta = {"source": "live"}
    ensure_warning_fields(meta)
    assert meta["warnings"] == []
    assert meta["degraded"] is False


def test_ensure_warning_fields_preserves_existing():
    meta = {"warnings": [{"code": "X", "message": "m", "detail": {}}], "degraded": True}
    ensure_warning_fields(meta)
    assert len(meta["warnings"]) == 1
    assert meta["degraded"] is True


def test_add_warning_appends_and_flags():
    meta = {}
    ensure_warning_fields(meta)
    add_warning(meta, PROVIDER_DETAILS_FAILED, "details failed", {"symbol": "NABIL"})
    assert meta["degraded"] is True
    assert meta["warnings"][0] == {
        "code": PROVIDER_DETAILS_FAILED,
        "message": "details failed",
        "detail": {"symbol": "NABIL"},
    }


def test_add_warning_defaults_detail_to_empty_dict():
    meta = {}
    add_warning(meta, MARKET_STATUS_UNKNOWN, "no market flag")
    assert meta["warnings"][0]["detail"] == {}
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_degradation.py -v`
Expected: FAIL (`ModuleNotFoundError: backend.degradation`).

- [ ] **Step 3: Write minimal implementation**

```python
# backend/degradation.py
"""Structured degradation events surfaced through the provider-chain meta dict.

A warning is a plain dict: {"code": str, "message": str, "detail": dict}.
`add_warning` appends one and flips meta["degraded"] True.
`ensure_warning_fields` guarantees the stable meta shape.
"""
from typing import Optional

PROVIDER_DETAILS_FAILED = "PROVIDER_DETAILS_FAILED"
PROVIDER_HISTORY_FAILED = "PROVIDER_HISTORY_FAILED"
SERVING_STALE_CACHE = "SERVING_STALE_CACHE"
MARKET_STATUS_UNKNOWN = "MARKET_STATUS_UNKNOWN"
TIMESTAMP_FALLBACK = "TIMESTAMP_FALLBACK"


def ensure_warning_fields(meta: dict) -> dict:
    meta.setdefault("warnings", [])
    meta.setdefault("degraded", False)
    return meta


def add_warning(meta: dict, code: str, message: str, detail: Optional[dict] = None) -> dict:
    ensure_warning_fields(meta)
    meta["warnings"].append({"code": code, "message": message, "detail": detail or {}})
    meta["degraded"] = True
    return meta
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_degradation.py -v`
Expected: PASS (4 passed).

- [ ] **Step 5: Checkpoint**

Run: `python -m pytest -q`
Expected: all green. (Commit message: `feat: add degradation-event model`.)

---

## Task 3: Logging in the HTTP helper (+ first tests for it)

**Files:**
- Modify: `backend/providers/http_util.py`
- Test: `tests/test_http_util.py`

**Interfaces:**
- Consumes: nothing new (uses stdlib `logging`).
- Produces: unchanged public signature `throttled_urlopen(req, timeout=8, retries=3, backoff=0.8)`. Adds a module logger `logging.getLogger("backend.providers.http_util")` that logs each failed attempt (WARNING) and final exhaustion (ERROR).

- [ ] **Step 1: Write the failing test**

```python
# tests/test_http_util.py
import logging
import pytest
from backend.providers import http_util


def test_retries_then_succeeds(monkeypatch):
    calls = {"n": 0}

    def fake_urlopen(req, timeout=8):
        calls["n"] += 1
        if calls["n"] < 3:
            raise OSError("transient")
        return "RESP"

    monkeypatch.setattr(http_util.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(http_util.time, "sleep", lambda *_: None)

    result = http_util.throttled_urlopen("http://example", retries=3)
    assert result == "RESP"
    assert calls["n"] == 3


def test_raises_last_error_after_exhaustion(monkeypatch):
    def fake_urlopen(req, timeout=8):
        raise OSError("always down")

    monkeypatch.setattr(http_util.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(http_util.time, "sleep", lambda *_: None)

    with pytest.raises(OSError, match="always down"):
        http_util.throttled_urlopen("http://example", retries=2)


def test_failed_attempts_are_logged(monkeypatch, caplog):
    def fake_urlopen(req, timeout=8):
        raise OSError("boom")

    monkeypatch.setattr(http_util.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(http_util.time, "sleep", lambda *_: None)

    with caplog.at_level(logging.WARNING, logger="backend.providers.http_util"):
        with pytest.raises(OSError):
            http_util.throttled_urlopen("http://example", retries=2)

    messages = [r.getMessage() for r in caplog.records]
    assert any("attempt" in m.lower() for m in messages)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_http_util.py -v`
Expected: FAIL on `test_failed_attempts_are_logged` (no log records emitted yet). The other two may pass already.

- [ ] **Step 3: Write minimal implementation**

Add the import and logger near the top of `backend/providers/http_util.py` (after the existing `import threading`):

```python
import logging

logger = logging.getLogger(__name__)
```

Replace the retry loop body (the `for attempt ...` block, lines ~59-67) with:

```python
    last_err = None
    for attempt in range(1, max(1, retries) + 1):
        _throttle()
        try:
            return urllib.request.urlopen(req, timeout=timeout)
        except Exception as e:  # noqa: BLE001 - surface the final error to caller
            last_err = e
            logger.warning(
                "HTTP request attempt %d/%d failed: %s", attempt, retries, e
            )
            if attempt < retries:
                time.sleep(backoff * attempt)
    logger.error("HTTP request failed after %d attempts: %s", retries, last_err)
    raise last_err
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_http_util.py -v`
Expected: PASS (3 passed).

- [ ] **Step 5: Checkpoint**

Run: `python -m pytest -q`
Expected: all green. (Commit message: `feat: log HTTP retry attempts in throttled_urlopen`.)

---

## Task 4: Provider chain — warnings in `meta`, logging, market-status resolver

**Files:**
- Modify: `backend/providers/chain.py`
- Test: `tests/test_chain_warnings.py`

**Interfaces:**
- Consumes: `backend.degradation.add_warning`, `ensure_warning_fields`, and the code constants (Task 2).
- Produces:
  - `resolve_market_open(props: dict) -> bool | None` — returns the market-open flag from the first known path, else `None`.
  - `chain.fetch()` now returns `meta` that always includes `warnings` and `degraded`, with codes emitted for: details failure, history failure, serving stale cache, unknown market status.
  - Behavior (which data is returned, `source`, `confidence`) is otherwise unchanged.

- [ ] **Step 1: Write the failing test**

```python
# tests/test_chain_warnings.py
import time
from unittest.mock import patch
from backend.providers.chain import ProviderChain, resolve_market_open
from backend.db import init_db, save_cached_stock, get_conn
from backend.degradation import (
    PROVIDER_DETAILS_FAILED,
    SERVING_STALE_CACHE,
    MARKET_STATUS_UNKNOWN,
)


def _expire(symbol):
    with get_conn() as conn:
        conn.execute(
            "UPDATE stock_cache SET last_updated = ? WHERE symbol = ?",
            (int(time.time()) - 100000, symbol),
        )
        conn.commit()


def test_clean_live_fetch_has_empty_warnings():
    init_db()
    details = {"props": {"symbol": "CLEAN", "latestPrice": {"percent_change": 1.0}}}
    history = {"s": "ok", "t": [1000], "c": [100.0]}
    chain = ProviderChain()
    with patch.object(chain.details_provider, "fetch_details", return_value=details), \
         patch.object(chain.history_provider, "fetch_history", return_value=history):
        _, _, meta = chain.fetch("CLEAN")
    assert meta["warnings"] == [] or all(
        w["code"] == MARKET_STATUS_UNKNOWN for w in meta["warnings"]
    )
    assert "degraded" in meta


def test_partial_failure_emits_details_and_stale_warnings():
    init_db()
    cd = {"props": {"symbol": "PART", "latestPrice": {"percent_change": 0.5}}}
    ch = {"s": "ok", "t": [1000], "c": [90.0]}
    save_cached_stock("PART", cd, ch, False)
    _expire("PART")
    chain = ProviderChain()
    with patch.object(chain.details_provider, "fetch_details", side_effect=Exception("down")), \
         patch.object(chain.history_provider, "fetch_history", return_value={"s": "ok", "t": [2000], "c": [95.0]}):
        _, _, meta = chain.fetch("PART")
    codes = {w["code"] for w in meta["warnings"]}
    assert PROVIDER_DETAILS_FAILED in codes
    assert SERVING_STALE_CACHE in codes
    assert meta["degraded"] is True


def test_resolve_market_open_known_and_unknown():
    assert resolve_market_open({"isMarketOpen": True}) is True
    assert resolve_market_open({"latestPrice": {"isMarketOpen": False}}) is False
    assert resolve_market_open({"latestPrice": {}}) is None
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_chain_warnings.py -v`
Expected: FAIL (`ImportError: cannot import name 'resolve_market_open'`).

- [ ] **Step 3a: Discovery — find the real market-status field (one-time, informational)**

Run (network required; if offline, skip and rely on the candidate-path list below):

```bash
python -c "
from backend.db import init_db; init_db()
from backend.providers.chain import ProviderChain
d,_,_ = ProviderChain().fetch('NABIL')
props = d.get('props', {})
import json
print('top-level isMarketOpen:', props.get('isMarketOpen'))
print('latestPrice keys:', list((props.get('latestPrice') or {}).keys()))
print('stocksGenralInfo keys:', list((props.get('stocksGenralInfo') or {}).keys()))
"
```

Note which key holds the market-open flag. If found, ensure it appears in the `_CANDIDATE_PATHS` list in Step 3b; if not present anywhere, the resolver correctly returns `None` and we emit `MARKET_STATUS_UNKNOWN`.

- [ ] **Step 3b: Write the implementation**

Add imports near the top of `backend/providers/chain.py` (after the existing imports):

```python
import logging
from backend.degradation import (
    add_warning,
    ensure_warning_fields,
    PROVIDER_DETAILS_FAILED,
    PROVIDER_HISTORY_FAILED,
    SERVING_STALE_CACHE,
    MARKET_STATUS_UNKNOWN,
)

logger = logging.getLogger(__name__)

# Candidate paths where the upstream payload may carry the market-open flag.
# Each entry is a tuple of nested dict keys.
_CANDIDATE_PATHS = (
    ("isMarketOpen",),
    ("latestPrice", "isMarketOpen"),
    ("stocksGenralInfo", "isMarketOpen"),
    ("masterData", "isMarketOpen"),
)


def resolve_market_open(props: dict):
    """Return the market-open bool from the first known path, else None."""
    if not props:
        return None
    for path in _CANDIDATE_PATHS:
        node = props
        ok = True
        for key in path:
            if isinstance(node, dict) and key in node:
                node = node[key]
            else:
                ok = False
                break
        if ok and isinstance(node, bool):
            return node
    return None
```

Update `get_dynamic_ttl` to use the resolver (replace its `is_market_open = props.get("isMarketOpen", False)` line):

```python
    is_market_open = resolve_market_open(props)
    if not is_market_open:   # None or False both fall through to the closed TTL
        return 43200  # 12 hours
```

Now thread warnings through `fetch()`. Replace the two provider `except` blocks (lines ~64-77) with logging:

```python
            # 1. Fetch Details from NepseAlpha
            try:
                details = self.details_provider.fetch_details(symbol)
                if details:
                    got_live_details = True
            except Exception as e:
                logger.warning("NepseAlpha details fetch failed for %s: %s", symbol, e, exc_info=True)

            # 2. Fetch History from TradingView
            try:
                history = self.history_provider.fetch_history(symbol)
                if history:
                    got_live_history = True
            except Exception as e:
                logger.warning("TradingView history fetch failed for %s: %s", symbol, e, exc_info=True)
```

At the start of `fetch()`, right after `now = int(time.time())`, the cache-hit return must include warning fields. Update the cache-hit `meta` (lines ~50-55) to:

```python
                    meta = {
                        "source": "cache",
                        "timestamp": cached["last_updated"],
                        "confidence": 0.9,
                    }
                    ensure_warning_fields(meta)
                    market = resolve_market_open(cached["details"].get("props", {}))
                    if market is None:
                        add_warning(meta, MARKET_STATUS_UNKNOWN,
                                    "market-open status unavailable in cached payload",
                                    {"symbol": symbol})
                    return cached["details"], cached["history"], meta
```

Update the **live success** branch (lines ~86-96) to attach warning fields + market check:

```python
            if got_live_details and got_live_history:
                if details and history:
                    market = resolve_market_open(details.get("props", {}))
                    is_market_open = bool(market)
                    save_cached_stock(symbol, details, history, is_market_open)
                    meta = {"source": "live", "timestamp": now, "confidence": 1.0}
                    ensure_warning_fields(meta)
                    if not got_live_details:
                        add_warning(meta, PROVIDER_DETAILS_FAILED, "details provider failed", {"symbol": symbol})
                    if market is None:
                        add_warning(meta, MARKET_STATUS_UNKNOWN,
                                    "market-open status could not be resolved from payload",
                                    {"symbol": symbol})
                    return details, history, meta
```

Update the **partial failure** branch (lines ~97-104):

```python
            elif (got_live_details or got_live_history) and details and history:
                meta = {
                    "source": "stale",
                    "timestamp": cached["last_updated"] if cached else now,
                    "confidence": 0.7,
                }
                ensure_warning_fields(meta)
                if not got_live_details:
                    add_warning(meta, PROVIDER_DETAILS_FAILED, "details provider failed; using cached details", {"symbol": symbol})
                if not got_live_history:
                    add_warning(meta, PROVIDER_HISTORY_FAILED, "history provider failed; using cached history", {"symbol": symbol})
                add_warning(meta, SERVING_STALE_CACHE, "serving partially stale data", {"symbol": symbol})
                return details, history, meta
```

Update the **complete failure** branch (lines ~105-112):

```python
            elif details and history:
                meta = {
                    "source": "stale",
                    "timestamp": cached["last_updated"] if cached else now,
                    "confidence": 0.5,
                }
                ensure_warning_fields(meta)
                add_warning(meta, PROVIDER_DETAILS_FAILED, "details provider failed; using cached details", {"symbol": symbol})
                add_warning(meta, PROVIDER_HISTORY_FAILED, "history provider failed; using cached history", {"symbol": symbol})
                add_warning(meta, SERVING_STALE_CACHE, "serving fully cached (stale) data", {"symbol": symbol})
                return details, history, meta
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_chain_warnings.py tests/test_providers.py tests/test_scraper_fallback.py -v`
Expected: PASS. The existing fallback tests still assert `source`/`confidence` — those are unchanged.

- [ ] **Step 5: Checkpoint**

Run: `python -m pytest -q`
Expected: all green. (Commit message: `feat: surface provider degradation as warnings in chain meta`.)

---

## Task 5: API layer — startup logging, surface warnings, fix stale-cache mutation, replace prints

**Files:**
- Modify: `backend/main.py`
- Test: `tests/test_api.py`

**Interfaces:**
- Consumes: `chain.fetch()` `meta` with `warnings`/`degraded` (Task 4); `configure_logging` (Task 1); `add_warning`/codes (Task 2).
- Produces: `/api/stock/{symbol}` JSON now contains `warnings: list` and `degraded: bool`. The stale-cache fallback returns a copy (cached object no longer mutated).

- [ ] **Step 1: Write the failing test**

Add to `tests/test_api.py` (uses the existing `server_url` fixture and `requests`/`httpx` already used there — match the file's existing HTTP client; the snippet below uses `requests`):

```python
import requests


def test_stock_response_includes_warning_fields(server_url, monkeypatch):
    # Force a clean live fetch through the provider chain.
    from backend.providers.chain import ProviderChain
    details = {"props": {"symbol": "WARN", "latestPrice": {"percent_change": 1.0, "today_price": 100}}}
    history = {"s": "ok", "t": [1000], "c": [100.0]}

    def fake_fetch(self, symbol):
        meta = {"source": "live", "timestamp": 1, "confidence": 1.0, "warnings": [], "degraded": False}
        return details, history, meta

    monkeypatch.setattr(ProviderChain, "fetch", fake_fetch)
    r = requests.get(f"{server_url}/api/stock/WARN")
    assert r.status_code == 200
    body = r.json()
    assert "warnings" in body
    assert "degraded" in body
    assert isinstance(body["warnings"], list)
```

> If `tests/test_api.py` uses FastAPI's `TestClient` instead of the live `server_url` fixture, adapt: build `TestClient(app)` and `monkeypatch` before the request. Check the top of the file for the existing pattern and follow it.

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_api.py -k warning_fields -v`
Expected: FAIL (`KeyError`/assertion: `warnings` not in body).

- [ ] **Step 3: Write the implementation**

Add the logging import and startup call near the top of `backend/main.py` (after existing imports, before `init_cache(...)` on line 18):

```python
from backend.logging_config import configure_logging
from backend.degradation import add_warning, SERVING_STALE_CACHE

configure_logging()
import logging
logger = logging.getLogger(__name__)
```

In `get_stock_details`, fix the stale-cache fallback (replace lines ~81-87):

```python
    try:
        raw_data, history_data, meta = get_provider_chain().fetch(symbol)
    except Exception as e:
        logger.error("Provider chain failed for %s: %s", symbol, e, exc_info=True)
        if cached_result:
            value, _ = cached_result
            value = dict(value)  # copy: never mutate the cached object in place
            value["cache_status"] = "stale"
            add_warning(value, SERVING_STALE_CACHE,
                        "live fetch failed; serving last cached quote", {"symbol": symbol})
            return value
        raise HTTPException(status_code=404, detail=str(e))
```

In the same function, surface the chain's warnings into the response. Find the `clean_data = { ... }` dict (lines ~152-194) and add two keys before the closing brace (after `"quality_banner": quality_banner,`):

```python
        "warnings": meta.get("warnings", []),
        "degraded": meta.get("degraded", False),
```

Replace the remaining `print()` diagnostics in `main.py`:
- Line ~228 `print(f"History quality check failed for {symbol}: {qe}")` →
  `logger.warning("History quality check failed for %s: %s", symbol, qe, exc_info=True)`
- Line ~304 `print(f"Failed to load stock list from db cache: {dbe}")` →
  `logger.warning("Failed to load stock list from db cache: %s", dbe, exc_info=True)`
- Line ~316 `print(f"Failed to fetch stock names live: {e}")` →
  `logger.warning("Failed to fetch stock names live: %s", e, exc_info=True)`

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_api.py -v`
Expected: PASS (new test + all existing API tests).

- [ ] **Step 5: Checkpoint**

Run: `python -m pytest -q`
Expected: all green. (Commit message: `feat: surface warnings in API response; fix stale-cache mutation`.)

---

## Task 6: Narrow dangerous catches + log timestamp fallback

**Files:**
- Modify: `backend/data_quality.py`
- Modify: `backend/data_normalization.py`

**Interfaces:**
- Consumes: stdlib `logging`; `backend.degradation.TIMESTAMP_FALLBACK` (constant only, used in the log message).
- Produces: no signature changes. The bare `except:` in `data_quality.py` is narrowed + logged; `_resolve_timestamp` logs when it falls back to `utcnow()`.

- [ ] **Step 1: Write the failing test**

```python
# add to tests/test_upgrade_v2.py (or a new tests/test_failloud.py)
import logging
from backend.data_normalization import _resolve_timestamp


def test_timestamp_fallback_is_logged(caplog):
    with caplog.at_level(logging.WARNING, logger="backend.data_normalization"):
        # No ISO date and no epoch date -> must fall back AND log.
        ts = _resolve_timestamp([], [], 0)
    assert ts.endswith("Z")
    assert any("TIMESTAMP_FALLBACK" in r.getMessage() for r in caplog.records)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest -k timestamp_fallback_is_logged -v`
Expected: FAIL (no log record).

- [ ] **Step 3: Write the implementation**

In `backend/data_normalization.py`, add at the top (after existing imports):

```python
import logging
from backend.degradation import TIMESTAMP_FALLBACK

logger = logging.getLogger(__name__)
```

Replace the final `return` of `_resolve_timestamp` (line ~95):

```python
    logger.warning(
        "%s: no ISO or epoch timestamp for candle %d; using current time",
        TIMESTAMP_FALLBACK, i,
    )
    return datetime.utcnow().isoformat() + "Z"
```

In `backend/data_quality.py`, add at the top (after existing imports):

```python
import logging

logger = logging.getLogger(__name__)
```

Replace the bare `except:` freshness block (lines ~234-235):

```python
            except (ValueError, TypeError, AttributeError) as e:
                logger.warning("Freshness computation failed: %s", e)
                freshness = 0.5
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest -k timestamp_fallback_is_logged -v`
Expected: PASS.

- [ ] **Step 5: Checkpoint**

Run: `python -m pytest -q`
Expected: all green. (Commit message: `fix: narrow silent excepts and log data-quality fallbacks`.)

---

## Task 7: Remove dead module `backend/cache.py`

**Files:**
- Delete: `backend/cache.py`

**Interfaces:**
- Consumes: nothing.
- Produces: nothing. Pure removal; verified no imports reference it.

- [ ] **Step 1: Confirm no references**

Run: `grep -rn "backend.cache\b\|from backend.cache import\|init_cache_db\|set_data\|get_data" --include=*.py .`
Expected: the only hits are inside `backend/cache.py` itself. (If anything else references it, STOP and report — do not delete.)

- [ ] **Step 2: Delete the file**

Run: `rm backend/cache.py`

- [ ] **Step 3: Verify imports still resolve**

Run: `python -c "import backend.main"`
Expected: no error.

- [ ] **Step 4: Checkpoint**

Run: `python -m pytest -q`
Expected: all green. (Commit message: `chore: remove dead backend/cache.py`.)

---

## Task 8: Opt-in live data-fetch smoke test

**Files:**
- Create: `tests/test_live_fetch.py`

**Interfaces:**
- Consumes: `backend.providers.chain.ProviderChain` (live, real network).
- Produces: a test that is **skipped unless `RUN_LIVE_TESTS=1`**, asserting real data fetching works end-to-end.

- [ ] **Step 1: Write the test**

```python
# tests/test_live_fetch.py
import os
import pytest
from backend.db import init_db
from backend.providers.chain import ProviderChain

pytestmark = pytest.mark.skipif(
    os.environ.get("RUN_LIVE_TESTS") != "1",
    reason="set RUN_LIVE_TESTS=1 to run live network tests",
)


def test_live_fetch_returns_real_data():
    init_db()
    details, history, meta = ProviderChain().fetch("NABIL")
    assert details and details.get("props"), "expected non-empty details payload"
    assert history and len(history.get("c", [])) > 0, "expected at least one history candle"
    assert meta["source"] == "live"
    assert "warnings" in meta and "degraded" in meta
```

- [ ] **Step 2: Verify it is skipped by default**

Run: `python -m pytest tests/test_live_fetch.py -v`
Expected: 1 skipped.

- [ ] **Step 3: Verify it passes against the live network (when enabled)**

Run (Git Bash): `RUN_LIVE_TESTS=1 python -m pytest tests/test_live_fetch.py -v`
Expected: PASS (1 passed) when network + providers are reachable. If providers are unreachable, the test fails loudly — that is the intended signal.

- [ ] **Step 4: Checkpoint**

Run: `python -m pytest -q`
Expected: all green (live test skipped). (Commit message: `test: add opt-in live data-fetch smoke test`.)

---

## Self-Review

**1. Spec coverage:**
- Logging infra (console + rotating file, `LOG_LEVEL`) → Task 1 ✓
- Warning model + stable codes → Task 2 ✓
- Fail-loud, keep resilience (log provider failures, still fall back) → Task 4 ✓
- Surface degradation in API → Task 5 ✓
- Narrow dangerous catches (`data_quality` bare except) + `TIMESTAMP_FALLBACK` observability → Task 6 ✓
- Market-status mis-read fix + `MARKET_STATUS_UNKNOWN` → Task 4 ✓
- Stale-cache in-place mutation fix → Task 5 ✓
- Remove dead `cache.py` → Task 7 ✓
- Tests: `http_util` (Task 3), warnings propagation (Tasks 4 & 5), live smoke (Task 8) ✓
- All existing tests stay green → every task's Checkpoint ✓
- Replace `print()` with loggers → chain (Task 4), main (Task 5) ✓

**2. Placeholder scan:** No "TBD"/"handle edge cases"/"similar to" — each code step contains literal code. The market-status discovery step (4.3a) is informational, with the resolver written concretely against a candidate-path list so it is correct whether or not the field is found. ✓

**3. Type consistency:** `add_warning(meta, code, message, detail=None)` and `ensure_warning_fields(meta)` are used with the same signatures in Tasks 4 and 5. `resolve_market_open(props)` defined and consumed consistently in Task 4. The warning dict shape `{code, message, detail}` matches across model, chain, and API. `meta["warnings"]`/`meta["degraded"]` names are consistent everywhere. ✓

No gaps found.
