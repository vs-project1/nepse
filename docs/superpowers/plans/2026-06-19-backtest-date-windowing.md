# Backtest Date-Range Windowing Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make `start_date` / `end_date` actually window the NEPSE backtest simulation (TMS, MRS, SAS) instead of being ignored.

**Architecture:** A pure `resolve_window()` helper maps an inclusive date range onto candle indices. The backtest loops keep computing indicators/cointegration over the *full* history (preserving warm-up lookback) but restrict the trading loop and equity curve to the resolved window. Both `GET /api/strategies/backtest` and `POST /api/backtest` accept optional dates, threaded through the `data` dict; results gain an additive `window` block; the cache key includes the window.

**Tech Stack:** Python 3.10, FastAPI, numpy, pytest. Stdlib `datetime` for date parsing.

## Global Constraints

- This directory is **NOT a git repository** — do not run `git` commands. Each task ends with a **test checkpoint** instead of a commit.
- Run all commands from the project root: `D:/nepse Data collector` (bash shell).
- Tests must be **offline** — pass `data` dicts directly to strategies; never hit the network or the live provider chain.
- Dates are ISO `YYYY-MM-DD` strings. Candle timestamps in `history["t"]` are **epoch seconds**; SAS `aligned_dates` are already `YYYY-MM-DD` strings.
- Single-asset indicator warm-up = **200** candles; SAS warm-up = **60**.
- Output changes must be **additive** — never rename/remove existing result keys (`return`, `sharpe`, `max_drawdown`, `win_rate`, `trade_count`, `equity_curve`). Existing tests and the frontend depend on them.
- Indicators, rolling OLS, betas/alphas, and spread for SAS stay computed over the **full** series — only the trade loop + equity curve are windowed.

---

### Task 1: `resolve_window()` helper

**Files:**
- Create: `backend/strategies/window.py`
- Test: `tests/test_backtest_windowing.py`

**Interfaces:**
- Consumes: nothing (pure stdlib).
- Produces: `resolve_window(date_strings: list[str], start_date: str | None, end_date: str | None) -> tuple[int, int, list[str]]` returning `(start_idx, end_idx, notes)`. `start_idx` = index of first candle whose date `>= start_date` (0 if `start_date` is None/before first/unparseable). `end_idx` = index of last candle whose date `<= end_date` (last index if `end_date` is None/after last/unparseable). `notes` = list of human-readable clamp/parse messages. May return `start_idx > end_idx` (caller detects empty window).

- [ ] **Step 1: Write the failing tests**

Create `tests/test_backtest_windowing.py`:

```python
import pytest
from backend.strategies.window import resolve_window

DATES = [f"2024-01-{d:02d}" for d in range(1, 11)]  # 2024-01-01 .. 2024-01-10


def test_normal_range_inclusive():
    start_idx, end_idx, notes = resolve_window(DATES, "2024-01-03", "2024-01-07")
    assert (start_idx, end_idx) == (2, 6)
    assert notes == []


def test_none_dates_full_range():
    start_idx, end_idx, notes = resolve_window(DATES, None, None)
    assert (start_idx, end_idx) == (0, 9)
    assert notes == []


def test_start_before_data_clamps_low():
    start_idx, end_idx, notes = resolve_window(DATES, "2023-01-01", "2024-01-05")
    assert start_idx == 0
    assert end_idx == 4
    assert any("start" in n.lower() for n in notes)


def test_end_after_data_clamps_high():
    start_idx, end_idx, notes = resolve_window(DATES, "2024-01-05", "2030-01-01")
    assert start_idx == 4
    assert end_idx == 9
    assert any("end" in n.lower() for n in notes)


def test_unparseable_bound_ignored_with_note():
    start_idx, end_idx, notes = resolve_window(DATES, "not-a-date", "2024-01-05")
    assert start_idx == 0
    assert end_idx == 4
    assert any("parse" in n.lower() or "invalid" in n.lower() for n in notes)


def test_empty_window_when_start_after_end():
    # start date later than end date -> start_idx > end_idx
    start_idx, end_idx, _ = resolve_window(DATES, "2024-01-08", "2024-01-03")
    assert start_idx > end_idx


def test_start_between_candles_picks_next():
    # No exact match; first candle >= start
    dates = ["2024-01-01", "2024-01-05", "2024-01-10"]
    start_idx, end_idx, _ = resolve_window(dates, "2024-01-03", "2024-01-09")
    assert start_idx == 1  # 2024-01-05
    assert end_idx == 1    # last <= 2024-01-09 is 2024-01-05
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_backtest_windowing.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'backend.strategies.window'`.

