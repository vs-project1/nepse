from decimal import Decimal
import pytest
from src.services.validators import validate_ohlcv, validate_snapshot, ValidationError
from src.collectors.snapshots import MarketSnapshotCollector
from src.models.snapshot import MarketSnapshot

def test_validate_ohlcv_success():
    # Valid OHLC
    validate_ohlcv(
        open_val=Decimal("100.00"),
        high_val=Decimal("105.00"),
        low_val=Decimal("95.00"),
        close_val=Decimal("102.00"),
        volume=1000,
        turnover=Decimal("100000.00")
    )

def test_validate_ohlcv_negative_price():
    with pytest.raises(ValidationError, match="must be positive"):
        validate_ohlcv(
            open_val=Decimal("-10.00"),
            high_val=Decimal("105.00"),
            low_val=Decimal("95.00"),
            close_val=Decimal("102.00"),
            volume=1000,
            turnover=Decimal("100000.00")
        )

def test_validate_ohlcv_inconsistent_high():
    with pytest.raises(ValidationError, match="cannot be less than Open"):
        validate_ohlcv(
            open_val=Decimal("100.00"),
            high_val=Decimal("99.00"), # High < Open
            low_val=Decimal("95.00"),
            close_val=Decimal("98.00"),
            volume=1000,
            turnover=Decimal("100000.00")
        )

def test_validate_snapshot_invalid_symbol():
    with pytest.raises(ValidationError, match="Invalid symbol format"):
        validate_snapshot(
            symbol="A",  # Too short
            ltp=Decimal("100.00"),
            change=Decimal("2.00"),
            volume=100
        )

def test_collector_pipeline(mock_db, mock_redis):
    collector = MarketSnapshotCollector()
    
    # 1. Fetch
    raw_data = collector.fetch()
    assert len(raw_data) > 0
    assert raw_data[0]["symbol"] == "NABIL"
    
    # 2. Validate
    validated_data = collector.validate(raw_data)
    assert len(validated_data) == len(raw_data)
    
    # 3. Normalize
    normalized_data = collector.normalize(validated_data)
    assert len(normalized_data) == len(raw_data)
    assert isinstance(normalized_data[0], MarketSnapshot)
    assert normalized_data[0].symbol == "NABIL"
    assert normalized_data[0].ltp == Decimal("450.50")
