# Design Spec — Fail Loud & Observability (Reliability Theme B)

- **Date:** 2026-06-21
- **Status:** Approved (design), pending implementation plan
- **Scope owner:** NEPSE Data Collector backend
- **Cycle:** Single spec → plan → implementation. Reliability Themes A (concurrency/state) and C (quant/data correctness) are explicitly out of scope (future cycles).

## Problem

The backend is functionally working — all 75 tests pass and live data fetching is verified (NepseAlpha details + TradingView history both return real data). But reliability problems are **invisible**:

- Failures are swallowed silently: a bare `except:` in `data_quality.py`, broad `except Exception` blocks across providers/strategies, and `print()`-based ad-hoc logging.
- When the app degrades (provider down, serving stale cache), nothing tells the caller. The API returns data that *looks* fresh.
- A latent bug discovered during live testing: `isMarketOpen` is read from the wrong path in `chain.py`, so the market is always treated as closed → quotes are cached for 12 hours instead of 60–180s, even mid-session. This is the archetypal silent failure this work targets.

**Goal:** make failures and degradation observable — logged with context *and* surfaced in the API response — without weakening the existing resilience (fallbacks must keep working).

## Decisions (from brainstorming)

1. **Fail-loud stance:** Keep all current fallback behavior; log every swallowed exception with full context. Additionally **surface degradation in the API response** as a structured field so the frontend/user can see it. Narrow only the genuinely dangerous catches.
2. **Logging:** Python stdlib `logging`, configured centrally. Output to **console (stderr) + rotating file**. Level via `LOG_LEVEL` env var (default `INFO`). Zero new dependencies.
3. **Degradation propagation mechanism:** Extend the existing `meta` dict returned by `chain.fetch()` (Approach 1) — explicit, stateless, testable. No `contextvars`, no log-scraping.

## Architecture & Components

### A. Logging infrastructure — `backend/logging_config.py` (new)
- `configure_logging() -> None`: idempotent setup of the root logger.
  - Console handler → stderr.
  - `logging.handlers.RotatingFileHandler` → `logs/app.log`, `maxBytes=5_000_000`, `backupCount=3`. Create `logs/` if missing.
  - Format: `%(asctime)s %(levelname)s %(name)s: %(message)s`.
  - Level read from `LOG_LEVEL` env (default `INFO`); unknown values fall back to `INFO`.
  - Idempotent: guard against duplicate handlers so repeated calls (tests, reload) don't multiply output.
- Called once at FastAPI startup in `main.py`.
- Each module declares `logger = logging.getLogger(__name__)`.
- `logs/` added to `.gitignore`.

### B. Warning model — `backend/warnings.py` (new)
- Lightweight structure for a degradation warning: fields `code`, `message`, `detail` (dict-serializable; a plain dataclass or dict factory).
- Stable code constants:
  - `PROVIDER_DETAILS_FAILED`
  - `PROVIDER_HISTORY_FAILED`
  - `SERVING_STALE_CACHE`
  - `MARKET_STATUS_UNKNOWN`
  - `TIMESTAMP_FALLBACK`
- Helper to append a warning to a `meta` dict and keep `meta["degraded"]` in sync.

### C. Provider chain — `backend/providers/chain.py` (edit)
- Replace `print(...)` in the two provider `except` blocks with `logger.warning("...", exc_info=True)`; **behavior unchanged** (still falls back).
- Accumulate warnings into `meta["warnings"]: list` and set `meta["degraded"]: bool`:
  - details fetch failed → `PROVIDER_DETAILS_FAILED`
  - history fetch failed → `PROVIDER_HISTORY_FAILED`
  - serving cache after a live failure → `SERVING_STALE_CACHE`
  - `isMarketOpen` not resolvable from the payload → `MARKET_STATUS_UNKNOWN`
- `meta` always includes `warnings` (possibly empty) and `degraded` (default `False`) so consumers have a stable shape.
- **Market-status fix:** locate the correct field in the NepseAlpha payload (props keys observed: `latestPrice`, `masterData`, `stocksGenralInfo`, ...). If found, read from the correct path so dynamic TTL works mid-session. If genuinely absent, keep the safe `False` default **but emit `MARKET_STATUS_UNKNOWN`** rather than silently assuming closed.

