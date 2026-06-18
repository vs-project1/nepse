from datetime import datetime
from decimal import Decimal
from sqlalchemy import BigInteger, DateTime, Numeric, UniqueConstraint, Index, func
from sqlalchemy.orm import Mapped, mapped_column
from src.database.connection import Base

class MarketSnapshot(Base):
    __tablename__ = "market_snapshots"

    id: Mapped[int] = mapped_column(primary_key=True)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    symbol: Mapped[str] = mapped_column(nullable=False)
    ltp: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    change: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    volume: Mapped[int] = mapped_column(BigInteger, nullable=False)

    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())

    # Constraints and indices
    __table_args__ = (
        UniqueConstraint("symbol", "timestamp", name="uq_snapshot_symbol_timestamp"),
        Index("ix_snapshots_symbol_timestamp", "symbol", "timestamp"),
    )
