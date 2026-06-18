from datetime import datetime, timezone
from decimal import Decimal
import json
from typing import Any, List, Dict
from sqlalchemy.orm import Session
from src.collectors.base import BaseCollector
from src.database.redis import get_redis_client
from src.services.validators import validate_snapshot
from src.models.snapshot import MarketSnapshot
from src.repositories.market import MarketSnapshotRepository

class MarketSnapshotCollector(BaseCollector):
    def __init__(self):
        super().__init__(name="market_snapshot_collector")

    def fetch(self) -> List[Dict[str, Any]]:
        """Simulates fetching real-time market data from NEPSE."""
        # In production, this would make an HTTP request to NEPSE API/scraped source.
        # We simulate a response with standard stock ticker fields.
        return [
            {"symbol": "NABIL", "ltp": 450.50, "change": 2.50, "volume": 12500},
            {"symbol": "NICA", "ltp": 612.00, "change": -3.50, "volume": 8430},
            {"symbol": "UPPER", "ltp": 320.10, "change": 1.10, "volume": 22100},
            {"symbol": "SHL", "ltp": 285.00, "change": 0.00, "volume": 1500},
        ]

    def validate(self, raw_data: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Validates snapshot entries using our explicit validator module."""
        validated_items = []
        for item in raw_data:
            validate_snapshot(
                symbol=item["symbol"],
                ltp=Decimal(str(item["ltp"])),
                change=Decimal(str(item["change"])),
                volume=item["volume"]
            )
            validated_items.append(item)
        return validated_items

    def normalize(self, validated_data: List[Dict[str, Any]]) -> List[MarketSnapshot]:
        """Converts raw validated dicts to MarketSnapshot database models."""
        now = datetime.now(timezone.utc)
        snapshots = []
        for item in validated_data:
            snapshots.append(
                MarketSnapshot(
                    timestamp=now,
                    symbol=item["symbol"].upper(),
                    ltp=Decimal(str(item["ltp"])),
                    change=Decimal(str(item["change"])),
                    volume=item["volume"]
                )
            )
        return snapshots

    def store(self, db: Session, normalized_data: List[MarketSnapshot]) -> None:
        """Stores normalized snapshots in PostgreSQL and caches them in Redis."""
        repo = MarketSnapshotRepository(db)
        r = get_redis_client()
        
        for snap in normalized_data:
            # 1. Write to PostgreSQL using upsert (idempotent)
            repo.upsert(snap)
            
            # 2. Cache latest snapshot in Redis as JSON
            redis_key = f"snapshot:latest:{snap.symbol}"
            cache_payload = {
                "symbol": snap.symbol,
                "timestamp": snap.timestamp.isoformat(),
                "ltp": float(snap.ltp),
                "change": float(snap.change),
                "volume": snap.volume
            }
            r.set(redis_key, json.dumps(cache_payload))
