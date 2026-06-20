# Project: NEPSE Data Collector Real‑Time Simulation

## Architecture
- Module/package boundaries, data flow, shared interfaces:
  - **Backend API**: FastAPI application in `backend/main.py` serving `/api/stock/{symbol}` and the new `/api/stock/{symbol}/simulate` endpoint.
  - **Simulation Layer**: Core logic in `backend/realtime_sim.py` that computes random-walk price ticks based on base price and volatility.
  - **Scraper Layer**: `backend/providers/chain.py` coordinates fetches from `NepseAlphaProvider` and `TradingViewProvider` and falls back to persistent DB cache (`backend/db.py`) on network failure.
  - **Frontend UI**: Vanilla JavaScript dashboard in `frontend/app.js` with CSS glass‑morphism toggle switch and price polling updates.

## Milestones
| # | Name | Scope | Dependencies | Status |
|---|------|-------|-------------|--------|
| 1 | E2E & Unit Test Setup | Design E2E test plan, prepare testing infrastructure, and define test scenarios (Tiers 1-4) in `TEST_INFRA.md` | none | PLANNED |
| 2 | Robust Scraper Fallback | Implement and verify robust fallback logic in `backend/providers/chain.py` when live fetch fails | M1 | PLANNED |
| 3 | Backend Simulation Endpoint | Add `/api/stock/{symbol}/simulate` to `backend/main.py` using `realtime_sim.py` and support tests | M1 | PLANNED |
| 4 | Frontend Toggle and Polling | Implement glass-morphic switch in UI, connect it to local storage, start/stop polling on toggle | M3 | PLANNED |
| 5 | E2E Testing Verification | Pass all unit, integration, and E2E (Playwright) tests | M2, M3, M4 | PLANNED |
| 6 | Adversarial Hardening & Audit | Generate adversarial cases, run white-box coverage analysis, perform Forensic Audit | M5 | PLANNED |

## Interface Contracts
### `backend/main.py` ↔ `backend/realtime_sim.py`
- `simulate_tick(base_price: float, volatility: float, reason: str) -> Dict`
  - Returns simulated tick metadata: price, change, change_pct, reason, simulated status.
- `estimate_volatility(closes: List[float], lookback: int) -> float`
  - Computes historical daily volatility return fraction.

### Frontend ↔ Backend `/api/stock/{symbol}/simulate`
- **Method**: GET
- **Returns**: JSON object:
  - `simulated` (bool): True if price is simulated.
  - `price` (float): Simulated or live price.
  - `change_pct` (float): Live or simulated percentage change.
  - `reason` (string): Text detail on data provenance.
  - `poll_interval_seconds` (int): 7.

## Code Layout
- `backend/main.py` — API routes and endpoints
- `backend/realtime_sim.py` — Random walk simulation core logic
- `backend/providers/chain.py` — Data fetching chain with fallback
- `frontend/index.html` — Main dashboard layout
- `frontend/app.js` — Frontend state, event handlers, and polling logic
- `frontend/style.css` — Toggle switch styling (glass-morphism)
- `tests/` — Test suite containing unit, integration, and E2E checks
