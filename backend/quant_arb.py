import numpy as np
import math
import datetime
import json
from backend.providers.chain import get_provider_chain
from backend.db import get_conn

def safe_float(val, default=0.0):
    if val is None:
        return default
    try:
        return float(val)
    except (ValueError, TypeError):
        return default

def align_series(dates_y: list, prices_y: list, dates_x: list, prices_x: list) -> tuple:
    """
    Aligns two price series point-by-point based on matching dates.
    """
    dict_y = dict(zip(dates_y, prices_y))
    dict_x = dict(zip(dates_x, prices_x))
    
    common_dates = sorted(list(set(dates_y).intersection(set(dates_x))))
    aligned_y = [dict_y[d] for d in common_dates]
    aligned_x = [dict_x[d] for d in common_dates]
    return common_dates, aligned_y, aligned_x

def compute_rolling_ols(x: np.ndarray, y: np.ndarray, window: int = 60) -> tuple[np.ndarray, np.ndarray]:
    """
    Computes rolling OLS coefficients (beta and alpha) for y = beta * x + alpha.
    """
    n = len(x)
    betas = np.zeros(n)
    alphas = np.zeros(n)
    
    # Initialize the first window
    init_window = min(n, window)
    if init_window >= 2:
        init_beta, init_alpha = np.polyfit(x[:init_window], y[:init_window], 1)
    else:
        init_beta, init_alpha = 1.0, 0.0
        
    betas[:init_window] = init_beta
    alphas[:init_window] = init_alpha
    
    for i in range(init_window, n):
        wx = x[i - window + 1 : i + 1]
        wy = y[i - window + 1 : i + 1]
        # Fit wx, wy
        try:
            beta, alpha = np.polyfit(wx, wy, 1)
        except Exception:
            beta, alpha = betas[i-1], alphas[i-1]
        betas[i] = beta
        alphas[i] = alpha
        
    return betas, alphas

def compute_adf_tstat(spread: np.ndarray) -> float:
    """
    Calculates the Dickey-Fuller t-statistic on OLS spread residuals.
    Assumes residuals have mean 0 (no intercept fitted in residuals stationarity check).
    """
    dy = spread[1:] - spread[:-1]
    y_lag = spread[:-1]
    
    denom = np.sum(y_lag * y_lag)
    if denom <= 1e-8:
        return 0.0
        
    gamma = np.sum(y_lag * dy) / denom
    residuals = dy - gamma * y_lag
    n = len(dy)
    if n <= 2:
        return 0.0
        
    # Degrees of freedom: n - 1 (since no intercept is in residuals regression)
    se2 = np.sum(residuals * residuals) / (n - 1)
    if se2 <= 0:
        return 0.0
    se = np.sqrt(se2 / denom)
    if se <= 0:
        return 0.0
    return float(gamma / se)

def compute_half_life(spread: np.ndarray) -> float:
    """
    Calculates half-life of mean reversion using an Ornstein-Uhlenbeck process.
    """
    if len(spread) < 10:
        return float('inf')
    dy = spread[1:] - spread[:-1]
    y_lag = spread[:-1]
    try:
        b, a = np.polyfit(y_lag, dy, 1)
    except Exception:
        return float('inf')
        
    if b >= 0:
        return float('inf')  # Not mean reverting
        
    theta = -b
    half_life = np.log(2) / theta
    return float(max(1.0, min(250.0, half_life)))

def compute_rolling_zscore(spread: np.ndarray, window: int = 60) -> np.ndarray:
    """
    Calculates rolling Z-score of spread to avoid lookahead bias.
    """
    n = len(spread)
    zscores = np.zeros(n)
    for i in range(n):
        start = max(0, i - window + 1)
        sub = spread[start : i + 1]
        mean = np.mean(sub)
        std = np.std(sub)
        if std > 1e-6:
            zscores[i] = (spread[i] - mean) / std
        else:
            zscores[i] = 0.0
    return zscores

