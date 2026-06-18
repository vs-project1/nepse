import abc
import time
from typing import Any
from sqlalchemy.orm import Session
from src.database.connection import SessionLocal
from src.database.redis import redis_lock
from src.repositories.runs import CollectorRunRepository
import structlog

logger = structlog.get_logger()

class BaseCollector(abc.ABC):
    def __init__(self, name: str, max_retries: int = 3, backoff_factor: float = 2.0):
        self.name = name
        self.max_retries = max_retries
        self.backoff_factor = backoff_factor

    @abc.abstractmethod
    def fetch(self) -> Any:
        """Fetches raw market data from the source synchronously."""
        pass

    @abc.abstractmethod
    def validate(self, raw_data: Any) -> Any:
        """Validates the raw data schema and integrity."""
        pass

    @abc.abstractmethod
    def normalize(self, validated_data: Any) -> Any:
        """Normalizes validated data into database-ready formats."""
        pass

    @abc.abstractmethod
    def store(self, db: Session, normalized_data: Any) -> None:
        """Saves normalized data into the database."""
        pass

    def run(self) -> None:
        """Orchestrates the lifecycle of the collection process synchronously."""
        log = logger.bind(collector=self.name)
        log.info("Starting collector run")

        # 1. Acquire Redis lock to avoid duplicate runs
        with redis_lock(self.name) as acquired:
            if not acquired:
                log.warn("Collector is already running, skipping this run")
                return

            db = SessionLocal()
            run_repo = CollectorRunRepository(db)
            
            # 2. Track run in database
            run_record = run_repo.start_run(self.name)
            
            try:
                # 3. Fetch with retry
                raw_data = self._fetch_with_retry()
                
                # 4. Validate
                log.debug("Validating data")
                validated_data = self.validate(raw_data)
                
                # 5. Normalize
                log.debug("Normalizing data")
                normalized_data = self.normalize(validated_data)
                
                # 6. Store
                log.debug("Storing data")
                self.store(db, normalized_data)
                
                # 7. Complete run tracking
                run_repo.complete_run(run_record.id, "success")
                log.info("Collector run completed successfully")
                
            except Exception as e:
                log.error("Collector run failed", error=str(e), exc_info=True)
                run_repo.complete_run(run_record.id, "failed", error_message=str(e))
            finally:
                db.close()

    def _fetch_with_retry(self) -> Any:
        """Fetches data with exponential backoff retry logic synchronously."""
        retries = 0
        delay = 1.0
        
        while retries <= self.max_retries:
            try:
                return self.fetch()
            except Exception as e:
                retries += 1
                if retries > self.max_retries:
                    logger.error("Fetch stage failed permanently", collector=self.name, max_retries=self.max_retries)
                    raise e
                
                logger.warn(
                    "Fetch stage failed, retrying...",
                    collector=self.name,
                    retry=retries,
                    delay=delay,
                    error=str(e)
                )
                time.sleep(delay)
                delay *= self.backoff_factor
