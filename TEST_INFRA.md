# NEPSE Data Collector Real‑Time Simulation — Testing Infrastructure Design

This document outlines the testing infrastructure, test plans, and verification procedures for the real‑time simulation features of the NEPSE Data Collector.

## 1. Features Under Test
The real‑time simulation upgrade covers the following five core features:

1. **Backend Simulation Endpoint (`/api/stock/{symbol}/simulate`)**
   - **Description**: Returns mock random-walk pricing when the market is closed or active provider fetch fails.
   - **Contract**: Method: `GET`, returns JSON: `{ "simulated": bool, "price": float, "change_pct": float, "reason": str, "poll_interval_seconds": 7 }`.

2. **Frontend Toggle (CSS Glass-morphism Switch)**
   - **Description**: A visual control in the UI that enables or disables real-time simulation mode.
   - **Contract**: Toggling switches the application between live data polling and simulated data polling.

3. **LocalStorage Persistence**
   - **Description**: The state of the simulation toggle (enabled/disabled) is stored in the browser's `localStorage`.
   - **Contract**: The state persists across page refreshes and browser sessions.

4. **Polling Intervals (7-Second Simulation Update)**
   - **Description**: When simulation mode is enabled, the frontend polls the backend simulate endpoint every 7 seconds.
   - **Contract**: Uses `setInterval` in JavaScript, clearing and restarting the timer as the toggle state changes.

5. **Data-Scraper Fallback**
   - **Description**: The provider chain fallback logic in `backend/providers/chain.py`.
   - **Contract**: If live providers fail, the scraper falls back to persistent DB cache (`test_cache.db` / `cache.db`) and flags the source/provenance as `stale` or `fallback`.

---

## 2. 4-Tier Test Case Design

To ensure complete coverage, robustness, and regression safety, the testing strategy is structured into a 4-tier hierarchy:

### Tier 1: Unit Tests
- **Focus**: Isolated testing of business logic, utility functions, and model computations without external IO dependencies.
- **Key Test Cases**:
  - `tests/test_api_simulate.py`:
    - Test that `realtime_sim.estimate_volatility` returns expected values with varying historic price lists.
    - Test that `realtime_sim.simulate_tick` correctly computes random-walk updates within bounds and returns correct fields.
  - `tests/test_scraper_fallback.py`:
    - Test that provider chain logic falls back to cached data when both live providers (NepseAlpha, TradingView) raise errors.
    - Test partial failures where one provider fails but cached data bridges the gap.

### Tier 2: Integration Tests
- **Focus**: Verifying interactions between multiple units or modules (e.g., API layer ↔ Database layer, Provider chain ↔ Cache managers).
- **Key Test Cases**:
  - Test `/api/stock/{symbol}/simulate` end-to-end backend integration.
  - Test database state updates and cache TTL handling under different provider fallback scenarios.

### Tier 3: System / API Tests
- **Focus**: Validation of API endpoint contracts, CORS behavior, request/response formats, and status reporting under simulated loads.
- **Key Test Cases**:
  - Ensure the API handles non-existent symbols gracefully and returns correct fallback responses.
  - Validate response headers, JSON schemas, and query parameter behaviors.

### Tier 4: End-to-End (E2E) Tests
- **Focus**: Simulating real user flows on the browser frontend using Playwright.
- **Key Test Cases**:
  - `tests/e2e/test_dashboard_simulation.py`:
    - Toggle State persistence: Toggle the simulation switch, verify `localStorage` changes, refresh, and verify the toggle state remains.
    - Polling triggers: Verify polling activates and triggers api requests every 7 seconds in simulation mode.
    - API Interaction: Verify the frontend correctly calls `/api/stock/{symbol}/simulate` when toggled on, and falls back to live endpoint `/api/stock/{symbol}` when toggled off.

---

## 3. Test Runner Details

- **Test Runner**: `pytest`
- **E2E Tooling**: `playwright` (python bindings via `pytest-playwright` / `playwright`)
- **Server Orchestration**: A session-scoped pytest fixture `server_url` in `tests/conftest.py` launches a background uvicorn thread to serve the FastAPI app for the duration of the test run, tearing it down automatically afterwards.

### Running Tests
To run all tests, set the `PYTHONPATH` environment variable and run:
```powershell
# Run all unit and integration tests
python -m pytest

# Run only E2E tests
python -m pytest tests/e2e/test_dashboard_simulation.py
```

---

## 4. Directory Layout

The project files and test directories are structured as follows:

```
nepse Data collector/
│
├── backend/
│   ├── main.py                     # FastAPI application & API endpoints
│   ├── realtime_sim.py             # Random walk simulation core logic
│   ├── db.py                       # DB caching functions
│   └── providers/
│       ├── chain.py                # Data provider chain & fallback logic
│       ├── nepsealpha.py           # NepseAlpha API provider
│       └── tradingview.py          # TradingView API provider
│
├── frontend/
│   ├── index.html                  # Dashboard HTML UI
│   ├── app.js                      # UI state and polling logic
│   └── style.css                   # Glass-morphic toggle styling
│
├── tests/
│   ├── conftest.py                 # Pytest configuration and server fixtures
│   ├── test_api_simulate.py        # Unit tests for backend simulation endpoint
│   ├── test_scraper_fallback.py    # Unit tests for chain.py scraper fallback
│   └── e2e/
│       └── test_dashboard_simulation.py  # E2E Playwright tests
```
