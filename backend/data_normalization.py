"""
Data Normalization Layer

Converts all data sources into unified normalized schema:
{
    "symbol": "NABIL",
    "timestamp": "ISO-8601",
    "ohlcv": {
        "open": 510,
        "high": 525,
        "low": 508,
        "close": 520,
        "volume": 120000
    },
    "source": "nepse_official",
    "confidence": 1.0,
    "cache_status": "fresh | stale"
}
"""

from datetime import datetime
from typing import Dict, List, Optional, Tuple
import json


def safe_float(val, default=0.0) -> float:
    """Safely convert value to float."""
    if val is None:
        return default
    try:
        return float(val)
    except (ValueError, TypeError):
        return default


def normalize_quote(
    raw_data: Dict,
    source: str = "nepse_official",
    confidence: float = 1.0,
    cache_status: str = "fresh",
) -> Dict:
    """
    Normalize latest quote data into unified schema.

    Args:
        raw_data: Raw data dict from provider
        source: Data source identifier (e.g. nepse_official, cache_restored, fallback)
        confidence: Source confidence score (0.0-1.0)
        cache_status: "fresh" for live data, "stale" for cache/fallback data

    Returns:
        Normalized quote object
    """
    props = raw_data.get("props", {})
    latest_price = props.get("latestPrice", {})
    stock_info = props.get("stock_info", {})
    master_data = props.get("masterData", {})

    symbol = stock_info.get("symbol", "UNKNOWN").upper()
    timestamp = datetime.utcnow().isoformat() + "Z"

    normalized = {
        "symbol": symbol,
        "timestamp": timestamp,
        "ohlcv": {
            "open": safe_float(latest_price.get("open")),
            "high": safe_float(latest_price.get("high")),
            "low": safe_float(latest_price.get("low")),
            "close": safe_float(latest_price.get("close")),
            "volume": safe_float(latest_price.get("volume"), 0),
        },
        "source": source,
        "confidence": confidence,
        "cache_status": cache_status,
        "metadata": {
            "turnover": safe_float(latest_price.get("turn_over")),
            "change_pct": safe_float(latest_price.get("percent_change")),
            "name": stock_info.get("full_name", symbol),
            "sector": stock_info.get("sector", "Unknown"),
        }
    }
    
    return normalized


def _resolve_timestamp(iso_dates: List, epoch_dates: List, i: int) -> str:
    """Resolve an ISO-8601 timestamp for candle i from ISO strings or epoch seconds."""
    if i < len(iso_dates) and iso_dates[i]:
        return str(iso_dates[i])
    if i < len(epoch_dates) and epoch_dates[i] is not None:
        try:
            return datetime.utcfromtimestamp(float(epoch_dates[i])).isoformat() + "Z"
        except (ValueError, TypeError, OSError):
            pass
    return datetime.utcnow().isoformat() + "Z"


def normalize_history(history_data: Dict, symbol: str = "UNKNOWN") -> List[Dict]:
    """
    Normalize OHLCV history into unified schema.
    
    Args:
        history_data: Raw history dict {o: [], h: [], l: [], c: [], v: []}
        symbol: Stock symbol
    
    Returns:
        List of normalized candles
    """
    candles = []

    opens = history_data.get("o", [])
    highs = history_data.get("h", [])
    lows = history_data.get("l", [])
    closes = history_data.get("c", [])
    volumes = history_data.get("v", [])
    # Date source: provider history uses epoch seconds under "t"; some callers
    # (and tests) pass ISO strings under "d". Prefer "d", fall back to "t".
    iso_dates = history_data.get("d", [])
    epoch_dates = history_data.get("t", [])

    for i in range(len(closes)):
        timestamp = _resolve_timestamp(iso_dates, epoch_dates, i)
        
        candle = {
            "symbol": symbol.upper(),
            "timestamp": timestamp,
            "ohlcv": {
                "open": safe_float(opens[i] if i < len(opens) else None),
                "high": safe_float(highs[i] if i < len(highs) else None),
                "low": safe_float(lows[i] if i < len(lows) else None),
                "close": safe_float(closes[i] if i < len(closes) else None),
                "volume": safe_float(volumes[i] if i < len(volumes) else None, 0),
            },
            "source": "nepse_official",
            "confidence": 1.0,
            "cache_status": "fresh",
        }
        candles.append(candle)
    
    return candles


def denormalize_to_legacy_format(normalized_quote: Dict) -> Dict:
    """
    Convert normalized schema back to legacy format for backward compatibility.
    
    Args:
        normalized_quote: Normalized quote object
    
    Returns:
        Legacy format dict
    """
    ohlcv = normalized_quote.get("ohlcv", {})
    metadata = normalized_quote.get("metadata", {})
    
    return {
        "props": {
            "latestPrice": {
                "today_price": ohlcv.get("close"),
                "open": ohlcv.get("open"),
                "high": ohlcv.get("high"),
                "low": ohlcv.get("low"),
                "close": ohlcv.get("close"),
                "volume": ohlcv.get("volume"),
                "turn_over": metadata.get("turnover"),
                "percent_change": metadata.get("change_pct"),
            },
            "stock_info": {
                "symbol": normalized_quote.get("symbol"),
                "full_name": metadata.get("name"),
                "sector": metadata.get("sector"),
            }
        }
    }
