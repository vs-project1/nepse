from backend.strategies.base import BaseStrategy, compute_sma, compute_rsi, safe_float

class TrendMomentumStrategy(BaseStrategy):
    def generate_signals(self, data: dict) -> dict:
        history = data.get("history", {})
        closes = [safe_float(c) for c in history.get("c", [])]
        
        if len(closes) < 200:
            return {
                "signal": "NEUTRAL",
                "confidence": 0,
                "reason": "Insufficient history for SMA 200 (minimum 200 days required)."
            }
            
        sma20 = compute_sma(closes, 20)
        sma50 = compute_sma(closes, 50)
        sma200 = compute_sma(closes, 200)
        rsi14 = compute_rsi(closes, 14)
        
        # To prevent data leakage, evaluate signals using t-1 data (second to last element)
        idx = -2 if len(closes) > 1 else -1
        
        s20 = sma20[idx]
        s50 = sma50[idx]
        s200 = sma200[idx]
        rsi = rsi14[idx]
        
        if s20 is None or s50 is None or s200 is None or rsi is None:
            return {
                "signal": "NEUTRAL",
                "confidence": 0,
                "reason": "Indicator warm-up period not met at t-1."
            }
            
        if s20 > s50 > s200 and rsi > 55:
            # BUY signal
            conf = min(100.0, 60.0 + ((rsi - 55.0) / 45.0) * 40.0)
            return {
                "signal": "BUY",
                "confidence": round(conf, 1),
                "reason": f"SMA Trend Bullish (SMA20 > SMA50 > SMA200) and RSI ({rsi:.1f}) > 55."
            }
        elif s20 < s50 < s200 and rsi < 45:
            # SELL signal
            conf = min(100.0, 60.0 + ((45.0 - rsi) / 45.0) * 40.0)
            return {
                "signal": "SELL",
                "confidence": round(conf, 1),
                "reason": f"SMA Trend Bearish (SMA20 < SMA50 < SMA200) and RSI ({rsi:.1f}) < 45."
            }
        else:
            return {
                "signal": "NEUTRAL",
                "confidence": 30.0,
                "reason": f"SMA/RSI signals not aligned (RSI: {rsi:.1f}, Trend Score: mixed)."
            }

    def score(self, signals: dict) -> float:
        return super().score(signals)

    def backtest(self, data: dict) -> dict:
        # Backtest logic is implemented inside the unified backtester backend/strategies/backtest.py
        from backend.strategies.backtest import run_strategy_backtest
        return run_strategy_backtest(self, data)