- [ ] **Step 3: Implement `resolve_window`**

Create `backend/strategies/window.py`:

```python
"""
Date-range -> candle-index resolution for backtest windowing.

Pure, dependency-free helper. Maps an inclusive [start_date, end_date] range
onto integer indices into a chronological list of candle date strings.
"""

from datetime import datetime
from typing import List, Optional, Tuple


def _parse(date_str: Optional[str]) -> Optional[datetime]:
    if not date_str:
        return None
    try:
        return datetime.fromisoformat(str(date_str)[:10])
    except (ValueError, TypeError):
        return None


def resolve_window(
    date_strings: List[str],
    start_date: Optional[str],
    end_date: Optional[str],
) -> Tuple[int, int, List[str]]:
    """
    Resolve an inclusive [start_date, end_date] range onto candle indices.

    Args:
        date_strings: chronological 'YYYY-MM-DD' strings (oldest first).
        start_date: ISO date string or None.
        end_date: ISO date string or None.

    Returns:
        (start_idx, end_idx, notes). start_idx is the first candle >= start_date
        (0 if None/before-first/unparseable); end_idx is the last candle
        <= end_date (last index if None/after-last/unparseable). May return
        start_idx > end_idx for an empty window.
    """
    notes: List[str] = []
    n = len(date_strings)
    if n == 0:
        return 0, -1, ["no candles available"]

    parsed = [_parse(d) for d in date_strings]
    first_valid = next((d for d in parsed if d is not None), None)
    last_valid = next((d for d in reversed(parsed) if d is not None), None)

    # --- start boundary ---
    start_idx = 0
    raw_start = _parse(start_date)
    if start_date and raw_start is None:
        notes.append(f"could not parse start_date '{start_date}'; using first candle")
    elif raw_start is not None:
        if first_valid is not None and raw_start < first_valid:
            notes.append("start_date before first available candle; clamped to start")
            start_idx = 0
        else:
            idx = next((i for i, d in enumerate(parsed) if d is not None and d >= raw_start), None)
            if idx is None:
                # start after every candle -> empty window
                start_idx = n
            else:
                start_idx = idx

    # --- end boundary ---
    end_idx = n - 1
    raw_end = _parse(end_date)
    if end_date and raw_end is None:
        notes.append(f"could not parse end_date '{end_date}'; using last candle")
    elif raw_end is not None:
        if last_valid is not None and raw_end > last_valid:
            notes.append("end_date after last available candle; clamped to end")
            end_idx = n - 1
        else:
            idx = next((i for i in range(n - 1, -1, -1)
                        if parsed[i] is not None and parsed[i] <= raw_end), None)
            if idx is None:
                end_idx = -1  # end before every candle -> empty window
            else:
                end_idx = idx

    return start_idx, end_idx, notes
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_backtest_windowing.py -q`
Expected: PASS (7 passed).

- [ ] **Step 5: Checkpoint**

Run: `python -m pytest tests/test_backtest_windowing.py -q`
Expected: all green. (No commit — not a git repo.)

---

### Task 2: Window the single-asset backtest (`run_strategy_backtest`)

**Files:**
- Modify: `backend/strategies/backtest.py` (function `run_strategy_backtest`, ~lines 6–183)
- Test: `tests/test_backtest_windowing.py` (append)

