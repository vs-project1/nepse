"""
Integration tests for NEPSE v2.0 upgrade

Tests:
1. Cache system (LRU, TTL, persistence)
2. Data normalization
3. Data quality validation
4. UX guidance generation
5. API endpoints with caching
"""

import pytest
import json
import time
from datetime import datetime, timedelta
from backend.cache_manager import CacheManager, InMemoryLRUCache, PersistentSQLiteCache
from backend.data_normalization import normalize_quote, normalize_history
from backend.data_quality import DataQualityValidator
from backend.ux_guidance import GuidanceEngine, GuidanceType, GuidanceLevel


class TestCacheSystem:
    """Test in-memory LRU cache."""
    
    def test_lru_cache_basic_operations(self):
        cache = InMemoryLRUCache(max_size=3)
        
        cache.set("key1", "value1", ttl_seconds=60)
        assert cache.get("key1") == "value1"
        
        cache.set("key2", "value2", ttl_seconds=60)
        assert cache.get("key2") == "value2"
        
        cache.delete("key1")
        assert cache.get("key1") is None
    
    def test_lru_eviction(self):
        cache = InMemoryLRUCache(max_size=2)
        
        cache.set("key1", "value1", ttl_seconds=60)
        cache.set("key2", "value2", ttl_seconds=60)
        cache.set("key3", "value3", ttl_seconds=60)
        
        # key1 should be evicted (LRU)
        assert cache.get("key1") is None
        assert cache.get("key2") is not None
        assert cache.get("key3") is not None
    
    def test_ttl_expiration(self):
        cache = InMemoryLRUCache(max_size=10)
        
        cache.set("key1", "value1", ttl_seconds=1)
        assert cache.get("key1") == "value1"
        
        time.sleep(1.1)
        assert cache.get("key1") is None
    
    def test_freshness_detection(self):
        cache = InMemoryLRUCache(max_size=10)
        
        cache.set("key1", "value1", ttl_seconds=100)
        result = cache.get_with_freshness("key1")
        
        assert result is not None
        value, is_fresh = result
        assert value == "value1"
        assert is_fresh is True  # >50% TTL remaining


class TestDataNormalization:
    """Test data normalization layer."""
    
    def test_normalize_quote(self):
        raw_data = {
            "props": {
                "stock_info": {
                    "symbol": "NABIL",
                    "full_name": "NABIL Bank",
                    "sector": "Finance"
                },
                "latestPrice": {
                    "open": 510.0,
                    "high": 525.0,
                    "low": 508.0,
                    "close": 520.0,
                    "volume": 120000,
                    "turn_over": 62400000,
                    "percent_change": 1.5
                }
            }
        }
        
        normalized = normalize_quote(raw_data)
        
        assert normalized["symbol"] == "NABIL"
        assert normalized["ohlcv"]["close"] == 520.0
        assert normalized["ohlcv"]["volume"] == 120000
        assert normalized["source"] == "nepse_official"
        assert normalized["confidence"] == 1.0
        assert "timestamp" in normalized
    
    def test_normalize_history(self):
        history_data = {
            "o": [510.0, 512.0],
            "h": [525.0, 527.0],
            "l": [508.0, 510.0],
            "c": [520.0, 522.0],
            "v": [120000, 130000],
            "d": ["2024-01-01", "2024-01-02"]
        }
        
        candles = normalize_history(history_data, "NABIL")
        
        assert len(candles) == 2
        assert candles[0]["symbol"] == "NABIL"
        assert candles[0]["ohlcv"]["close"] == 520.0
        assert candles[1]["ohlcv"]["close"] == 522.0


