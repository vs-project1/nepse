# NEPSE Quant Terminal Architecture Upgrade Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-step. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Upgrade the NEPSE quant dashboard codebase with a database storage engine, provider abstraction layer, advanced technical indicators (ATR, Bollinger Bands), and smooth sigmoid scoring.

**Architecture:** A SQLite database replaces file caching. An abstract `IDataProvider` class defines data-fetching operations, and a chaining provider coordinates downloads and fallbacks. The math engine calculates ATR and Bollinger Bands and combines trend, momentum, and value scores using sigmoid weights. The UI displays price charts with Bollinger Bands and a valuation slider.

**Tech Stack:** Python 3.10+, FastAPI, SQLite3, Requests, Chart.js, Vanilla CSS, HTML5.

## Global Constraints
- Do not add heavy external database servers (use SQLite3 standard library).
- Do not use emojis for UI elements.
- Keep file sizes small and focused.
- Ensure all tests pass.

---

### Task 1: SQLite Cache Setup

**Files:**
- Create: `backend/db.py`
- Test: `tests/test_db.py`

**Interfaces:**
- Consumes: None
- Produces: 
  - `init_db()`
  - `get_cached_stock(symbol: str) -> dict`
  - `save_cached_stock(symbol: str, details: dict, history: dict, is_market_open: bool)`

- [ ] **Step 1: Write DB setup test**
  
  Create file `tests/test_db.py` containing:
  ```python
  import os
  from backend.db import init_db, get_cached_stock, save_cached_stock

  def test_sqlite_db_cache():
      if os.path.exists("cache.db"):
          os.remove("cache.db")
      init_db()
      
      # Try fetching non-existent
      assert get_cached_stock("TEST") is None
      
      # Save dummy record
      dummy_details = {"name": "Test Company", "props": {}}
      dummy_history = {"s": "ok", "c": [100.0, 101.0]}
      save_cached_stock("TEST", dummy_details, dummy_history, False)
      
      # Fetch back and assert
      cached = get_cached_stock("TEST")
      assert cached is not None
      assert cached["details"]["name"] == "Test Company"
      assert cached["history"]["c"] == [100.0, 101.0]
  ```

- [ ] **Step 2: Run test to verify it fails**
  
  Run: `python -m pytest tests/test_db.py`
  Expected: FAIL (No module named 'backend.db')

- [ ] **Step 3: Implement database functions**
  
  Create file `backend/db.py` containing:
  ```python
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
  ```

- [ ] **Step 4: Run test to verify it passes**
  
  Run: `python -m pytest tests/test_db.py`
  Expected: PASS

- [ ] **Step 5: Commit**
  
  ```bash
  git add backend/db.py tests/test_db.py
  git commit -m "feat: implement SQLite database cache layer replacing file storage"
  ```

---

### Task 2: Provider Abstraction and Fallback Chain

**Files:**
- Create: `backend/providers/base.py`
- Create: `backend/providers/nepsealpha.py`
- Create: `backend/providers/tradingview.py`
- Create: `backend/providers/chain.py`
- Test: `tests/test_providers.py`

**Interfaces:**
- Consumes: `backend/db.py`
- Produces: `ProviderChain().fetch(symbol: str) -> tuple[dict, dict]` (Returns details and history, utilizing fallbacks)

- [ ] **Step 1: Write providers test**
  
  Create file `tests/test_providers.py` containing:
  ```python
  import pytest
  from backend.providers.chain import get_provider_chain
  from backend.db import init_db

  def test_provider_chain():
      init_db()
      details, history = get_provider_chain().fetch("NIFRA")
      assert details is not None
      assert history is not None
      assert details["props"]["symbol"] == "NIFRA"
      assert "c" in history
  ```

- [ ] **Step 2: Run test to verify it fails**
  
  Run: `python -m pytest tests/test_providers.py`
  Expected: FAIL (No module named 'backend.providers')

- [ ] **Step 3: Implement IDataProvider base class**
  
  Create file `backend/providers/base.py` containing:
  ```python
  from abc import ABC, abstractmethod

  class IDataProvider(ABC):
      @abstractmethod
      def fetch_details(self, symbol: str) -> dict:
          pass

      @abstractmethod
      def fetch_history(self, symbol: str) -> dict:
          pass
  ```