**Interfaces:**
- Consumes: `resolve_window` from Task 1; `data` dict may contain `data["window"] = {"start_date": ..., "end_date": ...}` (either value may be None; the whole `window` key may be absent → full history).
- Produces: `run_strategy_backtest(strategy, data)` return dict unchanged except it now (a) restricts trades/equity to the window and (b) adds a `"window"` block: `{"requested": {"start", "end"}, "effective": {"start", "end"}, "candles_total": int, "candles_in_window": int, "warmup_candles": int, "notes": list}`. Raises `ValueError("date window has no tradable candles after warm-up")` when `trade_start > end_idx`.

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_backtest_windowing.py`:

```python
import datetime as _dt
from backend.strategies.trend import TrendMomentumStrategy


def _synth_history(n=400, start_epoch=1_600_000_000, step=86_400):
    """Ascending-ish price series with epoch timestamps (daily)."""
    t = [start_epoch + i * step for i in range(n)]
    closes = [100.0 + i * 0.5 for i in range(n)]      # steady uptrend
    highs = [c + 2.0 for c in closes]
    lows = [c - 2.0 for c in closes]
    opens = [c - 0.25 for c in closes]
    vols = [10_000 + i for i in range(n)]
    return {"t": t, "o": opens, "h": highs, "l": lows, "c": closes, "v": vols}


def _epoch_to_date(ep):
    return _dt.datetime.utcfromtimestamp(ep).strftime("%Y-%m-%d")


def test_single_asset_window_block_and_equity_length():
    hist = _synth_history(n=400)
    # Window starts AFTER the 200-candle warm-up so start_idx == trade_start.
    start = _epoch_to_date(hist["t"][250])
    end = _epoch_to_date(hist["t"][349])
    data = {"symbol": "TEST", "history": hist,
            "window": {"start_date": start, "end_date": end}}

    res = TrendMomentumStrategy().backtest(data)

    assert "window" in res
    w = res["window"]
    assert w["effective"]["start"] == start
    assert w["effective"]["end"] == end
    assert w["candles_total"] == 400
    assert w["candles_in_window"] == 100          # indices 250..349 inclusive
    assert w["warmup_candles"] == 250
    # equity curve has one initial point + one per trading day
    assert len(res["equity_curve"]) == w["candles_in_window"] + 1


def test_single_asset_no_window_runs_full_history():
    hist = _synth_history(n=400)
    data = {"symbol": "TEST", "history": hist}  # no window key
    res = TrendMomentumStrategy().backtest(data)
    assert "window" in res
    assert res["window"]["warmup_candles"] == 200          # default warm-up
    assert res["window"]["candles_in_window"] == 400 - 200  # 200..399


def test_single_asset_empty_window_raises():
    hist = _synth_history(n=400)
    # Window entirely inside warm-up region -> no tradable candles.
    start = _epoch_to_date(hist["t"][10])
    end = _epoch_to_date(hist["t"][50])
    data = {"symbol": "TEST", "history": hist,
            "window": {"start_date": start, "end_date": end}}
    with pytest.raises(ValueError):
        TrendMomentumStrategy().backtest(data)
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_backtest_windowing.py -k single_asset -q`
Expected: FAIL — `KeyError: 'window'` (and equity-length/raise assertions fail).

- [ ] **Step 3: Implement windowing in `run_strategy_backtest`**

In `backend/strategies/backtest.py`, add the import at the top (after the existing imports):

```python
import datetime as _dt
from backend.strategies.window import resolve_window
```

Replace the head of `run_strategy_backtest` (the lines that compute `dates`, `closes`, ..., `n` and the `if n < 200:` early-return block) so it resolves the window. The current head is:

```python
def run_strategy_backtest(strategy, data: dict) -> dict:
    symbol = data.get("symbol", "Y").upper()
    history = data.get("history", {})

    dates = [datetime.datetime.fromtimestamp(ts).strftime('%Y-%m-%d') for ts in history.get("t", [])]
    closes = [safe_float(c) for c in history.get("c", [])]
    highs = [safe_float(h) for h in history.get("h", [])]
    lows = [safe_float(l) for l in history.get("l", [])]
    opens = [safe_float(o) for o in history.get("o", [])]

    n = len(closes)
    strategy_name = strategy.__class__.__name__.lower()

    # If the strategy is SAS (Pairs), we use the custom dual-leg spread backtest
    if "statisticalarbitrage" in strategy_name or "stat_arb" in strategy_name:
        return run_sas_backtest(strategy, symbol, data)

    if n < 200:
        return {
            "return": 0.0,
            "sharpe": 0.0,
            "max_drawdown": 0.0,
            "win_rate": 0.0,
            "trade_count": 0,
            "equity_curve": [100.0] * max(1, n)
        }
