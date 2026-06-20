import math
import numpy as np

class BaseStrategy:
    def generate_signals(self, data: dict) -> dict:
        """
        Generates signal for the target asset.
        data format: {
            "details": dict,
            "history": dict,
            "sector_history": list (optional, for stat arb)
        }
        Returns: {
            "signal": "BUY" / "SELL" / "NEUTRAL" / "BUY_SPREAD" / "SELL_SPREAD",
            "confidence": float (0-100),
            "reason": str
        }
        """
        raise NotImplementedError("Each strategy must implement generate_signals.")

    def score(self, signals: dict) -> float:
        """
        Maps signal type to numeric score in [-1.0, 1.0].
        """
        sig = signals.get("signal", "NEUTRAL").upper()
        if "BUY" in sig:
            return 1.0
        elif "SELL" in sig:
            return -1.0
        return 0.0

    def backtest(self, data: dict) -> dict:
        """
        Runs portfolio backtest simulation.
        """
        raise NotImplementedError("Each strategy must implement backtest.")

# Mathematical helper functions for indicator computations
def safe_float(val, default=0.0):
    if val is None:
        return default
    try:
        return float(val)
    except (ValueError, TypeError):
        return default

def compute_sma(prices: list, period: int) -> list:
    if len(prices) < period:
        return [None] * len(prices)
    sma = []
    for i in range(len(prices)):
        if i < period - 1:
            sma.append(None)
        else:
            window = prices[i - period + 1 : i + 1]
            sma.append(round(sum(window) / period, 4))
    return sma

def compute_rsi(prices: list, period: int = 14) -> list:
    if len(prices) < period + 1:
        return [None] * len(prices)
    rsi = [None] * len(prices)
    gains, losses = [], []
    for i in range(1, len(prices)):
        change = prices[i] - prices[i - 1]
        gains.append(max(0.0, change))
        losses.append(max(0.0, -change))
        
    avg_gain = sum(gains[:period]) / period
    avg_loss = sum(losses[:period]) / period
    if avg_loss == 0:
        rsi[period] = 100.0
    else:
        rs = avg_gain / avg_loss
        rsi[period] = round(100.0 - (100.0 / (1.0 + rs)), 4)
        
    for i in range(period + 1, len(prices)):
        gain = gains[i - 1]
        loss = losses[i - 1]
        avg_gain = (avg_gain * (period - 1) + gain) / period
        avg_loss = (avg_loss * (period - 1) + loss) / period
        if avg_loss == 0:
            rsi[i] = 100.0
        else:
            rs = avg_gain / avg_loss
            rsi[i] = round(100.0 - (100.0 / (1.0 + rs)), 4)
    return rsi

def compute_bollinger_bands(prices: list, period: int = 20, num_std: float = 2.0) -> tuple:
    if len(prices) < period:
        return [None] * len(prices), [None] * len(prices), [None] * len(prices)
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
            upper.append(round(mean + (num_std * std_dev), 4))
            lower.append(round(mean - (num_std * std_dev), 4))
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
    atr[period] = round(sum(tr[1:period+1]) / period, 4)
    for i in range(period + 1, len(closes)):
        atr[i] = round((atr[i - 1] * (period - 1) + tr[i]) / period, 4)
    return atr

def compute_rolling_zscore(prices: list, period: int = 20) -> list:
    if len(prices) < period:
        return [0.0] * len(prices)
    zscores = [0.0] * len(prices)
    for i in range(period - 1, len(prices)):
        window = prices[i - period + 1 : i + 1]
        mean = sum(window) / period
        variance = sum((x - mean) ** 2 for x in window) / period
        std = math.sqrt(variance)
        if std > 1e-6:
            zscores[i] = round((prices[i] - mean) / std, 4)
        else:
            zscores[i] = 0.0
    return zscores