def run_pairs_backtest(dates: list, prices_y: list, prices_x: list, betas: np.ndarray, alphas: np.ndarray, zscores: np.ndarray, tx_cost: float = 0.004) -> dict:
    """
    Simulates a pairs trading strategy on aligned prices with rolling betas and transaction costs.
    """
    n = len(prices_y)
    position = 0  # 0: flat, 1: long spread, -1: short spread
    entry_idx = 0
    trades = []
    
    equity_curve = [100.0]
    current_equity = 100.0
    
    for t in range(1, n):
        z = zscores[t]
        y_p = prices_y[t]
        x_p = prices_x[t]
        
        # Check exit or float updates
        if position != 0:
            y_entry = prices_y[entry_idx]
            x_entry = prices_x[entry_idx]
            beta_entry = betas[entry_idx]
            
            # Capital required (Y + beta*X)
            capital = y_entry + abs(beta_entry) * x_entry
            
            if position == 1:
                pnl = (y_p - y_entry) - beta_entry * (x_p - x_entry)
            else:
                pnl = -(y_p - y_entry) + beta_entry * (x_p - x_entry)
                
            # Transaction cost friction
            cost_friction = tx_cost * (y_entry + abs(beta_entry)*x_entry)
            
            # Exit rules with hysteresis (|z| <= 0.5) or end of data
            exit_trade = False
            if position == 1 and z >= -0.5:
                exit_trade = True
            elif position == -1 and z <= 0.5:
                exit_trade = True
            if t == n - 1:
                exit_trade = True
                
            if exit_trade:
                cost_friction += tx_cost * (y_p + abs(beta_entry)*x_p)
                
            trade_ret = (pnl - cost_friction) / capital
            step_equity = current_equity * (1.0 + trade_ret)
            
            if exit_trade:
                current_equity = step_equity
                trades.append({
                    "direction": "LONG" if position == 1 else "SHORT",
                    "entry_date": dates[entry_idx],
                    "exit_date": dates[t],
                    "entry_price_y": round(y_entry, 2),
                    "entry_price_x": round(x_entry, 2),
                    "exit_price_y": round(y_p, 2),
                    "exit_price_x": round(x_p, 2),
                    "beta": round(beta_entry, 3),
                    "return": round(trade_ret * 100, 2)
                })
                position = 0
            
            equity_curve.append(round(step_equity, 2))
        else:
            # We are flat, check entry signals
            if z <= -2.0:
                position = 1
                entry_idx = t
            elif z >= 2.0:
                position = -1
                entry_idx = t
            equity_curve.append(round(current_equity, 2))
            
    # Calculate returns statistics
    returns = np.diff(equity_curve) / equity_curve[:-1]
    sharpe = 0.0
    if len(returns) > 0 and np.std(returns) > 0:
        sharpe = (np.mean(returns) / np.std(returns)) * np.sqrt(250)
        
    peak = equity_curve[0]
    max_dd = 0.0
    for eq in equity_curve:
        if eq > peak:
            peak = eq
        dd = (peak - eq) / peak * 100
        if dd > max_dd:
            max_dd = dd
            
    win_rate = 0.0
    if trades:
        wins = sum(1 for tr in trades if tr["return"] > 0)
        win_rate = (wins / len(trades)) * 100
        
    total_return = ((current_equity - 100.0) / 100.0) * 100
    
    return {
        "total_return": round(total_return, 2),
        "sharpe_ratio": round(sharpe, 2),
        "max_drawdown": round(max_dd, 2),
        "win_rate": round(win_rate, 2),
        "trade_count": len(trades),
        "trades": trades,
        "equity_curve": equity_curve
    }