```

> NOTE: the existing file uses `datetime.datetime.fromtimestamp(...)`. Keep that import working — do NOT remove the module's existing `import datetime`. The new `import datetime as _dt` is only used by the date helper below; if `datetime` is already imported as a module, you may reuse it instead and skip `_dt`. Verify which import style the file uses before editing (the file begins with `import datetime`), and use that one consistently.

Replace it with:

```python
WARMUP_SINGLE = 200


def _window_dates(history: dict) -> list:
    """Build 'YYYY-MM-DD' strings from epoch 't' timestamps."""
    out = []
    for ts in history.get("t", []):
        try:
            out.append(datetime.datetime.utcfromtimestamp(float(ts)).strftime('%Y-%m-%d'))
        except (ValueError, TypeError, OSError):
            out.append("")
    return out


def run_strategy_backtest(strategy, data: dict) -> dict:
    symbol = data.get("symbol", "Y").upper()
    history = data.get("history", {})

    date_strings = _window_dates(history)
    closes = [safe_float(c) for c in history.get("c", [])]
    highs = [safe_float(h) for h in history.get("h", [])]
    lows = [safe_float(l) for l in history.get("l", [])]
    opens = [safe_float(o) for o in history.get("o", [])]

    n = len(closes)
    strategy_name = strategy.__class__.__name__.lower()

    # If the strategy is SAS (Pairs), we use the custom dual-leg spread backtest
    if "statisticalarbitrage" in strategy_name or "stat_arb" in strategy_name:
        return run_sas_backtest(strategy, symbol, data)

    if n < WARMUP_SINGLE:
        return {
            "return": 0.0,
            "sharpe": 0.0,
            "max_drawdown": 0.0,
            "win_rate": 0.0,
            "trade_count": 0,
            "equity_curve": [100.0] * max(1, n),
            "window": _window_block(date_strings, None, None, WARMUP_SINGLE, n, 0, -1),
        }

    window = data.get("window") or {}
    req_start = window.get("start_date")
    req_end = window.get("end_date")
    start_idx, end_idx, notes = resolve_window(date_strings, req_start, req_end)

    trade_start = max(WARMUP_SINGLE, start_idx)
    if trade_start > end_idx:
        raise ValueError("date window has no tradable candles after warm-up")
```

Add the `_window_block` helper near the top of the file (after the imports, before `run_strategy_backtest`):

```python
def _window_block(date_strings, req_start, req_end, trade_start, n, start_idx, end_idx):
    """Build the additive 'window' summary attached to backtest results."""
    eff_start = date_strings[trade_start] if 0 <= trade_start < n else None
    eff_end = date_strings[end_idx] if 0 <= end_idx < n else None
    candles_in_window = max(0, end_idx - trade_start + 1) if end_idx >= 0 else 0
    return {
        "requested": {"start": req_start, "end": req_end},
        "effective": {"start": eff_start, "end": eff_end},
        "candles_total": n,
        "candles_in_window": candles_in_window,
        "warmup_candles": trade_start,
        "notes": [],
    }
```

> The early-return path calls `_window_block(date_strings, None, None, WARMUP_SINGLE, n, 0, -1)`; with `end_idx = -1` it yields `candles_in_window = 0` and `effective` Nones — correct for the "not enough history" case.

Now change the trading loop bound. The current loop is:

```python
    # Loop over timeline starting at indicator warm-up (200 days)
    for t in range(200, n):
```

Replace with:

```python
    # Loop over the resolved window; indicators are computed over full history
    # above, so warm-up lookback is preserved.
    for t in range(trade_start, end_idx + 1):
