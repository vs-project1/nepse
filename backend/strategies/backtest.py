import numpy as np
import random
import datetime
from backend.strategies.base import safe_float, compute_sma, compute_rsi, compute_bollinger_bands, compute_atr, compute_rolling_zscore
from backend.strategies.window import resolve_window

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

    # Calculate indicators beforehand (standardized lookback)
    sma20 = compute_sma(closes, 20)
    sma50 = compute_sma(closes, 50)
    sma200 = compute_sma(closes, 200)
    rsi14 = compute_rsi(closes, 14)
    bb_upper, _, bb_lower = compute_bollinger_bands(closes, 20, 2.0)
    zscores = compute_rolling_zscore(closes, 20)
    atr14 = compute_atr(highs, lows, closes, 14)
    
    # Portfolio simulation parameters
    cash = 100000.0
    shares = 0.0
    initial_equity = 100000.0
    equity_curve = [initial_equity]
    
    trades = []
    position_active = False
    entry_idx = 0
    entry_price = 0.0
    position_scale = 1.0
    
    # Loop over the resolved window; indicators are computed over full history
    # above, so warm-up lookback is preserved.
    for t in range(trade_start, end_idx + 1):
        # 1. Volatility Position Sizing (t-1 volatility)
        atr_t1 = atr14[t-1]
        price_t1 = closes[t-1]
        vol_ratio = atr_t1 / price_t1 if price_t1 > 0 and atr_t1 is not None else 0.02
        # Size is proportional to 1 / volatility (normalized against base 2.5% volatility)
        position_scale = min(1.0, 0.025 / vol_ratio) if vol_ratio > 0 else 1.0
        
        # 2. Evaluate t-1 signals to execute at day t Open
        signal = "NEUTRAL"
        
        if "trend" in strategy_name:
            s20 = sma20[t-1]
            s50 = sma50[t-1]
            s200 = sma200[t-1]
            rsi = rsi14[t-1]
            if s20 is not None and s50 is not None and s200 is not None and rsi is not None:
                if s20 > s50 > s200 and rsi > 55:
                    signal = "BUY"
                elif s20 < s50 < s200 and rsi < 45:
                    signal = "SELL"
                    
        elif "meanreversion" in strategy_name or "mean_reversion" in strategy_name:
            p_t1 = closes[t-1]
            upper = bb_upper[t-1]
            lower = bb_lower[t-1]
            z = zscores[t-1]
            if upper is not None and lower is not None:
                if p_t1 <= lower and z <= -2.0:
                    signal = "BUY"
                elif p_t1 >= upper and z >= 2.0:
                    signal = "SELL"
                    
        # 3. Simulate executions at day t Open price with 0.05% slippage and 0.2% fee per transaction (0.4% roundtrip)
        open_t = opens[t] if opens[t] > 0 else closes[t]
        
        if signal == "BUY" and not position_active:
            # Enter Long
            # Apply upward slippage (buying)
            slippage = 0.0005
            exec_price = open_t * (1.0 + slippage)
            
            # Position sizing cash allocation
            trade_capital = cash * position_scale
            # Deduct entry transaction cost (0.2%)
            cost = trade_capital * 0.002
            alloc = trade_capital - cost
            
            shares = alloc / exec_price if exec_price > 0 else 0.0
            cash -= trade_capital
            
            entry_price = exec_price
            entry_idx = t
            position_active = True
            
        elif signal == "SELL" and position_active:
            # Exit Long
            # Apply downward slippage (selling)
            slippage = 0.0005
            exec_price = open_t * (1.0 - slippage)
            
            gross = shares * exec_price
            # Deduct exit transaction cost (0.2%)
            cost = gross * 0.002
            net_proceeds = gross - cost
            
            cash += net_proceeds
            shares = 0.0
            
            trade_ret = (exec_price - entry_price) / entry_price if entry_price > 0 else 0.0
            trades.append(trade_ret)
            
            position_active = False
            
        # Calculate current end-of-day equity
        current_price = closes[t]
        current_position_val = shares * current_price
        total_equity = cash + current_position_val
        equity_curve.append(total_equity)
        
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
        
    # Calculate performance metrics
    total_return = ((equity_curve[-1] - initial_equity) / initial_equity) * 100.0
    
    # Daily returns for Sharpe
    eq_arr = np.array(equity_curve)
    eq_returns = np.diff(eq_arr) / eq_arr[:-1]
    sharpe = 0.0
    if len(eq_returns) > 0 and np.std(eq_returns) > 0:
        sharpe = (np.mean(eq_returns) / np.std(eq_returns)) * np.sqrt(250)
        
    # Max Drawdown
    peak = equity_curve[0]
    max_dd = 0.0
    for eq in equity_curve:
        if eq > peak:
            peak = eq
        dd = (peak - eq) / peak * 100.0
        if dd > max_dd:
            max_dd = dd
            
    # Win rate
    win_rate = 0.0
    if trades:
        wins = sum(1 for tr in trades if tr > 0)
        win_rate = (wins / len(trades)) * 100.0
        
    # Normalize equity curve coordinates to percentage [100.0 base]
    normalized_equity = [round((eq / initial_equity) * 100.0, 2) for eq in equity_curve]
    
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

