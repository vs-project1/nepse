"""
Data Quality Engine

Validates datasets before use. Each dataset is scored:
- confidence: 0.0-1.0 (data source reliability)
- freshness: 0.0-1.0 (how recent is the data)
- completeness: 0.0-1.0 (% of required fields present)

Output:
{
    "confidence": 0.92,
    "freshness": 0.88,
    "completeness": 1.0,
    "warnings": ["low volume sample detected"],
    "status": "ok | degraded | invalid",
    "score": 0.90
}
"""

from datetime import datetime, timedelta
from typing import Dict, List, Optional
import time


def safe_float(val, default=0.0) -> float:
    """Safely convert to float."""
    if val is None:
        return default
    try:
        return float(val)
    except (ValueError, TypeError):
        return default


# Canonical strategy identifiers accepted across the system. Includes the short
# codes used by the API/frontend (TMS/MRS/SAS) and their long-form aliases.
VALID_STRATEGIES = frozenset({
    "tms", "trend", "trend_momentum",
    "mrs", "mean_reversion",
    "sas", "stat_arb", "statistical_arbitrage",
})


def is_valid_strategy(strategy: Optional[str]) -> bool:
    """Return True if the given strategy identifier is recognised."""
    if not strategy:
        return False
    return strategy.strip().lower() in VALID_STRATEGIES


