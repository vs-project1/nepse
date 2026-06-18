from typing import Any, Dict, List
import json
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from sqlalchemy import select
from src.database.connection import get_db
from src.database.redis import get_redis_client
from src.repositories.market import CompanyRepository
from src.collectors.live_collector import NepseLiveCollector
import structlog

logger = structlog.get_logger()
router = APIRouter()

@router.get("/health")
def health_check(db: Session = Depends(get_db)) -> Dict[str, str]:
    """Endpoint for health probes, checking database and cache connectivity."""
    db_ok = False
    redis_ok = False
    
    try:
        # Check DB
        db.execute(select(1))
        db_ok = True
    except Exception as e:
        logger.error("Healthcheck: Database unreachable", error=str(e))
        
    try:
        # Check Redis
        r = get_redis_client()
        if r.ping():
            redis_ok = True
    except Exception as e:
        logger.error("Healthcheck: Redis unreachable", error=str(e))
        
    if not db_ok or not redis_ok:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "status": "unhealthy",
                "database": "connected" if db_ok else "failed",
                "redis": "connected" if redis_ok else "failed"
            }
        )
        
    return {"status": "healthy", "database": "ok", "redis": "ok"}


@router.get("/ready")
def readiness_check(db: Session = Depends(get_db)) -> Dict[str, str]:
    """Ready check, identical to health check in bootstrap phase."""
    return health_check(db)


@router.get("/stocks")
def list_stocks(db: Session = Depends(get_db)) -> List[Dict[str, Any]]:
    """List registered companies."""
    repo = CompanyRepository(db)
    companies = repo.get_multi()
    return [
        {
            "id": c.id,
            "symbol": c.symbol,
            "name": c.name,
            "sector": c.sector,
            "listed_shares": c.listed_shares,
            "market_cap": c.market_cap
        }
        for c in companies
    ]


@router.get("/market/snapshots")
def get_latest_snapshots() -> List[Dict[str, Any]]:
    """Fetches the latest market snapshots cached in Redis."""
    try:
        r = get_redis_client()
        keys = r.keys("snapshot:latest:*")
        
        snapshots = []
        for key in keys:
            data = r.get(key)
            if data:
                snapshots.append(json.loads(data))
                
        return snapshots
    except Exception as e:
        logger.error("Failed to read snapshots from cache", error=str(e))
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to retrieve snapshot cache"
        )


@router.post("/collect/trigger", status_code=status.HTTP_202_ACCEPTED)
def trigger_collection() -> Dict[str, str]:
    """Manually triggers the market snapshot collector run."""
    collector = NepseLiveCollector()
    collector.run()
    return {"status": "triggered"}
