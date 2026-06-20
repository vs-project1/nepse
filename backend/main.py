import os
import math
import json
from datetime import datetime, timedelta
from typing import Optional
from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
import asyncio
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from backend.providers.chain import get_provider_chain
from backend.quant import get_quant_analysis
from backend.cache_manager import get_cache_manager, init_cache
from backend.data_normalization import normalize_quote, normalize_history, denormalize_to_legacy_format
from backend.data_quality import get_validator
from backend.ux_guidance import get_guidance_engine
from backend.realtime_sim import simulate_tick, estimate_volatility
from backend.logging_config import configure_logging
configure_logging()


# Initialize cache system on startup
init_cache(use_persistence=True, max_memory_size=100)

app = FastAPI(title="NEPSE Data Fetcher & Analyser")

# Enable CORS for frontend development
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

def safe_float(val, default=0.0):
    if val is None:
        return default
    try:
        return float(val)
    except (ValueError, TypeError):
        return default


def structure_quarterly_financials(growths: list, shares_outstanding: float = 0) -> list:
    """
    Groups raw quartesGrowths entries by (fiscal_year, quarter) and extracts key metrics,
    sorting the resulting list chronologically.
    """
    if not growths:
        return []
    
    groups = {}
    target_particulars = {
        "revenue_ttm",
        "net_profit_ttm",
        "eps_ttm",
        "bvps",
        "roe_ttm",
        "roa_ttm",
        "net_margin_ttm",
        "asset_turnover_ttm",
        "netprofitqtrly_yoy_growth",
        "revenuettm_yoy_growth",
    }
    
    for entry in growths:
        if not isinstance(entry, dict):
            continue
        fy = entry.get("fiscal_year")
        q = entry.get("quarter")
        if fy is None or q is None:
            continue
            
        try:
            q_val = int(q)
        except (ValueError, TypeError):
            q_val = q
            
        group_key = (fy, q_val)
        if group_key not in groups:
            groups[group_key] = {
                "fiscal_year": fy,
                "quarter": q_val,
                "financial_date": None,
                "revenue_ttm": None,
                "net_profit_ttm": None,
                "eps_ttm": None,
                "bvps": None,
                "roe_ttm": None,
                "roa_ttm": None,
                "net_margin_ttm": None,
                "asset_turnover_ttm": None,
                "netprofitqtrly_yoy_growth": None,
                "revenuettm_yoy_growth": None,
            }
            
        # Extract financial_date from field if present
        fd = entry.get("financial_date")
        if fd and not groups[group_key]["financial_date"]:
            groups[group_key]["financial_date"] = fd
            
        # Extract particulars
        part = entry.get("particulars")
        if part in target_particulars:
            val = entry.get("value")
            raw_val = safe_float(val, None) if val is not None else None
            # bvps from quartesGrowths is total equity (e.g. 25B), convert to per-share
            if part == "bvps" and raw_val is not None and shares_outstanding > 0:
                raw_val = raw_val / shares_outstanding
            groups[group_key][part] = raw_val
        elif part == "financial_date":
            # Just in case financial_date is passed as a particulars string
            val = entry.get("value")
            if val:
                groups[group_key]["financial_date"] = str(val)
                
    result = list(groups.values())
    
    def parse_fy(fy):
        if not fy:
            return 0
        fy_str = str(fy)
        if "/" in fy_str:
            parts = fy_str.split("/")
            try:
                return int(parts[0])
            except ValueError:
                pass
        try:
            return int(fy_str)
        except ValueError:
            return 0

    def get_sort_key(item):
        fy = item.get("fiscal_year")
        q = item.get("quarter")
        try:
            q_val = int(q) if q is not None else 0
        except ValueError:
            q_val = 0
        return (parse_fy(fy), q_val)
        
    result.sort(key=get_sort_key)
    return result