- [ ] **Step 4: Implement NepseAlpha details provider**
  
  Create file `backend/providers/nepsealpha.py` containing:
  ```python
  import urllib.request
  import json
  import re
  import html as html_lib
  from backend.providers.base import IDataProvider

  class NepseAlphaProvider(IDataProvider):
      def get_version_hash(self, symbol: str) -> str:
          url = f"https://nepsealpha.com/stocks/{symbol}/info"
          req = urllib.request.Request(
              url,
              headers={'User-Agent': 'Mozilla/5.0'}
          )
          try:
              with urllib.request.urlopen(req, timeout=6) as response:
                  html_content = response.read().decode('utf-8', errors='ignore')
              match = re.search(r'data-page="([^"]+)"', html_content)
              if match:
                  data = json.loads(html_lib.unescape(match.group(1)))
                  return data.get("version")
          except Exception:
              return None
          return None

      def fetch_details(self, symbol: str) -> dict:
          version_hash = self.get_version_hash(symbol)
          if not version_hash:
              raise RuntimeError("Failed to resolve asset version hash.")
              
          url = f"https://nepsealpha.com/stocks/{symbol}/info"
          req = urllib.request.Request(
              url,
              headers={
                  'User-Agent': 'Mozilla/5.0',
                  'X-Inertia': 'true',
                  'X-Inertia-Version': version_hash,
                  'X-Requested-With': 'XMLHttpRequest',
                  'Accept': 'application/json'
              }
          )
          with urllib.request.urlopen(req, timeout=6) as response:
              return json.loads(response.read().decode('utf-8'))

      def fetch_history(self, symbol: str) -> dict:
          # NepseAlpha details response contains partial growth but not long history OHLC.
          # Return None so chain falls back to TradingView for history.
          return None
  ```

- [ ] **Step 5: Implement TradingView history provider**
  
  Create file `backend/providers/tradingview.py` containing:
  ```python
  import urllib.request
  import json
  import time
  from backend.providers.base import IDataProvider

  class TradingViewProvider(IDataProvider):
      def fetch_details(self, symbol: str) -> dict:
          # TradingView endpoint does not provide company fundamental details.
          return None

      def fetch_history(self, symbol: str) -> dict:
          to_time = int(time.time())
          from_time = to_time - (730 * 24 * 3600)  # 2 years
          url = f"https://nepsealpha.com/trading/1/history?symbol={symbol}&resolution=1D&from={from_time}&to={to_time}"
          req = urllib.request.Request(
              url,
              headers={'User-Agent': 'Mozilla/5.0'}
          )
          with urllib.request.urlopen(req, timeout=6) as response:
              data = json.loads(response.read().decode('utf-8'))
              if data.get("s") != "ok":
                  raise ValueError(f"TradingView returned status: {data.get('s')}")
              return data
  ```

- [ ] **Step 6: Implement Provider Chaining and Cache integration**
  
  Create file `backend/providers/chain.py` containing:
  ```python
  import time
  from backend.providers.nepsealpha import NepseAlphaProvider
  from backend.providers.tradingview import TradingViewProvider
  from backend.db import get_cached_stock, save_cached_stock

  class ProviderChain:
      def __init__(self):
          self.details_provider = NepseAlphaProvider()
          self.history_provider = TradingViewProvider()

      def fetch(self, symbol: str) -> tuple[dict, dict]:
          symbol = symbol.upper().strip()
          cached = get_cached_stock(symbol)
          
          if cached:
              # Cache TTL: 30 seconds if market open, 12 hours (43200s) if closed
              ttl = 30 if cached["is_market_open"] else 43200
              if int(time.time()) - cached["last_updated"] < ttl:
                  return cached["details"], cached["history"]
                  
          # Live fetch with fallbacks
          details = None
          history = None
          
          # 1. Fetch Details (NepseAlpha)
          try:
              details = self.details_provider.fetch_details(symbol)
          except Exception as e:
              print(f"NepseAlpha details fetch failed: {e}")
              if cached:
                  details = cached["details"]
                  
          # 2. Fetch History (TradingView)
          try:
              history = self.history_provider.fetch_history(symbol)
          except Exception as e:
              print(f"TradingView history fetch failed: {e}")
              if cached:
                  history = cached["history"]
                  
          if not details or not history:
              # Last resort: if both fail and we have nothing, raise error.
              # If we have partial cached data, return it
              if cached and (cached["details"] or cached["history"]):
                  return cached["details"], cached["history"]
              raise RuntimeError(f"Failed to load details or history for {symbol}")
              
          # Save to DB cache
          is_market_open = details.get("props", {}).get("isMarketOpen", False)
          save_cached_stock(symbol, details, history, is_market_open)
          
          return details, history

  _chain_instance = None

  def get_provider_chain() -> ProviderChain:
      global _chain_instance
      if _chain_instance is None:
          _chain_instance = ProviderChain()
      return _chain_instance
  ```

