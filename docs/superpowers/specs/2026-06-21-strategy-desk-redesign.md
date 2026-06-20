# Strategy Engine Desk — Visual Redesign Spec
Date: 2026-06-21

## Goal
Make the Strategy Desk look and feel like a professional trading terminal (TradingView-style), not a generic web app.

## Layout (top → bottom)

### 1. Signal Strip (full width, 3 columns)
One card per strategy: TMS / MRS / SAS. Each card:
- Thick colored left border: green=BUY, red=SELL, gray=NEUTRAL (driven by live signal)
- Strategy name + code badge (small, top-left)
- Large signal word (BUY / SELL / NEUTRAL) — the visual hero of the card
- Confidence fill-bar (horizontal progress bar 0–100%) + percentage label
- One-line rationale text underneath
- Clickable (existing `strat-row` class + `data-strat` attribute preserved)

### 2. Command Row (two columns)
**Left column (1/3):** Consensus hero + backtester controls stacked vertically
- Consensus section: label "CONSENSUS", large rating badge (existing `#strat-consensus-rating`), agreement + score pair, footnote reason text
- Controls: Active Strategy dropdown (`#strat-backtest-select`) + Run Backtest button (`#run-strat-backtest-btn`)

**Right column (2/3):** KPI bar + equity chart stacked
- KPI bar: Return / Sharpe / Max Drawdown / Win Rate / Trades — horizontal strip of large numbers
- Equity curve chart (existing `#stratEquityChart` canvas) below KPI bar

### 3. Secondary sections (bottom, collapsed by default)
- Recommended Stocks: compact chip row, visible in empty state only
- Strategy Help: collapsible accordion (hidden by default, toggle to expand)

## Removed / demoted
- How-to guide bar: hidden by default, only shown for first-time users (step 1 state)
- Data quality banner: kept but inline, slim (1 line)

## IDs preserved (JS must not break)
All existing element IDs remain: `strat-consensus-rating`, `strat-agreement-val`, `strat-score-val`, `strat-consensus-reason`, `td-tms-signal/conf/reason`, `td-mrs-signal/conf/reason`, `td-sas-signal/conf/reason`, `strat-backtest-select`, `run-strat-backtest-btn`, `strat-bt-return/sharpe/drawdown/winrate`, `strat-trades-badge`, `strat-curve-subtitle`, `stratEquityChart`, `how-to-bar`, `how-step-1..5`, `strategy-empty-state`, `data-quality-banner`, `dq-message`.

## New elements (need JS update in loadStrategySignals)
- `#tms-conf-bar`, `#mrs-conf-bar`, `#sas-conf-bar` — `div` fill elements; set `style.width = "<pct>%"` alongside existing conf text update
- Signal card color class: add `signal-card--buy` / `signal-card--sell` / `signal-card--neutral` to each card based on signal value

## Files changed
- `frontend/index.html` — strategies-view section rewritten
- `frontend/style.css` — new `.signal-strip`, `.signal-card`, `.strat-command-row`, `.strat-kpi-bar` classes appended
- `frontend/app.js` — `loadStrategySignals` updated to set conf bar widths + signal color classes