### D. API layer — `backend/main.py` (edit)
- Call `configure_logging()` at startup.
- Copy `meta["warnings"]` and `meta["degraded"]` into the response JSON for `/api/stock/{symbol}` (and the simulate endpoint where it shares the chain), alongside existing `quality` / `quality_banner` / `cache_status`.
- **Bug fix (stale-cache mutation):** at the stale fallback path (~line 85), copy the cached value before setting `cache_status = "stale"` so the cached object is not permanently mutated. Emit/propagate `SERVING_STALE_CACHE`.
- Replace `print()` error reporting with `logger`.

### E. Narrow dangerous catches (edit, audited list)
- `data_quality.py` bare `except:` (~line 234) → `except (ValueError, TypeError, KeyError)` + `logger.warning(..., exc_info=True)`; keep the `0.5` freshness default.
- Audit broad `except Exception` in pure-computation paths (`quant.py`, `quant_arb.py`, `data_normalization.py`, `strategies/stat_arb.py`): where the catch masks a logic bug rather than an expected external failure, narrow it and/or log so real errors are visible. Where it is legitimate resilience, keep behavior + add logging.
- `data_normalization.py` timestamp fallback to `utcnow()` → emit/log `TIMESTAMP_FALLBACK` (note: the lookahead-bias *fix* itself is Theme C; here we only make it observable).

### F. Remove dead code
- Delete `backend/cache.py` (unused; broken relative `DB_PATH`; the live cache is `cache_manager.py`). Verified no imports reference it.

## Data Flow (degradation example)

```
GET /api/stock/NABIL
  main.py → chain.fetch("NABIL")
     details provider raises  → logger.warning(exc_info) ; meta.warnings += PROVIDER_DETAILS_FAILED ; degraded=True
     falls back to cache       → meta.warnings += SERVING_STALE_CACHE
     isMarketOpen unresolved   → meta.warnings += MARKET_STATUS_UNKNOWN
  main.py copies meta.warnings/degraded into response JSON
  → client sees real data + {"degraded": true, "warnings": [ ... ]}
```

## Testing Strategy

- **`tests/test_http_util.py` (new):** throttle spacing (`MIN_REQUEST_INTERVAL`), retry count/backoff, final-error re-raise, per-attempt warning logging. (Module is currently untested.)
- **`tests/test_warnings.py` (new):** warning model shape; `meta` degraded flag stays in sync as warnings are appended.
- **`tests/test_providers.py` (extend):** simulate provider failure / stale fallback / missing market status; assert the corresponding warning codes appear in `meta["warnings"]` and `meta["degraded"]` is set.
- **Integration (extend `tests/test_api.py`):** assert the API JSON carries `warnings` / `degraded` in degraded scenarios and an empty `warnings` list on the clean path.
- **`tests/test_live_fetch.py` (new, opt-in):** skipped unless `RUN_LIVE_TESTS=1`; fetches a real symbol and asserts non-empty details + ≥1 history candle + `meta["source"] == "live"`. Keeps "is data fetching correct?" continuously verifiable without making the default suite network-dependent.
- All 75 existing tests must continue to pass.

## Acceptance Criteria

1. `configure_logging()` exists, is idempotent, writes to console + `logs/app.log` (rotating), honors `LOG_LEVEL`.
2. No `print()` remains in `backend/` for error/diagnostic reporting; replaced by module loggers.
3. The bare `except:` in `data_quality.py` is narrowed and logged; audited broad catches are addressed.
4. `chain.fetch()` returns `meta` always containing `warnings` (list) and `degraded` (bool); correct codes emitted for the four degradation conditions.
5. `/api/stock/{symbol}` response includes `warnings` and `degraded`.
6. Stale-cache fallback no longer mutates the cached object in place.
7. `MARKET_STATUS_UNKNOWN` is emitted when market status can't be resolved; if the correct field is found, dynamic TTL reflects real market state.
8. `backend/cache.py` is removed; no import breaks.
9. New tests pass; existing suite stays green; opt-in live test passes when `RUN_LIVE_TESTS=1`.

## Out of Scope

- Theme A: thread-safe singletons, SQLite WAL/timeout/connection handling.
- Theme C: NaN/inf guards in backtest metrics, lookahead-bias timestamp *fix*, valuation-math domain guards. (Theme B only makes these *observable*.)
- Frontend rendering of the new `warnings`/`degraded` field.
- Refactoring large files (`main.py`, `app.js`).

## Notes

- Repo is not under git (`Is a git repository: false`), so the "commit the spec" step is skipped; the spec lives at `docs/superpowers/specs/2026-06-21-fail-loud-observability-design.md`.
