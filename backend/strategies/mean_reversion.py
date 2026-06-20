from backend.strategies.base import BaseStrategy, compute_bollinger_bands, compute_atr, compute_rolling_zscore, safe_float

class MeanReversionStrategy(BaseStrategy):
    def generate_signals(self, data: dict) -> dict:
        history = data.get("history", {})
        closes = [safe_float(c) for c in history.get("c", [])]
        highs = [safe_float(h) for h in history.get("h", [])]
        lows = [safe_float(l) for l in history.get("l", [])]
        
        if len(closes) < 20:
            return {
                "signal": "NEUTRAL",
                "confidence": 0,
                "reason": "Insufficient history for Bollinger Bands (minimum 20 days required)."
            }
            
        bb_upper, _, bb_lower = compute_bollinger_bands(closes, 20, 2.0)
        zscores = compute_rolling_zscore(closes, 20)
        atr14 = compute_atr(highs, lows, closes, 14)
        
        # To prevent data leakage, evaluate signals using t-1 data (second to last element)
        idx = -2 if len(closes) > 1 else -1
        
        price = closes[idx]
        upper = bb_upper[idx]
        lower = bb_lower[idx]
        z = zscores[idx]
        atr = atr14[idx]
        
        if upper is None or lower is None or atr is None:
            return {
                "signal": "NEUTRAL",
                "confidence": 0,
                "reason": "Indicator warm-up period not met at t-1."
            }
            
        vol_ratio = atr / price if price > 0 else 0.0
        
        # Determine signals
        if price <= lower and z <= -2.0:
            # BUY signal
            conf = 75.0
            reason = f"Price ({price:.1f}) <= Lower BB ({lower:.1f}) and Z-score ({z:.2f}) <= -2.0."
            # Volatility adjustment (reduce confidence, do not reverse signal)
            if vol_ratio > 0.04:
                conf = max(25.0, conf * (1.0 - (vol_ratio - 0.04) * 8.0))
                reason += f" Volatility ratio ({vol_ratio:.3f} > 0.04) reduced signal confidence."
            return {
                "signal": "BUY",
                "confidence": round(conf, 1),
                "reason": reason
            }
        elif price >= upper and z >= 2.0:
            # SELL signal
            conf = 75.0
            reason = f"Price ({price:.1f}) >= Upper BB ({upper:.1f}) and Z-score ({z:.2f}) >= 2.0."
            # Volatility adjustment
            if vol_ratio > 0.04:
                conf = max(25.0, conf * (1.0 - (vol_ratio - 0.04) * 8.0))
                reason += f" Volatility ratio ({vol_ratio:.3f} > 0.04) reduced signal confidence."
            return {
                "signal": "SELL",
                "confidence": round(conf, 1),
                "reason": reason
            }
        else:
            return {
                "signal": "NEUTRAL",
                "confidence": 40.0,
                "reason": f"Price inside Bollinger Bands (Price: {price:.1f}, Z-score: {z:.2f})."
            }

    def score(self, signals: dict) -> float:
        return super().score(signals)

    def backtest(self, data: dict) -> dict:
        from backend.strategies.backtest import run_strategy_backtest
        return run_strategy_backtest(self, data)