def _map_provider_source(meta_source: str) -> tuple:
    """
    Map the provider-chain meta source ('live' | 'cache' | 'stale') to the
    (source_label, cache_status) the normalization + quality layers understand.

    The data quality engine scores confidence by source label:
    nepse_official=1.0, cache_restored/fallback=0.7, else 0.5.
    """
    if meta_source == "live":
        return "nepse_official", "fresh"
    if meta_source == "cache":
        return "cache_restored", "stale"
    if meta_source == "stale":
        return "fallback", "stale"
    return "unknown", "stale"

@app.get("/api/stock/{symbol}")
def get_stock_details(symbol: str):
    """
    Get latest normalized quote with caching.
    
    1. Check cache first
    2. Fetch from provider if stale/missing
    3. Normalize data
    4. Validate quality
    5. Return with guidance
    """
    symbol = symbol.upper().strip()
    cache_key = f"stock:{symbol}:quote"
    cache = get_cache_manager()
    
    # 1. Try cache first — skip if stale or missing required fields (e.g. financial_history)
    cached_result = cache.get_with_freshness(cache_key)
    if cached_result:
        value, is_fresh = cached_result
        if is_fresh and "financial_history" in value:
            return value
    
    # 2. Fetch from provider
    try:
        raw_data, history_data, meta = get_provider_chain().fetch(symbol)
    except Exception as e:
        # Use stale cache if available
        if cached_result:
            value, _ = cached_result
            value["cache_status"] = "stale"
            return value
        raise HTTPException(status_code=404, detail=str(e))
    
    # 3. Normalize quote (reflect the real provenance from the provider meta)
    source_label, cache_status = _map_provider_source(meta.get("source", "live"))
    normalized_quote = normalize_quote(
        raw_data,
        source=source_label,
        confidence=safe_float(meta.get("confidence"), 1.0),
        cache_status=cache_status,
    )
    
    # 4. Validate quality
    validator = get_validator()
    quality_report = validator.validate_quote(normalized_quote)
    normalized_quote["quality"] = quality_report
    
    # 5. Normalize history for quality check
    normalized_history = normalize_history(history_data, symbol)
    history_quality = validator.validate_history(normalized_history)
    
    # 6. Generate guidance if needed
    guidance_engine = get_guidance_engine()
    quality_banner = guidance_engine.generate_data_quality_banner(quality_report)
    
    # 8. Convert to legacy format for backward compatibility + add metadata
    legacy_data = denormalize_to_legacy_format(normalized_quote)
    legacy_data["quality"] = quality_report
    legacy_data["quality_banner"] = quality_banner
    
    # Enhanced payload with all original calculations
    props = raw_data.get("props", {})
    stock_info = props.get("stock_info", {})
    latest_price = props.get("latestPrice", {})
    master_data = props.get("masterData", {})
    funda_table = props.get("funda_table", {})
    general_info = props.get("stocksGenralInfo", {}) or props.get("general_info", {})
    
    eps = safe_float(master_data.get("eps"))
    bvps = safe_float(master_data.get("book_value"))
    ltp = safe_float(latest_price.get("today_price"))
    
    graham_num = 0.0
    graham_discount = 0.0
    if eps > 0 and bvps > 0:
        graham_num = math.sqrt(22.5 * eps * bvps)
        graham_discount = ((graham_num - ltp) / graham_num) * 100 if graham_num > 0 else 0.0

    growth_rate = 5.0
    q_growths = props.get("quartesGrowths", [])
    growth_records = [r for r in q_growths if r.get("particulars") == "netprofitttmqtrl_yoy_growth"]
    if growth_records:
        last_vals = [safe_float(r.get("value")) * 100 for r in growth_records[:4]]
        if last_vals:
            avg_g = sum(last_vals) / len(last_vals)
            growth_rate = max(1.5, min(15.0, avg_g))
            
    dcf_value = 0.0
    dcf_discount = 0.0
    if eps > 0:
        dcf_value = (eps * (8.5 + 2 * growth_rate) * 4.4) / 7.5
        dcf_discount = ((dcf_value - ltp) / dcf_value) * 100 if dcf_value > 0 else 0.0

    clean_data = {
        "symbol": symbol.upper(),
        "name": stock_info.get("full_name", symbol.upper()),
        "sector": stock_info.get("sector", "Unknown"),
        "price": ltp,
        "change_pct": safe_float(latest_price.get("percent_change")),
        "open": safe_float(latest_price.get("open")),
        "high": safe_float(latest_price.get("high")),
        "low": safe_float(latest_price.get("low")),
        "close": safe_float(latest_price.get("close")),
        "volume": safe_float(latest_price.get("volume"), 0),
        "turnover": safe_float(latest_price.get("turn_over")),
        "eps": eps,
        "book_value": bvps,
        "pe": safe_float(funda_table.get("pe_ratio")),
        "pb": safe_float(funda_table.get("pb_ratio")),
        "dividend_yield": safe_float(funda_table.get("total_dividend_to_ltp")) * 100 if funda_table.get("total_dividend_to_ltp") is not None else 0.0,
        "payout_ratio": safe_float(funda_table.get("total_dividend_payout_ratio")),
        "graham_number": round(graham_num, 2),
        "graham_discount_pct": round(graham_discount, 2),
        "dcf_value": round(dcf_value, 2),
        "dcf_discount_pct": round(dcf_discount, 2),
        "valuation_range": {
            "floor": round(graham_num, 2),
            "ceiling": round(dcf_value, 2)
        },
        "52_week_high": safe_float(master_data.get("_52_weeks_hi")),
        "52_week_low": safe_float(master_data.get("_52_weeks_lo")),
        "shares_outstanding": safe_float(master_data.get("shares_outstnading")),
        "general_info": {
            "website": general_info.get("website", ""),
            "email": general_info.get("email", ""),
            "ceo": general_info.get("ceo", ""),
            "location": general_info.get("head_office_location", ""),
            "contact": general_info.get("contact_no", ""),
            "promoter_holding": safe_float(general_info.get("promoter_holding")) * 100 if general_info.get("promoter_holding") else 0.0,
            "public_holding": safe_float(general_info.get("public_holding")) * 100 if general_info.get("public_holding") else 0.0,
        },
        "quarterly_growth": props.get("quartesGrowths", [])[:12],
        "financial_history": structure_quarterly_financials(
            props.get("quartesGrowths", []),
            shares_outstanding=safe_float(master_data.get("shares_outstnading"))
        ),
        "source": meta["source"],
        "confidence": meta["confidence"],
        "timestamp": meta["timestamp"],
        "quality": quality_report,
        "quality_banner": quality_banner,
    }
    
    # Cache the result (Bug #3 Cache Schema Mismatch fix)
    cache.set(cache_key, clean_data, ttl_seconds=45)
    
    return clean_data

