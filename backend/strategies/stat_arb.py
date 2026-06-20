import numpy as np
import datetime
from backend.strategies.base import BaseStrategy, safe_float
from backend.db import get_conn
from backend.quant_arb import (
    align_series,
    compute_rolling_ols,
    compute_adf_tstat,
    compute_half_life,
    compute_rolling_zscore
)
import json

class StatisticalArbitrageStrategy(BaseStrategy):
    def find_best_partner(self, symbol: str, details: dict, history: dict) -> dict:
        symbol = symbol.upper().strip()
        sector = details.get("props", {}).get("stock_info", {}).get("sector", "") if details else ""
        
        dates_y = [datetime.datetime.fromtimestamp(ts).strftime('%Y-%m-%d') for ts in history.get("t", [])]
        closes_y = [safe_float(c) for c in history.get("c", [])]
        
        if not closes_y or len(closes_y) < 60:
            return None
            
        best_partner = None
        best_adf = 0.0 # most negative is best
        
        # Load cached symbols
        with get_conn() as conn:
            rows = conn.execute("SELECT symbol, details_json, history_json FROM stock_cache").fetchall()
            
        for row in rows:
            sym_x = row["symbol"].upper().strip()
            if sym_x == symbol:
                continue
                
            # Filter by sector first
            try:
                det_x = json.loads(row["details_json"])
                sec_x = det_x.get("props", {}).get("stock_info", {}).get("sector", "")
                if sec_x.upper() != sector.upper():
                    continue
            except Exception:
                continue
                
            # Pre-filter by history overlap and correlation
            try:
                hist_x = json.loads(row["history_json"])
                dates_x = [datetime.datetime.fromtimestamp(ts).strftime('%Y-%m-%d') for ts in hist_x.get("t", [])]
                closes_x = [safe_float(c) for c in hist_x.get("c", [])]
                
                if not closes_x or len(closes_x) < 60:
                    continue
                    
                dates_aligned, y_aligned, x_aligned = align_series(dates_y, closes_y, dates_x, closes_x)
                if len(dates_aligned) < 60:
                    continue
                    
                # Correlation check
                corr_mat = np.corrcoef(x_aligned, y_aligned)
                corr = corr_mat[0, 1] if not np.isnan(corr_mat[0, 1]) else 0.0
                if abs(corr) <= 0.60:
                    continue
                    
                # Cointegration check (Engle-Granger ADF t-stat)
                y_arr = np.array(y_aligned)
                x_arr = np.array(x_aligned)
                betas, alphas = compute_rolling_ols(x_arr, y_arr, window=60)
                spread = y_arr - (betas * x_arr + alphas)
                
                adf_tstat = compute_adf_tstat(spread)
                if adf_tstat > -3.3: # fails cointegration test
                    continue
                    
                # Rolling hedge ratio stability and half-life validation
                beta_std = float(np.std(betas[-60:]))
                if beta_std > 1.0: # unstable hedge ratio
                    continue
                    
                hl = compute_half_life(spread)
                if hl < 1.0 or hl > 250.0 or hl == float('inf'):
                    continue
                    
                # Select the pair with the strongest cointegration t-stat
                if adf_tstat < best_adf:
                    best_adf = adf_tstat
                    best_partner = {
                        "symbol": sym_x,
                        "history": hist_x,
                        "correlation": corr,
                        "adf_tstat": adf_tstat,
                        "half_life": hl,
                        "betas": betas,
                        "alphas": alphas,
                        "spread": spread,
                        "aligned_dates": dates_aligned,
                        "aligned_y": y_aligned,
                        "aligned_x": x_aligned
                    }
            except Exception:
                continue
                
        return best_partner

    def generate_signals(self, data: dict) -> dict:
        symbol = data.get("symbol", "Y").upper()
        details = data.get("details", {})
        history = data.get("history", {})
        
        partner = self.find_best_partner(symbol, details, history)
        if not partner:
            return {
                "signal": "NEUTRAL",
                "confidence": 0.0,
                "reason": "No cointegrated and stable sector partner discovered in database."
            }
            
        zscores = compute_rolling_zscore(partner["spread"], window=60)
        
        # Prevent data leakage: evaluate at t-1 index (second to last)
        idx = -2 if len(zscores) > 1 else -1
        z = zscores[idx]
        
        # Signal rules
        if z <= -2.0:
            return {
                "signal": "BUY_SPREAD",
                "confidence": 85.0,
                "reason": f"Cointegrated with {partner['symbol']} (ADF: {partner['adf_tstat']:.2f}, HL: {partner['half_life']:.1f}d). Spread Z-score ({z:.2f}) <= -2.0 (Long {symbol}, Short {partner['symbol']})."
            }
        elif z >= 2.0:
            return {
                "signal": "SELL_SPREAD",
                "confidence": 85.0,
                "reason": f"Cointegrated with {partner['symbol']} (ADF: {partner['adf_tstat']:.2f}, HL: {partner['half_life']:.1f}d). Spread Z-score ({z:.2f}) >= 2.0 (Short {symbol}, Long {partner['symbol']})."
            }
        else:
            return {
                "signal": "NEUTRAL",
                "confidence": 50.0,
                "reason": f"Spread is in exit/mean-reversion range (|Z|: {abs(z):.2f} <= 2.0) with partner {partner['symbol']}."
            }

    def score(self, signals: dict) -> float:
        sig = signals.get("signal", "NEUTRAL").upper()
        if "BUY" in sig:
            return 1.0
        elif "SELL" in sig:
            return -1.0
        return 0.0

    def backtest(self, data: dict) -> dict:
        from backend.strategies.backtest import run_strategy_backtest
        return run_strategy_backtest(self, data)