```

Change the end-of-data force-close. The current code is:

```python
    # If position is still open at the end of backtest, close it out at last close
    if position_active:
        exec_price = closes[-1] * (1.0 - 0.0005) # exit slippage
        ...
        trade_ret = (exec_price - entry_price) / entry_price if entry_price > 0 else 0.0
        trades.append(trade_ret)
        equity_curve[-1] = cash
```

Replace the two `closes[-1]` / final references so the position closes at `end_idx`:

```python
    # If a position is still open at the window end, close it at end_idx close
    if position_active:
        exec_price = closes[end_idx] * (1.0 - 0.0005)  # exit slippage
        gross = shares * exec_price
        cost = gross * 0.002
        net_proceeds = gross - cost
        cash += net_proceeds
        shares = 0.0
        trade_ret = (exec_price - entry_price) / entry_price if entry_price > 0 else 0.0
        trades.append(trade_ret)
        equity_curve[-1] = cash
```

Finally, attach the window block to the returned dict. The current return is:

```python
    return {
        "return": round(total_return, 1),
        "sharpe": round(sharpe, 2),
        "max_drawdown": round(-max_dd, 1), # negative format
        "win_rate": round(win_rate, 1),
        "trade_count": len(trades),
        "equity_curve": normalized_equity
    }
```

Replace with:

```python
    win_block = _window_block(date_strings, req_start, req_end, trade_start, n, start_idx, end_idx)
    win_block["notes"] = notes
    return {
        "return": round(total_return, 1),
        "sharpe": round(sharpe, 2),
        "max_drawdown": round(-max_dd, 1),  # negative format
        "win_rate": round(win_rate, 1),
        "trade_count": len(trades),
        "equity_curve": normalized_equity,
        "window": win_block,
    }
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_backtest_windowing.py -k single_asset -q`
Expected: PASS (3 passed).

- [ ] **Step 5: Checkpoint — full suite still green**

Run: `python -m pytest -q`
Expected: all prior tests + new ones pass (no regressions; the no-window path is unchanged behavior plus an additive `window` key).

---

### Task 3: Window the SAS pairs backtest (`run_sas_backtest`)

**Files:**
- Modify: `backend/strategies/backtest.py` (function `run_sas_backtest`, ~lines 185–313)
- Test: `tests/test_backtest_windowing.py` (append)

**Interfaces:**
- Consumes: `resolve_window`, `_window_block` from Task 2; `partner["aligned_dates"]` (list of `YYYY-MM-DD`), `partner["spread"]`, `aligned_y`, `aligned_x`, `betas`, `alphas`.
- Produces: `run_sas_backtest(strategy, symbol, data)` return dict unchanged except trades/equity restricted to the window and a `"window"` block added. SAS warm-up = 60. Raises `ValueError` on empty tradable window.

- [ ] **Step 1: Write the failing test (helper-level, offline)**

SAS needs a DB partner, so a full backtest is not unit-testable offline. Test the SAS-relevant window math at the helper level (already covered by Task 1) plus a guard test that `run_sas_backtest`'s no-partner branch still returns the zeroed shape **with** a `window` key. Append to `tests/test_backtest_windowing.py`:

```python
from backend.strategies.backtest import run_sas_backtest
from backend.strategies.stat_arb import StatisticalArbitrageStrategy


def test_sas_no_partner_returns_window_block(monkeypatch):
    strat = StatisticalArbitrageStrategy()
    # Force "no partner found" without touching the DB / network.
    monkeypatch.setattr(strat, "find_best_partner", lambda *a, **k: None)
    data = {"symbol": "TEST", "details": {}, "history": {"t": [], "c": []},
            "window": {"start_date": None, "end_date": None}}
    res = run_sas_backtest(strat, "TEST", data)
    assert res["trade_count"] == 0
    assert "window" in res
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_backtest_windowing.py -k sas -q`
Expected: FAIL — `KeyError: 'window'` (no-partner branch lacks the key).

- [ ] **Step 3: Implement windowing in `run_sas_backtest`**

In `backend/strategies/backtest.py`, add a constant near `WARMUP_SINGLE`:

```python
WARMUP_SAS = 60
```

The no-partner early return currently is:

```python
    partner = strategy.find_best_partner(symbol, details, history)
    if not partner:
        return {
            "return": 0.0,
            "sharpe": 0.0,
            "max_drawdown": 0.0,
            "win_rate": 0.0,
            "trade_count": 0,
            "equity_curve": [100.0]
        }