@app.get("/api/stock/{symbol}/history")
def get_stock_history(symbol: str, range: str = "2y"):
    """
    Get historical price series + indicators (frontend shape) with a quality block.

    Returns the quant-analysis payload (dates/prices/sma/bb/rsi/signals) that the
    frontend chart and technical-signal widgets consume, annotated with a data
    quality report derived from the raw provider OHLCV history.
    """
    symbol = symbol.upper().strip()
    cache_key = f"stock:{symbol}:history:{range}"
    cache = get_cache_manager()

    # Try cache
    cached = cache.get(cache_key)
    if cached:
        return cached

    try:
        quant = get_quant_analysis(symbol)
    except Exception as e:
        raise HTTPException(status_code=404, detail=str(e))

    # Derive a quality report from the raw provider OHLCV history.
    quality_report = {"status": "unknown", "warnings": ["quality check unavailable"]}
    try:
        _, raw_history, _ = get_provider_chain().fetch(symbol)
        normalized = normalize_history(raw_history, symbol)
        quality_report = get_validator().validate_history(normalized)
    except Exception as qe:
        print(f"History quality check failed for {symbol}: {qe}")

    result = {
        **quant,
        "symbol": symbol,
        "range": range,
        "quality": quality_report,
    }

    # Cache for 6 hours
    cache.set(cache_key, result, ttl_seconds=6*3600)

    return result

