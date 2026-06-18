import os
import signal
import sys
from alembic.config import Config
from alembic import command
from apscheduler.schedulers.blocking import BlockingScheduler
from src.config.settings import settings
from src.config.logging import setup_logging
from src.collectors.live_collector import NepseLiveCollector, _shared_engine
import structlog

# Setup JSON logging
setup_logging(settings.LOG_LEVEL)
logger = structlog.get_logger()

def run_migrations() -> None:
    """Runs Alembic migrations programmatically on startup."""
    logger.info("Running database migrations...")
    try:
        alembic_cfg = Config("alembic.ini")
        command.upgrade(alembic_cfg, "head")
        logger.info("Database migrations completed successfully")
    except Exception as e:
        logger.error("Failed to run database migrations", error=str(e), exc_info=True)
        sys.exit(1)

def run_collector() -> None:
    """Invokes the live NEPSE collector job synchronously."""
    collector = NepseLiveCollector()
    collector.run()

def main() -> None:
    # 1. Run migrations before starting
    run_migrations()

    # 2. Setup scheduler
    scheduler = BlockingScheduler()
    # Schedule to run every 30 seconds
    scheduler.add_job(run_collector, 'interval', seconds=30, id='nepse_live_job')

    # Handle termination signals and execute clean browser engine shutdowns
    def shutdown_handler(signum, frame):
        logger.info("Shutdown signal received. Stopping scheduler...")
        try:
            scheduler.shutdown()
        except Exception as e:
            logger.debug("Scheduler shutdown info", error=str(e))
        
        # Shutdown persistent browser session
        logger.info("Shutting down Playwright browser engine...")
        _shared_engine.shutdown()
        
        logger.info("Shutdown process finished successfully. Exiting worker.")
        sys.exit(0)

    signal.signal(signal.SIGINT, shutdown_handler)
    signal.signal(signal.SIGTERM, shutdown_handler)

    logger.info("Starting background worker scheduler. Running nepse_live_job every 30 seconds.")
    try:
        scheduler.start()
    except (KeyboardInterrupt, SystemExit):
        # Fallback shutdown
        _shared_engine.shutdown()

if __name__ == "__main__":
    main()