- [ ] **Step 7: Run test to verify it passes**
  
  Run: `python -m pytest tests/test_providers.py`
  Expected: PASS

- [ ] **Step 8: Commit**
  
  ```bash
  git add backend/providers/ tests/test_providers.py
  git commit -m "feat: implement data providers with resilient fallback chaining"
  ```

---

### Task 3: Volatility, Volume Filter, and Sigmoid Score Calculations

**Files:**
- Modify: `backend/quant.py`
- Test: `tests/test_quant.py`

- [ ] **Step 1: Write indicator boundary tests**
  
  Add to `tests/test_quant.py` assertions validating:
  *   RSI values reside between `[0, 100]`.
  *   SMA 200 outputs `None` if list size is less than 200.
  *   ATR value calculation accuracy.
  *   Bollinger Bands upper/lower boundaries check.
  *   Overall composite score boundaries check (`[-100, 100]` or `[0, 100]`).

- [ ] **Step 2: Implement ATR, Bollinger Bands, Volume Filter, and Sigmoid composite score**
  
  Modify `backend/quant.py` to calculate:
  *   **ATR (14):** Average True Range.
  *   **Bollinger Bands (20, 2):** SMA 20 +/- 2 * standard deviations.
  *   **Volume Confirmation Filter:** Average volume of last 10 days vs last 30 days. If current break-out has volume < 30-day average volume, signal a warning.
  *   **Sigmoid Aggregator:** Calculate Trend Score, Momentum Score, and Value Score. Combine them into a single score utilizing a math sigmoid function.

  Update the calculation logic in `backend/quant.py`:
  ```python
  import math
  import datetime
  from backend.providers.chain import get_provider_chain

  def compute_sma(prices: list, period: int) -> list:
      if len(prices) < period:
          return [None] * len(prices)
      sma = []
      for i in range(len(prices)):
          if i < period - 1:
              sma.append(None)
          else:
              sma.append(round(sum(prices[i - period + 1 : i + 1]) / period, 2))
      return sma

  def compute_rsi(prices: list, period: int = 14) -> list:
      if len(prices) < period + 1:
          return [None] * len(prices)
      rsi = [None] * len(prices)
      gains, losses = [], []
      for i in range(1, len(prices)):
          change = prices[i] - prices[i - 1]
          gains.append(max(0, change))
          losses.append(max(0, -change))
      avg_gain = sum(gains[:period]) / period
      avg_loss = sum(losses[:period]) / period
      if avg_loss == 0:
          rsi[period] = 100.0
      else:
          rs = avg_gain / avg_loss
          rsi[period] = round(100.0 - (100.0 / (1.0 + rs)), 2)
      for i in range(period + 1, len(prices)):
          gain = gains[i - 1]
          loss = losses[i - 1]
          avg_gain = (avg_gain * (period - 1) + gain) / period
          avg_loss = (avg_loss * (period - 1) + loss) / period
          if avg_loss == 0:
              rsi[i] = 100.0
          else:
              rs = avg_gain / avg_loss
              rsi[i] = round(100.0 - (100.0 / (1.0 + rs)), 2)
      return rsi

  def compute_bollinger_bands(prices: list, period: int = 20, num_std: float = 2.0) -> tuple:
      if len(prices) < period:
          return [None]*len(prices), [None]*len(prices), [None]*len(prices)
      mid = compute_sma(prices, period)
      upper, lower = [], []
      for i in range(len(prices)):
          if i < period - 1:
              upper.append(None)
              lower.append(None)
          else:
              window = prices[i - period + 1 : i + 1]
              mean = mid[i]
              variance = sum((x - mean) ** 2 for x in window) / period
              std_dev = math.sqrt(variance)
              upper.append(round(mean + (num_std * std_dev), 2))
              lower.append(round(mean - (num_std * std_dev), 2))
      return upper, mid, lower

  def compute_atr(highs: list, lows: list, closes: list, period: int = 14) -> list:
      if len(closes) < period + 1:
          return [None] * len(closes)
      tr = [0.0]
      for i in range(1, len(closes)):
          h_l = highs[i] - lows[i]
          h_pc = abs(highs[i] - closes[i - 1])
          l_pc = abs(lows[i] - closes[i - 1])
          tr.append(max(h_l, h_pc, l_pc))
      atr = [None] * len(closes)
      atr[period] = round(sum(tr[1:period+1]) / period, 2)
      for i in range(period + 1, len(closes)):
          atr[i] = round((atr[i - 1] * (period - 1) + tr[i]) / period, 2)
      return atr

  def sigmoid(x: float) -> float:
      try:
          return 1 / (1 + math.exp(-x))
      except OverflowError:
          return 0.0 if x < 0 else 1.0

  def get_quant_analysis(symbol: str) -> dict:
      details, history = get_provider_chain().fetch(symbol)
      
      timestamps = history.get("t", [])
      highs = [float(h) for h in history.get("h", [])]
      lows = [float(l) for l in history.get("l", [])]
      closes = [float(c) for c in history.get("c", [])]
      volumes = [float(v) for v in history.get("v", [])]
      
      if not closes or len(closes) < 14:
          raise ValueError(f"Insufficient history for symbol {symbol}")
          
      dates = [datetime.datetime.fromtimestamp(ts).strftime('%Y-%m-%d') for ts in timestamps]
      
      # 1. Volatility and Ranges
      sma20 = compute_sma(closes, 20)
      sma50 = compute_sma(closes, 50)
      sma200 = compute_sma(closes, 200)
      rsi14 = compute_rsi(closes, 14)
      upper_bb, mid_bb, lower_bb = compute_bollinger_bands(closes, 20, 2.0)
      atr14 = compute_atr(highs, lows, closes, 14)
      
      # 2. Volume Confirmation
      current_vol = volumes[-1]
      avg_vol_10 = sum(volumes[-10:]) / 10 if len(volumes) >= 10 else current_vol
      avg_vol_30 = sum(volumes[-30:]) / 30 if len(volumes) >= 30 else current_vol
      volume_confirmed = current_vol > avg_vol_30
      
      # 3. Composite Scores (Trend, Momentum, Value)
      current_price = closes[-1]
      
      # Trend Score [-3, 3]
      trend_score = 0
      if sma50[-1] and current_price > sma50[-1]: trend_score += 1.0
      if sma200[-1] and current_price > sma200[-1]: trend_score += 1.0
      if sma50[-1] and sma200[-1] and sma50[-1] > sma200[-1]: trend_score += 1.0
      if sma50[-1] and current_price < sma50[-1]: trend_score -= 1.0
      if sma200[-1] and current_price < sma200[-1]: trend_score -= 1.0
      if sma50[-1] and sma200[-1] and sma50[-1] < sma200[-1]: trend_score -= 1.0
      
      # Momentum Score [-3, 3]
      momentum_score = 0
      curr_rsi = rsi14[-1] if rsi14[-1] is not None else 50.0
      if curr_rsi < 30: momentum_score += 2.0 # Oversold bounce
      elif curr_rsi > 70: momentum_score -= 2.0 # Overbought pull-back
      elif 50 < curr_rsi < 70: momentum_score += 1.0
      elif 30 < curr_rsi < 50: momentum_score -= 1.0
      
      # Volume weight to momentum
      if volume_confirmed:
          momentum_score *= 1.2
          
      # Value Score [-3, 3]
      value_score = 0.0
      eps = float(details.get("props", {}).get("masterData", {}).get("eps") or 0)
      bvps = float(details.get("props", {}).get("masterData", {}).get("book_value") or 0)
      if eps > 0 and bvps > 0:
          graham_num = math.sqrt(22.5 * eps * bvps)
          dev = (graham_num - current_price) / graham_num
          value_score = max(-3.0, min(3.0, dev * 6.0)) # Maps 50% discount to +3.0 score
          
      # Weighted sigmoid rating
      w_trend, w_mom, w_val = 0.4, 0.3, 0.3
      combined_input = (w_trend * trend_score) + (w_mom * momentum_score) + (w_val * value_score)
      sigmoid_score = sigmoid(combined_input) # range [0, 1]
      
      overall_pct = round(sigmoid_score * 100, 1)
      if overall_pct >= 65:
          rating = "BUY"
          color = "var(--color-up)"
      elif overall_pct <= 35:
          rating = "SELL"
          color = "var(--color-down)"
      else:
          rating = "NEUTRAL"
          color = "var(--text-secondary)"
          
      return {
          "dates": dates,
          "prices": closes,
          "sma20": sma20,
          "sma50": sma50,
          "sma200": sma200,
          "bb_upper": upper_bb,
          "bb_middle": mid_bb,
          "bb_lower": lower_bb,
          "atr": atr14,
          "signals": {
              "rsi": curr_rsi,
              "rsi_signal": "Oversold" if curr_rsi <= 30 else ("Overbought" if curr_rsi >= 70 else "Neutral"),
              "atr": atr14[-1] if atr14[-1] is not None else 0.0,
              "bb_upper": upper_bb[-1] if upper_bb[-1] is not None else current_price,
              "bb_lower": lower_bb[-1] if lower_bb[-1] is not None else current_price,
              "volume_confirmed": volume_confirmed,
              "avg_vol_30": round(avg_vol_30, 0),
              "trend_score": round(trend_score, 2),
              "momentum_score": round(momentum_score, 2),
              "value_score": round(value_score, 2),
              "overall_score_pct": overall_pct,
              "overall_rating": rating,
              "rating_color": color
          }
      }
  ```

