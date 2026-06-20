import time
import threading
import logging
from backend.providers.nepsealpha import NepseAlphaProvider
from backend.providers.tradingview import TradingViewProvider
from backend.db import get_cached_stock, save_cached_stock
from backend.degradation import (
    add_warning, ensure_warning_fields,
    PROVIDER_DETAILS_FAILED, PROVIDER_HISTORY_FAILED, SERVING_STALE_CACHE,
)
logger = logging.getLogger(__name__)

def get_dynamic_ttl(details: dict) -> int:
    if not details:
        return 43200
    props = details.get("props") or {}
    is_market_open = props.get("isMarketOpen", False)
    if not is_market_open:
        return 43200  # 12 hours
        
    latest_price = props.get("latestPrice") or {}
    try:
        pct_change = abs(float(latest_price.get("percent_change") or 0.0))
    except (ValueError, TypeError):
        pct_change = 0.0
        
    if pct_change >= 2.0:
        return 60  # High volatility: 60 seconds
    return 180  # Normal volatility: 3 minutes (180 seconds)

class ProviderChain:
    def __init__(self):
        self.details_provider = NepseAlphaProvider()
        self.history_provider = TradingViewProvider()
        self.locks = {}
        self.locks_lock = threading.Lock()

    def get_symbol_lock(self, symbol: str) -> threading.Lock:
        with self.locks_lock:
            if symbol not in self.locks:
                self.locks[symbol] = threading.Lock()
            return self.locks[symbol]

    def fetch(self, symbol: str) -> tuple[dict, dict, dict]:
        symbol = symbol.upper().strip()
        lock = self.get_symbol_lock(symbol)
        
        with lock:
            cached = get_cached_stock(symbol)
            now = int(time.time())
            
            if cached and cached["details"] and cached["history"]:
                ttl = get_dynamic_ttl(cached["details"])
                age = now - cached["last_updated"]
                if age < ttl:
                    meta = {
                        "source": "cache",
                        "timestamp": cached["last_updated"],
                        "confidence": 0.9
                    }
                    ensure_warning_fields(meta)
                    return cached["details"], cached["history"], meta
                    
            # Expired or missing cache -> Fetch live
            details = None
            history = None
            got_live_details = False
            got_live_history = False
            
            # 1. Fetch Details from NepseAlpha
            try:
                details = self.details_provider.fetch_details(symbol)
                if details:
                    got_live_details = True
            except Exception as e:
                logger.error("NepseAlpha details fetch failed for %s: %s", symbol, e)
                
            # 2. Fetch History from TradingView
            try:
                history = self.history_provider.fetch_history(symbol)
                if history:
                    got_live_history = True
            except Exception as e:
                logger.error("TradingView history fetch failed for %s: %s", symbol, e)
                
            # Fallback to cache for failed providers
            if not got_live_details and cached and cached["details"]:
                details = cached["details"]
            if not got_live_history and cached and cached["history"]:
                history = cached["history"]
                
            # Check outcome
            if got_live_details and got_live_history:
                # Live success (both providers succeed)
                if details and history:
                    is_market_open = details.get("props", {}).get("isMarketOpen", False)
                    save_cached_stock(symbol, details, history, is_market_open)
                    meta = {
                        "source": "live",
                        "timestamp": now,
                        "confidence": 1.0
                    }
                    ensure_warning_fields(meta)
                    return details, history, meta
            elif (got_live_details or got_live_history) and details and history:
                # Partial failure (one succeeds, one fails, with cache backup)
                meta = {
                    "source": "stale",
                    "timestamp": cached["last_updated"] if cached else now,
                    "confidence": 0.7
                }
                ensure_warning_fields(meta)
                if not got_live_details:
                    add_warning(meta, PROVIDER_DETAILS_FAILED, "NepseAlpha details fetch failed; using cached details", {"symbol": symbol})
                if not got_live_history:
                    add_warning(meta, PROVIDER_HISTORY_FAILED, "TradingView history fetch failed; using cached history", {"symbol": symbol})
                return details, history, meta
            elif details and history:
                # Complete failure (both fail, with cache backup)
                meta = {
                    "source": "stale",
                    "timestamp": cached["last_updated"] if cached else now,
                    "confidence": 0.5
                }
                ensure_warning_fields(meta)
                add_warning(meta, PROVIDER_DETAILS_FAILED, "NepseAlpha details fetch failed", {"symbol": symbol})
                add_warning(meta, PROVIDER_HISTORY_FAILED, "TradingView history fetch failed", {"symbol": symbol})
                add_warning(meta, SERVING_STALE_CACHE, "Serving fully cached data", {"symbol": symbol})
                return details, history, meta
                
            raise RuntimeError(f"Failed to fetch data for symbol {symbol} and no cached backup exists.")

_chain_instance = None

def get_provider_chain() -> ProviderChain:
    global _chain_instance
    if _chain_instance is None:
        _chain_instance = ProviderChain()
    return _chain_instance