```

Replace with (adds a window block):

```python
    partner = strategy.find_best_partner(symbol, details, history)
    if not partner:
        return {
            "return": 0.0,
            "sharpe": 0.0,
            "max_drawdown": 0.0,
            "win_rate": 0.0,
            "trade_count": 0,
            "equity_curve": [100.0],
            "window": _window_block([], None, None, WARMUP_SAS, 0, 0, -1),
        }
```

After the partner fields are unpacked (`dates_aligned = partner["aligned_dates"]` ... `spread = partner["spread"]`) and `n = len(dates_aligned)` is set, insert the window resolution:

```python
    window = data.get("window") or {}
    req_start = window.get("start_date")
    req_end = window.get("end_date")
    start_idx, end_idx, notes = resolve_window(dates_aligned, req_start, req_end)

    trade_start = max(WARMUP_SAS, start_idx)
    if trade_start > end_idx:
        raise ValueError("date window has no tradable candles after warm-up")
```

Change the loop bound. Current:

```python
    for t in range(60, n):
```

Replace with:

```python
    for t in range(trade_start, end_idx + 1):
```

Inside the loop, the end-of-data exit currently keys off `t == n - 1`:

```python
            if t == n - 1:
                exit_trade = True
```

Replace with the window end:

```python
            if t == end_idx:
                exit_trade = True
```

Finally, attach the window block to the SAS return. Current:

```python
    return {
        "return": round(total_return, 1),
        "sharpe": round(sharpe, 2),
        "max_drawdown": round(-max_dd, 1),
        "win_rate": round(win_rate, 1),
        "trade_count": len(trades),
        "equity_curve": normalized_equity
    }
```

Replace with:

```python
    win_block = _window_block(dates_aligned, req_start, req_end, trade_start, n, start_idx, end_idx)
    win_block["notes"] = notes
    return {
        "return": round(total_return, 1),
        "sharpe": round(sharpe, 2),
        "max_drawdown": round(-max_dd, 1),
        "win_rate": round(win_rate, 1),
        "trade_count": len(trades),
        "equity_curve": normalized_equity,
        "window": win_block,
    }
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_backtest_windowing.py -k sas -q`
Expected: PASS (1 passed).

- [ ] **Step 5: Checkpoint**

Run: `python -m pytest -q`
Expected: all green.

---

### Task 4: Wire dates into the API + cache key

**Files:**
- Modify: `backend/main.py` (`get_strategies_backtest`, `run_backtest`)
- Test: `tests/test_backtest_windowing.py` (append)

**Interfaces:**
- Consumes: windowed backtest from Tasks 2–3.
- Produces: `GET /api/strategies/backtest?symbol=&strategy=&start_date=&end_date=` and `POST /api/backtest?symbol=&strategy=&start_date=&end_date=` both accept optional dates; both build `data["window"]`; cache key = `strategy:{symbol}:{strategy}:{start or 'full'}:{end or 'full'}`; `ValueError` from an empty window → HTTP 400.

- [ ] **Step 1: Write the failing test (FastAPI TestClient, offline via monkeypatch)**

Append to `tests/test_backtest_windowing.py`:

```python
from fastapi.testclient import TestClient


