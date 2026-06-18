from datetime import date, datetime
from typing import Optional, List
from sqlalchemy import select, func
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session
from src.repositories.base import BaseRepository
from src.models.company import Company
from src.models.price import DailyPrice
from src.models.snapshot import MarketSnapshot

class CompanyRepository(BaseRepository[Company]):
    def __init__(self, db: Session):
        super().__init__(Company, db)

    def get_by_symbol(self, symbol: str) -> Optional[Company]:
        return self.db.execute(
            select(Company).where(Company.symbol == symbol.upper())
        ).scalar_one_or_none()

    def upsert(self, symbol: str, name: str, sector: Optional[str] = None, 
               listed_shares: Optional[int] = None, market_cap: Optional[int] = None) -> Company:
        """Upsert company details by symbol."""
        stmt = insert(Company).values(
            symbol=symbol.upper(),
            name=name,
            sector=sector,
            listed_shares=listed_shares,
            market_cap=market_cap
        )
        # Update details if the symbol already exists
        update_dict = {
            "name": stmt.excluded.name,
            "sector": stmt.excluded.sector,
            "updated_at": datetime.now()
        }
        if listed_shares is not None:
            update_dict["listed_shares"] = stmt.excluded.listed_shares
        if market_cap is not None:
            update_dict["market_cap"] = stmt.excluded.market_cap

        stmt = stmt.on_conflict_do_update(
            index_elements=["symbol"],
            set_=update_dict
        )
        self.db.execute(stmt)
        self.db.commit()
        return self.get_by_symbol(symbol)


class DailyPriceRepository(BaseRepository[DailyPrice]):
    def __init__(self, db: Session):
        super().__init__(DailyPrice, db)

    def get_price(self, company_id: int, price_date: date) -> Optional[DailyPrice]:
        return self.db.execute(
            select(DailyPrice).where(
                (DailyPrice.company_id == company_id) & 
                (DailyPrice.date == price_date)
            )
        ).scalar_one_or_none()

    def upsert(self, price_data: DailyPrice) -> DailyPrice:
        """Upsert daily price to avoid duplicates on (company_id, date)."""
        stmt = insert(DailyPrice).values(
            company_id=price_data.company_id,
            date=price_data.date,
            open=price_data.open,
            high=price_data.high,
            low=price_data.low,
            close=price_data.close,
            volume=price_data.volume,
            turnover=price_data.turnover
        )
        stmt = stmt.on_conflict_do_update(
            constraint="uq_company_price_date",
            set_={
                "open": stmt.excluded.open,
                "high": stmt.excluded.high,
                "low": stmt.excluded.low,
                "close": stmt.excluded.close,
                "volume": stmt.excluded.volume,
                "turnover": stmt.excluded.turnover,
                "updated_at": datetime.now()
            }
        )
        self.db.execute(stmt)
        self.db.commit()
        return self.get_price(price_data.company_id, price_data.date)


class MarketSnapshotRepository(BaseRepository[MarketSnapshot]):
    def __init__(self, db: Session):
        super().__init__(MarketSnapshot, db)

    def get_snapshot(self, symbol: str, timestamp: datetime) -> Optional[MarketSnapshot]:
        return self.db.execute(
            select(MarketSnapshot).where(
                (MarketSnapshot.symbol == symbol.upper()) & 
                (MarketSnapshot.timestamp == timestamp)
            )
        ).scalar_one_or_none()

    def get_latest_snapshots(self) -> List[MarketSnapshot]:
        """Gets the latest snapshot for all symbols."""
        subq = select(
            MarketSnapshot.symbol,
            func.max(MarketSnapshot.timestamp).label("max_ts")
        ).group_by(MarketSnapshot.symbol).subquery()

        stmt = select(MarketSnapshot).join(
            subq,
            (MarketSnapshot.symbol == subq.c.symbol) &
            (MarketSnapshot.timestamp == subq.c.max_ts)
        )
        return list(self.db.execute(stmt).scalars().all())

    def upsert(self, snapshot_data: MarketSnapshot) -> MarketSnapshot:
        """Upsert market snapshot to avoid duplicates on (symbol, timestamp)."""
        stmt = insert(MarketSnapshot).values(
            timestamp=snapshot_data.timestamp,
            symbol=snapshot_data.symbol.upper(),
            ltp=snapshot_data.ltp,
            change=snapshot_data.change,
            volume=snapshot_data.volume
        )
        stmt = stmt.on_conflict_do_update(
            constraint="uq_snapshot_symbol_timestamp",
            set_={
                "ltp": stmt.excluded.ltp,
                "change": stmt.excluded.change,
                "volume": stmt.excluded.volume,
                "updated_at": datetime.now()
            }
        )
        self.db.execute(stmt)
        self.db.commit()
        return self.get_snapshot(snapshot_data.symbol, snapshot_data.timestamp)
