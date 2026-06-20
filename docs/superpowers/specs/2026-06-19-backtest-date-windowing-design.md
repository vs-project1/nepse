# Backtest Date-Range Windowing — Design

**Date:** 2026-06-19
**Status:** Approved (pending spec review)
**Scope:** Make `start_date` / `end_date` actually window the backtest simulation.

---

## 1. Problem

`POST /api/backtest` (spec §11) accepts `start_date` / `end_date`, and
`validate_backtest_inputs` checks them, but the engine ignores them: every
backtest runs over the full ~2 years of daily history. This design adds true
date-range windowing to all three strategies (TMS, MRS, SAS).

## 2. Decisions (from brainstorming)

1. **Lookback-preserved windowing.** Trades and the equity curve are restricted
   to `[start_date, end_date]`, but candles *before* `start_date` are still used
   to warm up indicators. A 1-year window trades the full year.
2. **All three strategies windowed**, including SAS. For SAS, cointegration /
   rolling-OLS / spread stay computed over the full aligned series; only the
   trade loop + equity curve are restricted to the window.
3. **Clamp + warn, never hard-fail.** Clamp out-of-range dates to available
   data; no dates → full history (current behavior); short warm-up → run with a
   note; only an effectively empty tradable window returns HTTP 400.

## 3. Approach

Thread window **indices** through the existing backtest loops (chosen over
pre-slicing or data-layer filtering, both of which break lookback preservation).
Indicators continue to be computed over the full candle arrays — that *is* the
preserved lookback. Only the trading loop bounds and the equity curve start are
restricted to the resolved window.

## 4. Data Flow

```
POST /api/backtest(symbol, strategy, start_date?, end_date?)
GET  /api/strategies/backtest(symbol, strategy, start_date?, end_date?)   # dates added, optional
   └─> get_strategies_backtest:
         data = {symbol, details, history, window: {start_date, end_date}}
         strat.backtest(data)
           └─> run_strategy_backtest / run_sas_backtest
                 └─> resolve_window(date_strings, start, end) -> (start_idx, end_idx, notes)
```

`POST /api/backtest` delegates to the same shared logic as the GET endpoint, so
behavior is identical between them.

## 5. New Module: `backend/strategies/window.py`

```python
def resolve_window(date_strings, start_date, end_date):
    """
    Map an inclusive [start_date, end_date] range onto candle indices.

    Args:
        date_strings: chronological list of 'YYYY-MM-DD' strings, one per candle
                      (oldest first). Callers convert epoch 't' to this form.
        start_date:   ISO date string or None.
        end_date:     ISO date string or None.

    Returns:
        (start_idx, end_idx, notes)
          start_idx: index of first candle >= start_date (0 if start_date None
                     or before first candle).
          end_idx:   index of last candle <= end_date (last index if end_date
                     None or after last candle).
          notes:     list[str] describing any clamping / parsing fallback.
    """
```

Rules:
- `start_date is None` → `start_idx = 0`.
- `end_date is None` → `end_idx = len-1`.
- `start_date` before first candle → clamp to `0` + note.
- `end_date` after last candle → clamp to `len-1` + note.
- Unparseable date → ignore that bound (treat as None) + note.
- `start_idx > end_idx` after resolution → return as-is; caller detects the
  empty window and raises.

The helper is pure (no I/O), single-purpose, and unit-testable in isolation.

## 6. Backtest Engine Changes (`backend/strategies/backtest.py`)

### 6.1 Single-asset (`run_strategy_backtest`)
- Read `window = data.get("window")`. Build `date_strings` from `history["t"]`.
- `start_idx, end_idx, notes = resolve_window(date_strings, start, end)`.
- `WARMUP = 200`. `trade_start = max(WARMUP, start_idx)`.
- If `trade_start > end_idx` → raise `ValueError("date window has no tradable candles after warm-up")` (caller maps to HTTP 400).
- Loop `for t in range(trade_start, end_idx + 1)` (was `range(200, n)`).
- `equity_curve` is initialized at `trade_start` and appended through `end_idx`.
- Force-close any open position at `end_idx` (was `n-1`).
- Keep the existing `n < 200` total-history guard (returns the zeroed result).
- Attach a `window` block (see §7) to the returned dict.