- [ ] **Step 3: Run test to verify it passes**
  
  Run: `python -m pytest tests/test_quant.py`
  Expected: PASS

- [ ] **Step 4: Commit**
  
  ```bash
  git add backend/quant.py tests/test_quant.py
  git commit -m "feat: implement Bollinger Bands, ATR, volume filters, and composite sigmoid scores"
  ```

---

### Task 4: API Endpoint and Valuation Range Updates

**Files:**
- Modify: `backend/main.py`
- Test: `tests/test_api.py`

- [ ] **Step 1: Write integration tests**
  
  Add to `tests/test_api.py` assertions verifying:
  *   DCF fair value output is omitted or zero if EPS is negative.
  *   History endpoints return correct list structures (`prices`, `bb_upper`, `atr`).

- [ ] **Step 2: Update endpoints in main.py**
  
  Update `get_stock_details` in `backend/main.py` to:
  *   Get details and history from the new `ProviderChain` instead of direct files.
  *   Add a conservative Graham Value calculation.
  *   Separate Graham and DCF valuations, returning them as a range bounds in the payload:
      `"valuation_range": {"floor": graham_val, "ceiling": dcf_val}`
  *   Include daily price stats for range comparisons.

- [ ] **Step 3: Run test to verify it passes**
  
  Run: `python -m pytest tests/test_api.py`
  Expected: PASS