@app.get("/api/simulate/{symbol}")
@app.get("/api/stock/{symbol}/simulate")
def simulate_stock_tick(symbol: str):
    """
    Spec §10: lightweight real-time price simulation.

    Returns a real (non-simulated) quote when the market is open and data is
    fresh; otherwise nudges the last known close with a small random-walk tick
    so the UI feels live. This is a UX aid, not a market feed.
    """
    symbol = symbol.upper().strip()
    try:
        details, history, meta = get_provider_chain().fetch(symbol)
    except Exception as e:
        raise HTTPException(status_code=404, detail=str(e))

    props = details.get("props", {}) if details else {}
    latest_price = props.get("latestPrice", {})
    is_market_open = props.get("isMarketOpen", False)
    base_price = safe_float(latest_price.get("today_price")) or safe_float(latest_price.get("close"))

    data_is_stale = meta.get("source") in ("cache", "stale")

    # Only simulate when the market is idle or the data is stale.
    if is_market_open and not data_is_stale:
        return {
            "simulated": False,
            "price": base_price,
            "change_pct": safe_float(latest_price.get("percent_change")),
            "reason": "live market data",
            "poll_interval_seconds": 7,
        }

    closes = [safe_float(c) for c in history.get("c", [])] if history else []
    volatility = estimate_volatility(closes)
    reason = "data is stale" if data_is_stale else "market idle (closed)"
    return simulate_tick(base_price, volatility=volatility, reason=reason)

class ConnectionManager:
    def __init__(self):
        self.active_connections: list[WebSocket] = []

    async def connect(self, websocket: WebSocket):
        await websocket.accept()
        self.active_connections.append(websocket)

    def disconnect(self, websocket: WebSocket):
        if websocket in self.active_connections:
            self.active_connections.remove(websocket)

    async def broadcast(self, message: dict):
        for connection in self.active_connections:
            try:
                await connection.send_json(message)
            except:
                pass

manager = ConnectionManager()

@app.websocket("/ws/stream")
async def websocket_endpoint(websocket: WebSocket):
    await manager.connect(websocket)
    try:
        # A simple subscription loop where the client can send {"subscribe": "SYMBOL"}
        subscribed_symbols = set()
        
        # We can run a background task for this specific connection to stream updates
        async def stream_updates():
            while True:
                await asyncio.sleep(5) # Stream every 5 seconds instead of 10s polling
                if not subscribed_symbols:
                    continue
                for sym in subscribed_symbols:
                    try:
                        # Re-use the existing simulate logic to get the tick
                        tick_data = simulate_stock_tick(sym)
                        await websocket.send_json({"type": "TICK", "symbol": sym, "data": tick_data})
                    except Exception as e:
                        print(f"Error streaming tick for {sym}: {e}")

        stream_task = asyncio.create_task(stream_updates())
        
        while True:
            data = await websocket.receive_text()
            try:
                msg = json.loads(data)
                if msg.get("action") == "subscribe":
                    sym = msg.get("symbol", "").upper()
                    if sym:
                        subscribed_symbols.add(sym)
                elif msg.get("action") == "unsubscribe":
                    sym = msg.get("symbol", "").upper()
                    if sym in subscribed_symbols:
                        subscribed_symbols.remove(sym)
            except json.JSONDecodeError:
                pass
                
    except WebSocketDisconnect:
        manager.disconnect(websocket)
        if 'stream_task' in locals():
            stream_task.cancel()



