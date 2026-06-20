# Original User Request

## Initial Request — 2026-06-19T10:22:24Z

# Teamwork Project Prompt — Draft

> Status: Step 2 — Defining project scope
> Goal: Craft prompt → get user approval → delegate to teamwork_preview

**Project description**: Enhance the NEPSE Data Collector application by adding a real‑time price simulation feature. This includes a new backend API endpoint that provides simulated price ticks when the market is closed or data is stale, and a sleek toggle switch in the UI that allows users to enable or disable the simulation, with automatic polling and UI updates.

**Working directory**: d:/nepse Data collector

## Requirements

### R1. Backend simulation endpoint
- Add `/api/stock/{symbol}/simulate` that returns a JSON payload containing:
  - `simulated` (bool) – true when a simulated tick is returned.
  - `price` (float) – the simulated or live price.
  - `change_pct` (float) – percent change (live data if available).
  - `reason` (string) – why the value is live or simulated.
  - `poll_interval_seconds` (int) – client‑side polling interval (7 s).
- Use `simulate_tick` and `estimate_volatility` from `backend.realtime_sim`.
- Return live data when the market is open and the source is fresh; otherwise return simulated data.

### R2. Frontend toggle and polling
- Add a modern glass‑morphism styled toggle switch (`.switch`) in the main dashboard header (`header-right`).
- When toggled **on**, start polling the new endpoint every 7 seconds and update the price display using the existing `updateSimulatedUIPrice` logic.
- When toggled **off**, stop the simulation polling and revert to the existing live‑price refresh (10 s interval).
- Persist the toggle state in `localStorage` so it survives page reloads.

### R3. Data‑scraper robustness
- Ensure the existing Nepse data scraper (providers.chain) correctly falls back to cached data when live fetch fails.
- Add unit tests covering the fallback path and the new simulation endpoint.

### R4. Verification
- All existing API tests must continue to pass.
- New tests for `/api/stock/{symbol}/simulate` must assert correct JSON shape and behavior for both live and stale scenarios.
- UI tests (e.g., using Playwright) must verify that the toggle appears, can be switched, and that price updates reflect simulated values when enabled.

## Acceptance Criteria
- **Endpoint**: Returns the described JSON payload; returns live data when market open and source is fresh, otherwise simulated data.
- **Toggle UI**: Visible, styled as a glass‑morphism switch, persists state, and correctly starts/stops polling.
- **Polling**: Occurs every 7 seconds while enabled; UI price updates without page reload.
- **Data scraper**: Falls back to cache without raising errors; unit tests verify this.
- **All tests**: Existing test suite passes; new tests for simulation pass.

---
*Next: when approved → delegate via `invoke_subagent` (see Delegation Protocol)*
