from datetime import datetime
from typing import Optional
from sqlalchemy import select
from sqlalchemy.orm import Session
from src.repositories.base import BaseRepository
from src.models.run import CollectorRun

class CollectorRunRepository(BaseRepository[CollectorRun]):
    def __init__(self, db: Session):
        super().__init__(CollectorRun, db)

    def start_run(self, collector_name: str) -> CollectorRun:
        """Logs the start of a collector run."""
        run = CollectorRun(
            collector_name=collector_name,
            status="running",
            started_at=datetime.now()
        )
        return self.create(run)

    def complete_run(self, run_id: int, status: str, error_message: Optional[str] = None) -> Optional[CollectorRun]:
        """Logs the completion of a collector run (success or failed)."""
        run = self.get(run_id)
        if run:
            run.status = status
            run.finished_at = datetime.now()
            run.error_message = error_message
            self.db.commit()
            self.db.refresh(run)
        return run