def test_api_backtest_passes_window(monkeypatch):
    import backend.main as main

    captured = {}

    class FakeStrat:
        def backtest(self, data):
            captured["window"] = data.get("window")
            return {"return": 1.0, "sharpe": 0.1, "max_drawdown": -1.0,
                    "win_rate": 50.0, "trade_count": 1, "equity_curve": [100.0, 101.0],
                    "window": {"requested": {"start": data.get("window", {}).get("start_date"),
                                              "end": data.get("window", {}).get("end_date")}}}

    # Avoid network: stub the provider fetch and force the TMS strategy object.
    monkeypatch.setattr(main, "get_provider_chain",
                        lambda: type("C", (), {"fetch": lambda self, s: ({}, {}, {})})())
    monkeypatch.setattr(main, "TrendMomentumStrategy", lambda: FakeStrat())
    # Bypass cache so the call always reaches the strategy.
    main.get_cache_manager().clear_all()

    client = TestClient(main.app)
    r = client.get("/api/strategies/backtest",
                   params={"symbol": "TEST", "strategy": "TMS",
                           "start_date": "2024-01-01", "end_date": "2024-06-01"})
    assert r.status_code == 200
    assert captured["window"] == {"start_date": "2024-01-01", "end_date": "2024-06-01"}


def test_api_empty_window_returns_400(monkeypatch):
    import backend.main as main

    class RaisingStrat:
        def backtest(self, data):
            raise ValueError("date window has no tradable candles after warm-up")

    monkeypatch.setattr(main, "get_provider_chain",
                        lambda: type("C", (), {"fetch": lambda self, s: ({}, {}, {})})())
    monkeypatch.setattr(main, "TrendMomentumStrategy", lambda: RaisingStrat())
    main.get_cache_manager().clear_all()

    client = TestClient(main.app)
    r = client.get("/api/strategies/backtest",
                   params={"symbol": "TEST", "strategy": "TMS",
                           "start_date": "2024-01-01", "end_date": "2024-01-02"})
    assert r.status_code == 400
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_backtest_windowing.py -k api -q`
Expected: FAIL — `captured["window"]` is `None` (dates not threaded); 400 test may fail if `ValueError` isn't surfaced as 400.

- [ ] **Step 3: Update `get_strategies_backtest` and `run_backtest`**

In `backend/main.py`, the current `get_strategies_backtest` is:

```python
@app.get("/api/strategies/backtest")
def get_strategies_backtest(symbol: str, strategy: str):
    symbol = symbol.upper().strip()
    strategy = strategy.upper().strip()
    cache = get_cache_manager()
    cache_key = f"strategy:{symbol}:{strategy}"

    cached = cache.get(cache_key)
    if cached:
        return cached

    try:
        details, history, _ = get_provider_chain().fetch(symbol)
        data = {
            "symbol": symbol,
            "details": details,
            "history": history
        }
        if strategy in ["TMS", "TREND"]:
            strat = TrendMomentumStrategy()
        elif strategy in ["MRS", "MEAN_REVERSION"]:
            strat = MeanReversionStrategy()
        elif strategy in ["SAS", "STAT_ARB"]:
            strat = StatisticalArbitrageStrategy()
        else:
            raise HTTPException(status_code=400, detail=f"Unknown strategy code: {strategy}")

        result = strat.backtest(data)
        # Backtest results are stable for a given history; cache for 6 hours
        cache.set(cache_key, result, ttl_seconds=6 * 3600)
        return result
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))
```

Replace it with:

```python
@app.get("/api/strategies/backtest")
def get_strategies_backtest(symbol: str, strategy: str,
                            start_date: str = None, end_date: str = None):
    symbol = symbol.upper().strip()
    strategy = strategy.upper().strip()
    cache = get_cache_manager()
    cache_key = (
        f"strategy:{symbol}:{strategy}:"
        f"{start_date or 'full'}:{end_date or 'full'}"
    )

    cached = cache.get(cache_key)
    if cached:
        return cached

    try:
        details, history, _ = get_provider_chain().fetch(symbol)
        data = {
            "symbol": symbol,
            "details": details,
            "history": history,
            "window": {"start_date": start_date, "end_date": end_date},
        }
        if strategy in ["TMS", "TREND"]:
            strat = TrendMomentumStrategy()
        elif strategy in ["MRS", "MEAN_REVERSION"]:
            strat = MeanReversionStrategy()
        elif strategy in ["SAS", "STAT_ARB"]:
            strat = StatisticalArbitrageStrategy()
        else:
            raise HTTPException(status_code=400, detail=f"Unknown strategy code: {strategy}")

        result = strat.backtest(data)
        # Backtest results are stable for a given history+window; cache for 6 hours
        cache.set(cache_key, result, ttl_seconds=6 * 3600)
        return result
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))
```

The current POST endpoint is:

```python
@app.post("/api/backtest")
def run_backtest(symbol: str, strategy: str, start_date: str = None, end_date: str = None):
    """..."""
    return get_strategies_backtest(symbol, strategy)