- [ ] **Step 4: Commit**
  
  ```bash
  git add backend/main.py tests/test_api.py
  git commit -m "feat: upgrade server endpoints with SQLite caching, provider chaining, and valuation ranges"
  ```

---

### Task 5: Frontend Interface Upgrades (Visual BBands & Valuation Range Slider)

**Files:**
- Modify: `frontend/index.html`
- Modify: `frontend/style.css`
- Modify: `frontend/app.js`

- [ ] **Step 1: Update frontend layout structure**
  
  Modify `frontend/index.html` to:
  *   Replace single Graham/DCF cards with a unified "Fair Value Range" widget containing a visual slider track displaying current price relative to the Graham Floor and DCF Ceiling.
  *   Add Volatility (ATR) and Volume Confirmation stats into the Technical Signals panel.

- [ ] **Step 2: Add styles for slider and indicators**
  
  Modify `frontend/style.css` to add styling classes for:
  *   Valuation range tracks, indicator pins, and slider nodes.
  *   Volatility gauges and volume metrics text styling.

- [ ] **Step 3: Update chart drawing and debounced switches**
  
  Modify `frontend/app.js` to:
  *   Add a local in-memory LRU cache storing last 10 stock queries.
  *   Debounce symbol switches (300ms delay) to prevent spamming API requests.
  *   Render **Bollinger Bands** (Upper, Middle, Lower) in the price chart using semi-transparent background shading to represent the volatility channel.
  *   Populate the Valuation Range slider and Technical Signals (ATR, Volume verification).

- [ ] **Step 4: Manual validation**
  
  Start uvicorn, open the browser, and verify:
  *   Searching multiple stocks updates indicators and charts without layout shifts.
  *   Range valuations slider adjusts positions depending on the stock.
  *   Bollinger Bands fill coordinates display correctly.