@app.get("/api/stocks")
def get_all_stock_names():
    stocks_dict = {}
    
    # 1. First, attempt to load all symbols present in the local SQLite cache
    from backend.db import get_conn
    try:
        with get_conn() as conn:
            rows = conn.execute("SELECT symbol, details_json FROM stock_cache").fetchall()
            for r in rows:
                sym = r["symbol"]
                name = sym
                if r["details_json"]:
                    try:
                        det = json.loads(r["details_json"])
                        props = det.get("props", {})
                        stock_info = props.get("stock_info", {}) or props.get("stocksGenralInfo", {}) or {}
                        name = stock_info.get("full_name") or det.get("name") or sym
                    except Exception:
                        pass
                stocks_dict[sym.upper()] = name
    except Exception as dbe:
        print(f"Failed to load stock list from db cache: {dbe}")

    # 2. Next, try fetching from NepseAlpha details (NIFRA) to get the full list of live symbols
    try:
        details, _, _ = get_provider_chain().fetch("NIFRA")
        all_stocks = details.get("props", {}).get("all_stock_name", [])
        for s in all_stocks:
            sym = s.get("symbol")
            name = s.get("full_name") or sym
            if sym:
                stocks_dict[sym.upper()] = name
    except Exception as e:
        print(f"Failed to fetch stock names live: {e}")

    # 3. If we have any stocks, return them sorted
    if stocks_dict:
        return [{"symbol": sym, "name": name} for sym, name in sorted(stocks_dict.items())]
        
    raise HTTPException(status_code=500, detail="Failed to fetch stock list from live or cache.")

from backend.quant_arb import scan_sector_pairs, analyze_pair_relationship

@app.get("/api/pairs/scan")
def get_sector_pairs(sector: str):
    try:
        return scan_sector_pairs(sector)
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))

@app.get("/api/pairs/analyze")
def get_pair_analysis(symbol1: str, symbol2: str):
    try:
        return analyze_pair_relationship(symbol1, symbol2)
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))

@app.get("/api/pairs/backtest")
def get_pair_backtest(symbol1: str, symbol2: str):
    try:
        res = analyze_pair_relationship(symbol1, symbol2)
        return res["backtest"]
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))

from backend.strategies.engine import get_strategy_engine
from backend.strategies.trend import TrendMomentumStrategy
from backend.strategies.mean_reversion import MeanReversionStrategy
from backend.strategies.stat_arb import StatisticalArbitrageStrategy

@app.get("/api/strategies/signal")
def get_strategies_signal(symbol: str):
    symbol = symbol.upper().strip()
    cache = get_cache_manager()
    cache_key = f"strategy:{symbol}:signal"

    cached = cache.get(cache_key)
    if cached:
        return cached

    try:
        details, history, _ = get_provider_chain().fetch(symbol)
        engine = get_strategy_engine()
        result = engine.run_engine(symbol, details, history)
        # Spec §6: strategy signals cached ~5-15 min
        cache.set(cache_key, result, ttl_seconds=10 * 60)
        return result
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))

@app.get("/api/strategies/backtest")
def get_strategies_backtest(symbol: str, strategy: str, start_date: Optional[str] = None, end_date: Optional[str] = None):
    symbol = symbol.upper().strip()
    strategy = strategy.upper().strip()
    cache = get_cache_manager()
    cache_key = f"strategy:{symbol}:{strategy}:{start_date or 'full'}:{end_date or 'full'}"

    cached = cache.get(cache_key)
    if cached:
        return cached

    try:
        details, history, _ = get_provider_chain().fetch(symbol)
        data = {
            "symbol": symbol,
            "details": details,
            "history": history,
            "window": {"start_date": start_date, "end_date": end_date}
        }
        if strategy in ["TMS", "TREND"]:
            strat = TrendMomentumStrategy()
        elif strategy in ["MRS", "MEAN_REVERSION"]:
            strat = MeanReversionStrategy()
        elif strategy in ["SAS", "STAT_ARB"]:
            strat = StatisticalArbitrageStrategy()
        else:
            raise HTTPException(status_code=400, detail=f"Unknown strategy code: {strategy}")

        result = strat.backtest(data)
        # Backtest results are stable for a given history; cache for 6 hours
        cache.set(cache_key, result, ttl_seconds=6 * 3600)
        return result
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/backtest")
def run_backtest(symbol: str, strategy: str, start_date: Optional[str] = None, end_date: Optional[str] = None):
    """
    Spec §11 endpoint: POST /api/backtest.

    Accepts symbol + strategy + optional [start_date, end_date]. The window is
    applied with indicator lookback preserved (trades/equity restricted to the
    window; indicators computed over full history). Delegates to the shared
    backtest logic (which also handles caching).
    """
    return get_strategies_backtest(symbol, strategy, start_date, end_date)