### 6.2 SAS pairs (`run_sas_backtest`)
- Same pattern using `partner["aligned_dates"]` (already `'YYYY-MM-DD'`) and `WARMUP = 60`.
- Cointegration, rolling OLS, betas/alphas, and spread remain computed over the
  full aligned series in `find_best_partner` (unchanged).
- Loop `for t in range(max(60, start_idx), end_idx + 1)`; equity + force-close
  bounded to `end_idx`.
- Attach the `window` block.

Because trading only begins at `trade_start` (inside the window), no position
can be carried in from before the window — no pre-window state to reconcile.

## 7. Output (additive)

Every backtest result gains a `window` block. Existing keys
(`return`, `sharpe`, `max_drawdown`, `win_rate`, `trade_count`, `equity_curve`)
are unchanged, so the frontend and existing tests keep working.

```json
"window": {
  "requested": {"start": "2024-01-01", "end": "2025-01-01"},
  "effective": {"start": "2024-01-02", "end": "2024-12-31"},
  "candles_total": 488,
  "candles_in_window": 250,
  "warmup_candles": 200,
  "notes": ["end_date clamped to last available candle"]
}
```

Field definitions (explicit, to avoid ambiguity):
- `effective.start` = date at `trade_start = max(WARMUP, start_idx)` (the first
  day a trade can actually occur).
- `effective.end` = date at `end_idx`.
- `candles_total` = `len(history)` (full series).
- `candles_in_window` = number of simulated trading days = `end_idx - trade_start + 1`.
- `warmup_candles` = `trade_start` (count of candles consumed before the first
  tradable day).
- `equity_curve` length = `candles_in_window + 1` (initial equity point + one
  point per trading day).

When no dates are supplied, `requested` is `{start: null, end: null}`,
`effective` spans the full tradable range (`trade_start = WARMUP` .. last index),
and `notes` is empty.

## 8. Caching (`backend/main.py`)

Window becomes part of the cache key so windowed and full runs never collide:

```
strategy:{symbol}:{strategy}:{start or 'full'}:{end or 'full'}
```

TTL unchanged (6 h). `_get_prefix` still maps to `strategy:<last-segment>`; pass
an explicit TTL on `set()` so prefix-based config lookups don't matter.

## 9. API Changes (`backend/main.py`)

- `get_strategies_backtest(symbol, strategy, start_date=None, end_date=None)` —
  add optional query params; build the `window` dict; key the cache by window;
  preserve the existing `except HTTPException: raise` passthrough.
- `run_backtest` (POST) — pass `start_date` / `end_date` through to the shared
  logic instead of dropping them.

## 10. Error Handling

| Condition | Behavior |
|-----------|----------|
| No dates | Full history (unchanged) + empty-notes `window` block |
| start/end out of range | Clamp to data + note |
| Unparseable date | Ignore that bound + note |
| Warm-up shorter than ideal | Run anyway + note |
| Empty tradable window | `ValueError` → HTTP 400 |
| Total history `< warm-up` | Existing zeroed result (unchanged) |

## 11. Testing (all offline — data passed directly, no network)

New file `tests/test_backtest_windowing.py`:
- **`resolve_window` units:** normal range; clamp-low (start before data);
  clamp-high (end after data); both `None` → full; unparseable bound; empty
  window (`start_idx > end_idx`).
- **Single-asset windowing:** synthetic ~400-candle ascending series with
  epoch `t`; run `TrendMomentumStrategy().backtest(data)` with a window whose
  start is **after** the 200-candle warm-up (so `start_idx == trade_start`);
  assert the `window` block (effective start/end, counts) and that
  `equity_curve` length `== candles_in_window + 1`.
- **Empty-window guard:** a window after warm-up with no room → expect
  `ValueError`.
- **SAS resolution:** unit-test `resolve_window` on `'YYYY-MM-DD'` aligned dates
  (full SAS backtest needs a DB partner, so kept to the helper level).
- **Regression:** existing `tests/` must still pass (no-date path unchanged).

## 12. Out of Scope (YAGNI)

- Calendar-day vs trading-day conversion (window is matched against actual
  candle dates).
- Intraday / sub-daily windows.
- Windowing the non-backtest endpoints (`/signal`, charts).
- Re-running cointegration on the windowed sub-series for SAS.

## 13. Files Touched

- **New:** `backend/strategies/window.py`, `tests/test_backtest_windowing.py`
- **Modified:** `backend/strategies/backtest.py`, `backend/main.py`