def analyze_pair_relationship(symbol1: str, symbol2: str) -> dict:
    """
    Loads price history for both tickers, aligns them, fits rolling beta regression,
    and runs backtest.
    """
    symbol1 = symbol1.upper().strip()
    symbol2 = symbol2.upper().strip()
    
    chain = get_provider_chain()
    _, history1, _ = chain.fetch(symbol1)
    _, history2, _ = chain.fetch(symbol2)
    
    dates1 = [datetime.datetime.fromtimestamp(ts).strftime('%Y-%m-%d') for ts in history1.get("t", [])]
    closes1 = [safe_float(c) for c in history1.get("c", [])]
    
    dates2 = [datetime.datetime.fromtimestamp(ts).strftime('%Y-%m-%d') for ts in history2.get("t", [])]
    closes2 = [safe_float(c) for c in history2.get("c", [])]
    
    if not closes1 or not closes2:
        raise ValueError(f"Missing history for pair {symbol1} - {symbol2}")
        
    # Align common dates
    dates, y, x = align_series(dates1, closes1, dates2, closes2)
    if len(dates) < 60:
        raise ValueError(f"Insufficient aligned overlapping dates ({len(dates)}) for pairs trading.")
        
    y_arr = np.array(y)
    x_arr = np.array(x)
    
    # 1. Fit rolling OLS
    betas, alphas = compute_rolling_ols(x_arr, y_arr, window=60)
    
    # 2. Spread and Z-Score
    spread = y_arr - (betas * x_arr + alphas)
    zscores = compute_rolling_zscore(spread, window=60)
    
    # 3. Correlation & Cointegration strength (Engle-Granger DF test on residuals)
    corr_matrix = np.corrcoef(x_arr, y_arr)
    correlation = corr_matrix[0, 1] if not np.isnan(corr_matrix[0, 1]) else 0.0
    
    adf_tstat = compute_adf_tstat(spread)
    is_coint = adf_tstat <= -3.3  # critical value threshold at 5%
    
    # 4. OU Speed of mean reversion
    half_life = compute_half_life(spread)
    
    # 5. Backtest
    backtest = run_pairs_backtest(dates, y, x, betas, alphas, zscores)
    
    return {
        "symbol1": symbol1,
        "symbol2": symbol2,
        "dates": dates,
        "prices_y": y,
        "prices_x": x,
        "spread": [round(float(s), 2) for s in spread],
        "zscores": [round(float(z), 2) for z in zscores],
        "betas": [round(float(b), 3) for b in betas],
        "correlation": round(float(correlation), 2),
        "adf_tstat": round(adf_tstat, 2),
        "is_cointegrated": is_coint,
        "half_life_days": round(half_life, 1) if half_life != float('inf') else "N/A",
        "backtest": backtest
    }

def get_symbols_by_sector(sector_name: str) -> list:
    """
    Reads cached symbols from database that match a given sector.
    """
    with get_conn() as conn:
        rows = conn.execute("SELECT symbol, details_json FROM stock_cache").fetchall()
        
    symbols = []
    for r in rows:
        try:
            details = json.loads(r["details_json"])
            sector = details.get("props", {}).get("stock_info", {}).get("sector", "")
            if sector.upper() == sector_name.upper():
                symbols.append(r["symbol"])
        except Exception:
            continue
    return symbols

def scan_sector_pairs(sector_name: str) -> list:
    """
    Scans and ranks cointegrated pairs inside a given sector.
    """
    # Fallback to loading sector symbols from NIFRA cached list if db is empty
    chain = get_provider_chain()
    details, _, _ = chain.fetch("NIFRA")
    all_stocks = details.get("props", {}).get("all_stock_name", [])
    
    sector_symbols = []
    for s in all_stocks:
        sec = s.get("sector") or ""
        if sec.upper().strip() == sector_name.upper().strip():
            sector_symbols.append(s.get("symbol"))
            
    # Keep up to 15 symbols to avoid infinite combinations during scan
    sector_symbols = list(set(sector_symbols))[:15]
    if len(sector_symbols) < 2:
        return []
        
    pairs_results = []
    
    # Run pairwise analyses
    for i in range(len(sector_symbols)):
        for j in range(i + 1, len(sector_symbols)):
            s1 = sector_symbols[i]
            s2 = sector_symbols[j]
            try:
                res = analyze_pair_relationship(s1, s2)
                # Filter out pairs with insufficient correlation
                if abs(res["correlation"]) >= 0.60:
                    pairs_results.append({
                        "symbol1": s1,
                        "symbol2": s2,
                        "correlation": res["correlation"],
                        "adf_tstat": res["adf_tstat"],
                        "is_cointegrated": res["is_cointegrated"],
                        "half_life_days": res["half_life_days"],
                        "total_return": res["backtest"]["total_return"],
                        "sharpe_ratio": res["backtest"]["sharpe_ratio"],
                        "trade_count": res["backtest"]["trade_count"]
                    })
            except Exception as e:
                print(f"Skipping pair {s1}-{s2} during scan: {e}")
                continue
                
    # Sort pairs by cointegration ADF t-stat strength (most negative first)
    pairs_results.sort(key=lambda x: x["adf_tstat"])
    return pairs_results