class DataQualityValidator:
    """Comprehensive data quality checks."""
    
    def __init__(self):
        self.warnings = []
    
    def validate_quote(self, quote: Dict) -> Dict:
        """
        Validate quote data quality.
        
        Args:
            quote: Normalized quote object
        
        Returns:
            Quality report
        """
        self.warnings = []
        scores = {
            "confidence": 1.0,
            "freshness": 1.0,
            "completeness": 1.0,
        }
        
        # 1. Check confidence based on source
        source = quote.get("source", "unknown")
        if source == "nepse_official":
            scores["confidence"] = 1.0
        elif source in ["cache_restored", "fallback"]:
            scores["confidence"] = 0.7
        else:
            scores["confidence"] = 0.5
        
        # 2. Check freshness based on timestamp
        try:
            timestamp_str = quote.get("timestamp", "")
            timestamp = datetime.fromisoformat(timestamp_str.replace("Z", "+00:00"))
            age_seconds = (datetime.utcnow().timestamp() - timestamp.timestamp())
            age_minutes = age_seconds / 60
            
            if age_minutes < 5:
                scores["freshness"] = 1.0
            elif age_minutes < 30:
                scores["freshness"] = 0.9
            elif age_minutes < 60:
                scores["freshness"] = 0.7
            elif age_minutes < 360:  # 6 hours
                scores["freshness"] = 0.5
            else:
                scores["freshness"] = 0.2
                self.warnings.append("data is stale (>6 hours old)")
        except Exception as e:
            scores["freshness"] = 0.5
            self.warnings.append(f"timestamp parsing error: {str(e)}")
        
        # 3. Check completeness (required OHLCV fields)
        ohlcv = quote.get("ohlcv", {})
        required_fields = ["open", "high", "low", "close", "volume"]
        present_fields = sum(1 for f in required_fields if f in ohlcv and ohlcv[f] is not None)
        scores["completeness"] = present_fields / len(required_fields)
        
        if scores["completeness"] < 1.0:
            missing = [f for f in required_fields if f not in ohlcv or ohlcv[f] is None]
            self.warnings.append(f"missing fields: {', '.join(missing)}")
        
        # 4. Check for data anomalies
        close = safe_float(ohlcv.get("close"))
        high = safe_float(ohlcv.get("high"))
        low = safe_float(ohlcv.get("low"))
        volume = safe_float(ohlcv.get("volume"))
        
        # High/Low vs Close
        if close > 0:
            if high < close or low > close:
                scores["confidence"] -= 0.2
                self.warnings.append("OHLC anomaly: high/low outside close")
        
        # Volume check
        if volume == 0:
            self.warnings.append("zero volume")
            scores["confidence"] -= 0.1
        elif volume < 100:
            self.warnings.append("low volume sample detected")
            scores["confidence"] -= 0.05
        
        # 5. Compute overall score
        score = (scores["confidence"] * 0.5 + scores["freshness"] * 0.3 + scores["completeness"] * 0.2)
        
        # 6. Determine status
        if score >= 0.85:
            status = "ok"
        elif score >= 0.60:
            status = "degraded"
        else:
            status = "invalid"
        
        return {
            "confidence": round(scores["confidence"], 2),
            "freshness": round(scores["freshness"], 2),
            "completeness": round(scores["completeness"], 2),
            "score": round(score, 2),
            "status": status,
            "warnings": self.warnings,
        }
    
    def validate_history(self, history: List[Dict], min_candles: int = 20) -> Dict:
        """
        Validate history data quality.
        
        Args:
            history: List of normalized candles
            min_candles: Minimum required candles
        
        Returns:
            Quality report
        """
        self.warnings = []
        
        if not history:
            return {
                "confidence": 0.0,
                "freshness": 0.0,
                "completeness": 0.0,
                "score": 0.0,
                "status": "invalid",
                "warnings": ["empty history"],
                "candle_count": 0,
            }
        
        # 1. Check data completeness
        valid_candles = 0
        zero_volume_count = 0
        
        for candle in history:
            ohlcv = candle.get("ohlcv", {})
            required_fields = ["open", "high", "low", "close"]
            
            has_all = all(f in ohlcv and ohlcv[f] is not None for f in required_fields)
            if has_all:
                valid_candles += 1
            
            if safe_float(ohlcv.get("volume")) == 0:
                zero_volume_count += 1
        
        completeness = valid_candles / len(history) if history else 0.0
        
        # 2. Check minimum candles
        if len(history) < min_candles:
            self.warnings.append(f"insufficient data: {len(history)} < {min_candles} candles")
        
        # 3. Check volume distribution
        volumes = [safe_float(c.get("ohlcv", {}).get("volume")) for c in history]
        zero_pct = zero_volume_count / len(history) if history else 0.0
        
        if zero_pct > 0.3:
            self.warnings.append(f"high zero-volume candles: {zero_pct*100:.1f}%")
        
        # 4. Check for price gaps/outliers
        closes = [safe_float(c.get("ohlcv", {}).get("close")) for c in history]
        if len(closes) > 1:
            returns = []
            for i in range(1, len(closes)):
                if closes[i-1] > 0:
                    ret = (closes[i] - closes[i-1]) / closes[i-1]
                    returns.append(ret)
            
            if returns:
                max_ret = max(abs(r) for r in returns)
                if max_ret > 0.20:  # >20% daily move
                    self.warnings.append(f"large price gap detected: {max_ret*100:.1f}%")
        
        # 5. Compute freshness
        if history:
            last_candle_timestamp = history[-1].get("timestamp", "")
            try:
                last_ts = datetime.fromisoformat(last_candle_timestamp.replace("Z", "+00:00"))
                age_hours = (datetime.utcnow().timestamp() - last_ts.timestamp()) / 3600
                
                if age_hours < 24:
                    freshness = 1.0
                elif age_hours < 168:  # 1 week
                    freshness = 0.8
                else:
                    freshness = 0.4
            except:
                freshness = 0.5
        else:
            freshness = 0.0
        
        # 6. Compute score
        score = (0.4 * completeness) + (0.4 * freshness) + (0.2 * (1.0 - zero_pct))
        
        # 7. Determine status
        if score >= 0.85 and len(history) >= min_candles:
            status = "ok"
        elif score >= 0.60:
            status = "degraded"
        else:
            status = "invalid"
        
        return {
            "confidence": round(completeness, 2),
            "freshness": round(freshness, 2),
            "completeness": round(completeness, 2),
            "score": round(score, 2),
            "status": status,
            "warnings": self.warnings,
            "candle_count": len(history),
            "valid_candles": valid_candles,
            "zero_volume_pct": round(zero_pct, 2),
        }
    
    def validate_backtest_inputs(
        self,
        symbol: str,
        strategy: str,
        start_date: str,
        end_date: str,
        history_quality: Dict,
    ) -> Dict:
        """
        Validate backtest configuration.
        
        Args:
            symbol: Stock symbol
            strategy: Strategy name
            start_date: ISO date string
            end_date: ISO date string
            history_quality: Result of validate_history()
        
        Returns:
            Validation report
        """
        self.warnings = []
        is_valid = True
        
        # 1. Check symbol
        if not symbol or len(symbol.strip()) == 0:
            self.warnings.append("symbol is empty")
            is_valid = False
        
        # 2. Check strategy (accepts short codes TMS/MRS/SAS and long-form aliases)
        if not is_valid_strategy(strategy):
            self.warnings.append(f"invalid strategy: {strategy}")
            is_valid = False
        
        # 3. Check dates
        try:
            start = datetime.fromisoformat(start_date)
            end = datetime.fromisoformat(end_date)
            
            if start >= end:
                self.warnings.append("start_date must be before end_date")
                is_valid = False
            
            days_range = (end - start).days
            if days_range < 30:
                self.warnings.append("date range too short (<30 days)")
                is_valid = False
            elif days_range > 3650:
                self.warnings.append("date range too long (>10 years)")
                is_valid = False
        except ValueError as e:
            self.warnings.append(f"invalid date format: {str(e)}")
            is_valid = False
        
        # 4. Check history quality
        if history_quality.get("status") == "invalid":
            self.warnings.append("underlying data quality is invalid")
            is_valid = False
        
        if history_quality.get("candle_count", 0) < 30:
            self.warnings.append(f"insufficient history candles: {history_quality.get('candle_count', 0)}")
            is_valid = False
        
        return {
            "is_valid": is_valid,
            "warnings": self.warnings,
        }


# Global validator instance
_validator: Optional[DataQualityValidator] = None


def get_validator() -> DataQualityValidator:
    """Get or initialize global validator."""
    global _validator
    if _validator is None:
        _validator = DataQualityValidator()
    return _validator
