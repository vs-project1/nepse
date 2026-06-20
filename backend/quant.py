import math
import datetime
from backend.providers.chain import get_provider_chain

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
            sma.append(round(sum(window) / period, 2))
    return sma

def compute_rsi(prices: list, period: int = 14) -> list:
    if len(prices) < period + 1:
        return [None] * len(prices)
    rsi = [None] * len(prices)
    gains, losses = [], []
    for i in range(1, len(prices)):
        change = prices[i] - prices[i - 1]
        gains.append(max(0, change))
        losses.append(max(0, -change))
        
    avg_gain = sum(gains[:period]) / period
    avg_loss = sum(losses[:period]) / period
    if avg_loss == 0:
        rsi[period] = 100.0
    else:
        rs = avg_gain / avg_loss
        rsi[period] = round(100.0 - (100.0 / (1.0 + rs)), 2)
        
    for i in range(period + 1, len(prices)):
        gain = gains[i - 1]
        loss = losses[i - 1]
        avg_gain = (avg_gain * (period - 1) + gain) / period
        avg_loss = (avg_loss * (period - 1) + loss) / period
        if avg_loss == 0:
            rsi[i] = 100.0
        else:
            rs = avg_gain / avg_loss
            rsi[i] = round(100.0 - (100.0 / (1.0 + rs)), 2)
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
            upper.append(round(mean + (num_std * std_dev), 2))
            lower.append(round(mean - (num_std * std_dev), 2))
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
    atr[period] = round(sum(tr[1:period+1]) / period, 2)
    for i in range(period + 1, len(closes)):
        atr[i] = round((atr[i - 1] * (period - 1) + tr[i]) / period, 2)
    return atr

def sigmoid(x: float) -> float:
    try:
        return 1 / (1 + math.exp(-x))
    except OverflowError:
        return 0.0 if x < 0 else 1.0

def get_quant_analysis(symbol: str) -> dict:
    details, history, meta = get_provider_chain().fetch(symbol)
    
    timestamps = history.get("t", [])
    highs = [safe_float(h) for h in history.get("h", [])]
    lows = [safe_float(l) for l in history.get("l", [])]
    closes = [safe_float(c) for c in history.get("c", [])]
    volumes = [safe_float(v) for v in history.get("v", [])]
    
    if not closes or len(closes) < 14:
        raise ValueError(f"Insufficient price history for symbol {symbol}")
        
    dates = []
    for ts in timestamps:
        try:
            dates.append(datetime.datetime.fromtimestamp(ts).strftime('%Y-%m-%d'))
        except Exception:
            dates.append("N/A")
            
    # 1. Technical calculations
    sma20 = compute_sma(closes, 20)
    sma50 = compute_sma(closes, 50)
    sma200 = compute_sma(closes, 200)
    rsi14 = compute_rsi(closes, 14)
    upper_bb, mid_bb, lower_bb = compute_bollinger_bands(closes, 20, 2.0)
    atr14 = compute_atr(highs, lows, closes, 14)
    
    # 2. Volume Confirmation
    current_vol = volumes[-1] if volumes else 0.0
    avg_vol_30 = sum(volumes[-30:]) / 30 if len(volumes) >= 30 else (sum(volumes) / len(volumes) if volumes else 0.0)
    volume_confirmed = current_vol > avg_vol_30
    
    current_price = closes[-1]
    
    # 3. Composite Scores (Trend, Momentum, Value)
    
    # Trend Score [-3, 3]
    trend_score = 0.0
    curr_sma50 = sma50[-1]
    curr_sma200 = sma200[-1]
    
    if curr_sma50 is not None:
        trend_score += 1.0 if current_price > curr_sma50 else -1.0
    if curr_sma200 is not None:
        trend_score += 1.0 if current_price > curr_sma200 else -1.0
    if curr_sma50 is not None and curr_sma200 is not None:
        trend_score += 1.0 if curr_sma50 > curr_sma200 else -1.0
        
    # Momentum Score [-3, 3]
    momentum_score = 0.0
    curr_rsi = rsi14[-1] if rsi14 and rsi14[-1] is not None else 50.0
    if curr_rsi < 30:
        momentum_score += 2.0  # Oversold bounce
    elif curr_rsi > 70:
        momentum_score -= 2.0  # Overbought pullback
    elif 50 < curr_rsi < 70:
        momentum_score += 1.0
    elif 30 < curr_rsi <= 50:
        momentum_score -= 1.0
        
    if volume_confirmed:
        momentum_score *= 1.2
    momentum_score = max(-3.0, min(3.0, momentum_score))
    
    # Value Score [-3, 3]
    value_score = 0.0
    eps = 0.0
    bvps = 0.0
    if details:
        props = details.get("props", {})
        master_data = props.get("masterData", {}) or {}
        eps = safe_float(master_data.get("eps"))
        bvps = safe_float(master_data.get("book_value"))
        
    if eps > 0 and bvps > 0:
        graham_num = math.sqrt(22.5 * eps * bvps)
        dev = (graham_num - current_price) / graham_num if graham_num > 0 else 0.0
        value_score = max(-3.0, min(3.0, dev * 6.0))  # maps 50% discount to +3.0
        
    # Combined score using sigmoid weights
    w_trend, w_mom, w_val = 0.4, 0.3, 0.3
    combined_input = (w_trend * trend_score) + (w_mom * momentum_score) + (w_val * value_score)
    sigmoid_score = sigmoid(combined_input)
    
    overall_pct = round(sigmoid_score * 100, 1)
    if overall_pct >= 65:
        rating = "BUY"
        color = "var(--color-up)"
    elif overall_pct <= 35:
        rating = "SELL"
        color = "var(--color-down)"
    else:
        rating = "NEUTRAL"
        color = "var(--text-secondary)"
        
    return {
        "dates": dates,
        "prices": closes,
        "sma20": sma20,
        "sma50": sma50,
        "sma200": sma200,
        "bb_upper": upper_bb,
        "bb_middle": mid_bb,
        "bb_lower": lower_bb,
        "atr": atr14,
        "rsi": rsi14,
        "signals": {
            "rsi": curr_rsi,
            "rsi_signal": "Oversold" if curr_rsi <= 30 else ("Overbought" if curr_rsi >= 70 else "Neutral"),
            "atr": atr14[-1] if atr14 and atr14[-1] is not None else 0.0,
            "bb_upper": upper_bb[-1] if upper_bb and upper_bb[-1] is not None else current_price,
            "bb_lower": lower_bb[-1] if lower_bb and lower_bb[-1] is not None else current_price,
            "volume_confirmed": volume_confirmed,
            "avg_vol_30": round(avg_vol_30, 0),
            "trend_score": round(trend_score, 2),
            "momentum_score": round(momentum_score, 2),
            "value_score": round(value_score, 2),
            "overall_score_pct": overall_pct,
            "overall_rating": rating,
            "rating_color": color
        }
    }