class TestDataQuality:
    """Test data quality validation."""
    
    def test_validate_quote_ok(self):
        quote = {
            "symbol": "NABIL",
            "timestamp": datetime.utcnow().isoformat() + "Z",
            "ohlcv": {
                "open": 510.0,
                "high": 525.0,
                "low": 508.0,
                "close": 520.0,
                "volume": 120000
            },
            "source": "nepse_official"
        }
        
        validator = DataQualityValidator()
        report = validator.validate_quote(quote)
        
        assert report["status"] == "ok"
        assert report["score"] >= 0.85
        assert len(report["warnings"]) == 0
    
    def test_validate_quote_degraded(self):
        quote = {
            "symbol": "NABIL",
            "timestamp": (datetime.utcnow() - timedelta(hours=12)).isoformat() + "Z",
            "ohlcv": {
                "open": 510.0,
                "high": 525.0,
                "low": 508.0,
                "close": 520.0,
                "volume": 50  # Low volume
            },
            "source": "cache_restored"
        }
        
        validator = DataQualityValidator()
        report = validator.validate_quote(quote)
        
        assert report["status"] in ["degraded", "invalid"]
        assert len(report["warnings"]) > 0
    
    def test_validate_history(self):
        # Chronological order: oldest first, most recent candle last (as real
        # provider data arrives and as validate_history expects).
        candles = [
            {
                "symbol": "NABIL",
                "timestamp": (datetime.utcnow() - timedelta(days=i)).isoformat() + "Z",
                "ohlcv": {
                    "open": 510.0 + i,
                    "high": 525.0 + i,
                    "low": 508.0 + i,
                    "close": 520.0 + i,
                    "volume": 120000
                }
            }
            for i in range(29, -1, -1)
        ]
        
        validator = DataQualityValidator()
        report = validator.validate_history(candles)
        
        assert report["status"] == "ok"
        assert report["candle_count"] == 30
        assert report["score"] >= 0.85


class TestUXGuidance:
    """Test UX guidance generation."""
    
    def test_empty_state_detection(self):
        guidance = GuidanceEngine.check_empty_state(None, None)
        assert guidance is not None
        assert guidance.title == "Load a Stock First"
    
    def test_input_validation_guidance(self):
        messages = GuidanceEngine.check_input_validation(
            symbol="",
            strategy="invalid",
            start_date="2024-01-01",
            end_date="2024-12-31"
        )
        
        assert len(messages) >= 2
        assert any("Symbol" in m.title for m in messages)
        assert any("Strategy" in m.title for m in messages)
    
    def test_data_quality_guidance(self):
        quality_report = {
            "status": "degraded",
            "score": 0.65,
            "warnings": ["low volume sample detected"]
        }
        
        guidance = GuidanceEngine.check_data_quality(quality_report)
        assert guidance is not None
        assert guidance.level == GuidanceLevel.WARNING
        assert "Data Quality" in guidance.title
    
    def test_workflow_guidance(self):
        messages = GuidanceEngine.check_workflow(
            has_symbol=True,
            has_history=False,
            has_strategy_selected=False
        )
        
        assert len(messages) > 0
        assert "Loading" in messages[0].title or "Step 2" in messages[0].title
    
    def test_performance_feedback_strong(self):
        result = {
            "total_return": 0.25,
            "sharpe_ratio": 1.5,
            "max_drawdown": 0.10,
            "trade_count": 15
        }
        
        feedback = GuidanceEngine.generate_performance_feedback(result)
        assert "Strong" in feedback.title or "📈" in feedback.title
    
    def test_performance_feedback_loss(self):
        result = {
            "total_return": -0.25,
            "sharpe_ratio": -0.5,
            "max_drawdown": 0.30,
            "trade_count": 10
        }
        
        feedback = GuidanceEngine.generate_performance_feedback(result)
        assert "Loss" in feedback.title or "Significant" in feedback.title


class TestCacheManager:
    """Test unified cache manager."""
    
    def test_cache_manager_memory_first(self):
        manager = CacheManager(use_persistence=False)
        
        manager.set("key1", "value1", ttl_seconds=60)
        result = manager.get_with_freshness("key1")
        
        assert result is not None
        value, is_fresh = result
        assert value == "value1"
        assert is_fresh is True
    
    def test_cache_manager_stats(self):
        manager = CacheManager(use_persistence=False, max_memory_size=10)
        
        manager.set("key1", "value1")
        manager.set("key2", "value2")
        
        stats = manager.stats()
        assert stats["memory"]["size"] == 2
        assert stats["memory"]["max_size"] == 10


class TestGuidanceToDict:
    """Test guidance message serialization."""
    
    def test_guidance_message_to_dict(self):
        from backend.ux_guidance import GuidanceMessage
        
        msg = GuidanceMessage(
            message_type=GuidanceType.EMPTY_STATE,
            level=GuidanceLevel.INFO,
            title="Test Title",
            description="Test Description",
            action_text="Test Action",
            dismissible=True
        )
        
        d = msg.to_dict()
        assert d["type"] == "empty_state"
        assert d["level"] == "info"
        assert d["title"] == "Test Title"
        assert d["dismissible"] is True


# Run tests with: pytest tests/test_upgrade_v2.py -v
if __name__ == "__main__":
    pytest.main([__file__, "-v"])