WARMUP_SAS = 60


def run_sas_backtest(strategy, symbol: str, data: dict) -> dict:
    details = data.get("details", {})
    history = data.get("history", {})
    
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
        
    dates_aligned = partner["aligned_dates"]
    y_aligned = partner["aligned_y"]
    x_aligned = partner["aligned_x"]
    betas = partner["betas"]
    alphas = partner["alphas"]
    spread = partner["spread"]
    
    n = len(dates_aligned)
    zscores = compute_rolling_zscore(spread, period=60)
    
    window = data.get("window") or {}
    req_start = window.get("start_date")
    req_end = window.get("end_date")
    start_idx, end_idx, notes = resolve_window(dates_aligned, req_start, req_end)

    trade_start = max(WARMUP_SAS, start_idx)
    if trade_start > end_idx:
        raise ValueError("date window has no tradable candles after warm-up")

    # Portfolio simulation parameters
    cash = 100000.0
    initial_equity = 100000.0
    equity_curve = [initial_equity]
    
    position = 0 # 0: flat, 1: long spread (buy Y, sell X), -1: short spread (sell Y, buy X)
    entry_idx = 0
    trades = []
    
    # Precompute ATR for Y for position sizing
    # To keep things simple and unified, we use NIFRA (Y) volatility
    atr_y = compute_atr(y_aligned, y_aligned, y_aligned, 14) # fallback approximate
    
    for t in range(trade_start, end_idx + 1):
        # Position sizing based on volatility at t-1
        vol = (atr_y[t-1] / y_aligned[t-1]) if t > 0 and atr_y[t-1] else 0.02
        position_scale = min(1.0, 0.025 / vol) if vol > 0 else 1.0
        
        # Evaluate t-1 signals to execute at day t Open/Close
        z = zscores[t-1]
        y_p = y_aligned[t]
        x_p = x_aligned[t]
        
        if position != 0:
            y_entry = y_aligned[entry_idx]
            x_entry = x_aligned[entry_idx]
            beta_entry = betas[entry_idx]
            
            capital = y_entry + abs(beta_entry) * x_entry
            cost_friction = 0.002 * capital # 0.2% cost on entry
            
            if position == 1:
                pnl = (y_p - y_entry) - beta_entry * (x_p - x_entry)
            else:
                pnl = -(y_p - y_entry) + beta_entry * (x_p - x_entry)
                
            # Add slippage friction (0.05% on execution)
            slippage_cost = 0.0005 * (y_entry + abs(beta_entry)*x_entry + y_p + abs(beta_entry)*x_p)
            
            exit_trade = False
            # Exit rules with hysteresis (|z| <= 0.5) or end of data
            if position == 1 and z >= -0.5:
                exit_trade = True
            elif position == -1 and z <= 0.5:
                exit_trade = True
            if t == end_idx:
                exit_trade = True
                
            if exit_trade:
                cost_friction += 0.002 * (y_p + abs(beta_entry)*x_p) # 0.2% cost on exit
                
            trade_ret = (pnl - cost_friction - slippage_cost) / capital if capital > 0 else 0.0
            trade_ret *= position_scale # scale exposure size
            
            step_equity = equity_curve[entry_idx - trade_start + 1] * (1.0 + trade_ret)
            
            if exit_trade:
                trades.append(trade_ret)
                position = 0
            
            equity_curve.append(step_equity)
        else:
            # Check entry triggers at t-1
            if z <= -2.0:
                position = 1
                entry_idx = t
            elif z >= 2.0:
                position = -1
                entry_idx = t
            equity_curve.append(equity_curve[-1])
            
    # Calculate performance metrics
    total_return = ((equity_curve[-1] - initial_equity) / initial_equity) * 100.0
    
    eq_arr = np.array(equity_curve)
    eq_returns = np.diff(eq_arr) / eq_arr[:-1]
    sharpe = 0.0
    if len(eq_returns) > 0 and np.std(eq_returns) > 0:
        sharpe = (np.mean(eq_returns) / np.std(eq_returns)) * np.sqrt(250)
        
    peak = equity_curve[0]
    max_dd = 0.0
    for eq in equity_curve:
        if eq > peak:
            peak = eq
        dd = (peak - eq) / peak * 100.0
        if dd > max_dd:
            max_dd = dd
            
    win_rate = 0.0
    if trades:
        wins = sum(1 for tr in trades if tr > 0)
        win_rate = (wins / len(trades)) * 100.0
        
    normalized_equity = [round((eq / initial_equity) * 100.0, 2) for eq in equity_curve]
    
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
