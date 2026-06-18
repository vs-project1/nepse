from datetime import datetime, timezone
from decimal import Decimal
import json
from typing import Any, List, Dict
from sqlalchemy.orm import Session
from src.collectors.base import BaseCollector
from src.collectors.nepse_engine import NepsePlaywrightEngine
from src.database.redis import get_redis_client
from src.services.validators import validate_snapshot, ValidationError
from src.models.snapshot import MarketSnapshot
from src.repositories.market import MarketSnapshotRepository
import structlog

logger = structlog.get_logger()

# Shared persistent instance of the background Playwright engine
_shared_engine = NepsePlaywrightEngine()

class NepseLiveCollector(BaseCollector):
    def __init__(self):
        super().__init__(name="nepse_live_collector")
        self.engine = _shared_engine

    def fetch(self) -> List[Dict[str, Any]]:
        """Synchronously calls the background Playwright engine to scrape market data."""
        return self.engine.fetch_market_snapshot()

    def validate(self, raw_data: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """
        Validates raw dictionary tickers.
        Applies schema hardening to drop corrupt rows rather than crashing the pipeline run.
        """
        validated_items = []
        for item in raw_data:
            symbol = item.get("symbol", "UNKNOWN")
            try:
                ltp = Decimal(str(item.get("ltp", 0.0)))
                change = Decimal(str(item.get("change", 0.0)))
                volume = int(item.get("volume", 0))
                
                # Run validator validations
                validate_snapshot(symbol, ltp, change, volume)
                
                # Hard checks on numeric range
                if ltp <= 0 or volume < 0:
                    raise ValidationError("LTP or volume is outside valid range bounds")

                validated_items.append({
                    "symbol": symbol.strip().upper(),
                    "ltp": ltp,
                    "change": change,
                    "volume": volume
                })
            except (ValidationError, ValueError, TypeError) as e:
                logger.warn(
                    "Schema Hardener: Dropped malformed ticker record",
                    symbol=symbol,
                    item=item,
                    error=str(e)
                )
                continue
        return validated_items

    def normalize(self, validated_data: List[Dict[str, Any]]) -> List[MarketSnapshot]:
        """Maps clean dictionary data to MarketSnapshot model objects."""
        now = datetime.now(timezone.utc)
        snapshots = []
        for item in validated_data:
            snapshots.append(
                MarketSnapshot(
                    timestamp=now,
                    symbol=item["symbol"],
                    ltp=item["ltp"],
                    change=item["change"],
                    volume=item["volume"]
                )
            )
        return snapshots

    def store(self, db: Session, normalized_data: List[MarketSnapshot]) -> None:
        """Stores normalized items in PostgreSQL and caches them in Redis with the snapshot:latest:{symbol} key pattern."""
        repo = MarketSnapshotRepository(db)
        r = get_redis_client()

        for snap in normalized_data:
            try:
                # 1. Upsert to PostgreSQL (idempotent write)
                repo.upsert(snap)

                # 2. Cache latest snapshot in Redis
                redis_key = f"snapshot:latest:{snap.symbol}"
                cache_payload = {
                    "symbol": snap.symbol,
                    "timestamp": snap.timestamp.isoformat(),
                    "ltp": float(snap.ltp),
                    "change": float(snap.change),
                    "volume": snap.volume
                }
                r.set(redis_key, json.dumps(cache_payload))
            except Exception as e:
                logger.error(
                    "Failed storing market snapshot item in DB or Redis",
                    symbol=snap.symbol,
                    error=str(e)
                )
                continue