# ==================== NEW API ENDPOINTS (v2.0) ====================

@app.get("/api/status")
def get_system_status():
    """
    Get system health status: cache, scraper, data quality.
    """
    cache = get_cache_manager()
    cache_stats = cache.stats()
    
    return {
        "status": "healthy",
        "timestamp": datetime.utcnow().isoformat() + "Z",
        "cache": {
            "enabled": True,
            "persistence": cache_stats.get("persistent_enabled", False),
            "memory_usage": cache_stats.get("memory", {}).get("size", 0),
            "memory_capacity": cache_stats.get("memory", {}).get("max_size", 100),
        },
        "components": {
            "scraping": "active",
            "normalization": "active",
            "validation": "active",
            "guidance": "active",
        },
    }



@app.get("/api/cache/clear")
def clear_all_caches():
    """Clear all caches (memory + persistent)."""
    cache = get_cache_manager()
    cache.clear_all()
    
    # Also clear sqlite stock cache
    from backend.db import get_conn
    try:
        with get_conn() as conn:
            conn.execute("DELETE FROM stock_cache")
            conn.commit()
    except Exception as e:
        print(f"Failed to clear stock_cache: {e}")
        
    return {"message": "All caches cleared"}


@app.post("/api/backtest/validate")
def validate_backtest_config(
    symbol: str,
    strategy: str,
    start_date: str,
    end_date: str,
):
    """
    Validate backtest configuration before execution.
    
    Returns validation report with warnings and guidance.
    """
    symbol = symbol.upper().strip()
    
    # Get history for quality check
    try:
        raw_history = get_quant_analysis(symbol)
        normalized_history = normalize_history(raw_history, symbol)
    except Exception as e:
        return {
            "is_valid": False,
            "warnings": [f"Failed to load history: {str(e)}"],
            "guidance_messages": [
                {
                    "type": "error",
                    "title": "Data Load Failed",
                    "description": f"Could not fetch history for {symbol}",
                }
            ],
        }
    
    # Validate history quality
    validator = get_validator()
    history_quality = validator.validate_history(normalized_history)
    
    # Validate inputs
    input_validation = validator.validate_backtest_inputs(
        symbol, strategy, start_date, end_date, history_quality
    )
    
    # Generate guidance
    guidance_engine = get_guidance_engine()
    guidance_messages = []
    
    # Add input validation warnings
    for warning in input_validation.get("warnings", []):
        guidance_messages.append({
            "type": "warning",
            "title": "Input Validation",
            "description": warning,
        })
    
    # Add data quality warning
    if history_quality.get("status") != "ok":
        quality_msg = guidance_engine.check_data_quality(history_quality)
        if quality_msg:
            guidance_messages.append(quality_msg.to_dict())
    
    return {
        "is_valid": input_validation.get("is_valid", False),
        "warnings": input_validation.get("warnings", []),
        "history_quality": history_quality,
        "guidance_messages": guidance_messages,
    }


@app.get("/api/guidance/workflow")
def get_workflow_guidance(
    has_symbol: bool = False,
    has_history: bool = False,
    has_strategy: bool = False,
    backtest_count: int = 0,
):
    """Get step-by-step workflow guidance."""
    guidance_engine = get_guidance_engine()
    messages = guidance_engine.check_workflow(
        has_symbol, has_history, has_strategy, backtest_count
    )
    return {
        "workflow_step": 1 if not has_symbol else 2 if not has_history else 3,
        "messages": [m.to_dict() for m in messages],
    }


@app.post("/api/backtest/feedback")
def get_backtest_feedback(result: dict):
    """
    Generate post-backtest performance feedback.
    
    Takes backtest result and returns guidance on performance.
    """
    guidance_engine = get_guidance_engine()
    feedback = guidance_engine.generate_performance_feedback(result)
    return feedback.to_dict()


# Mount frontend files if directories exist
os.makedirs("frontend", exist_ok=True)
app.mount("/", StaticFiles(directory="frontend", html=True), name="frontend")