```

Replace the delegation line so dates flow through:

```python
@app.post("/api/backtest")
def run_backtest(symbol: str, strategy: str, start_date: str = None, end_date: str = None):
    """
    Spec §11 endpoint: POST /api/backtest.

    Accepts symbol + strategy + optional [start_date, end_date]. The window is
    applied with indicator lookback preserved (trades/equity restricted to the
    window; indicators computed over full history). Delegates to the shared
    backtest logic (which also handles caching).
    """
    return get_strategies_backtest(symbol, strategy, start_date, end_date)
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_backtest_windowing.py -k api -q`
Expected: PASS (2 passed).

- [ ] **Step 5: Checkpoint — import + full suite**

Run: `python -c "from backend.main import app; print('routes', len(app.routes))"`
Expected: prints `routes 20` (no new routes added; dates are params on existing ones).

Run: `python -m pytest -q`
Expected: all green.

---

### Task 5: Final verification

**Files:** none (verification only).

- [ ] **Step 1: Full suite**

Run: `python -m pytest -q`
Expected: all tests pass (original 37 + the new windowing tests).

- [ ] **Step 2: App import sanity**

Run: `python -c "from backend.main import app; print('OK', len(app.routes), 'routes')"`
Expected: `OK 20 routes`.

- [ ] **Step 3: Manual smoke of window math (offline)**

Run:
```bash
python -c "
from backend.strategies.window import resolve_window
d=[f'2024-01-{x:02d}' for x in range(1,11)]
print(resolve_window(d,'2024-01-03','2024-01-07'))
print(resolve_window(d,None,None))
print(resolve_window(d,'2023-01-01','2030-01-01'))
"
```
Expected:
```
(2, 6, [])
(0, 9, [])
(0, 9, ['start_date before first available candle; clamped to start', 'end_date after last available candle; clamped to end'])
```

---

## Self-Review

**Spec coverage:**
- §5 `resolve_window` → Task 1 ✓
- §6.1 single-asset windowing (loop bound, equity start, force-close at `end_idx`, empty-window raise) → Task 2 ✓
- §6.2 SAS windowing (warm-up 60, full-history cointegration untouched, loop/exit bounds) → Task 3 ✓
- §7 additive `window` block + explicit field definitions → Tasks 2–3 (`_window_block`) ✓
- §8 cache key includes window → Task 4 ✓
- §9 API params on GET + POST → Task 4 ✓
- §10 error handling (clamp+warn via notes; empty window → 400) → Tasks 1, 2, 4 ✓
- §11 testing (resolve_window units, single-asset windowing, empty-window guard, SAS, regression) → Tasks 1–4 ✓
- §12 out-of-scope respected (no calendar/intraday/non-backtest changes) ✓

**Placeholder scan:** No TBD/TODO; every code step shows full code; commands have expected output. ✓

**Type consistency:** `resolve_window(date_strings, start_date, end_date) -> (start_idx, end_idx, notes)` used identically in Tasks 2–4. `_window_block(date_strings, req_start, req_end, trade_start, n, start_idx, end_idx)` signature matches all four call sites (Task 2 normal + early-return, Task 3 normal + no-partner). `WARMUP_SINGLE=200`, `WARMUP_SAS=60`. ✓

**Note on `_window_block` early-return calls:** both early returns pass `end_idx=-1` → `candles_in_window=0`, `effective` Nones — intentional and consistent.
