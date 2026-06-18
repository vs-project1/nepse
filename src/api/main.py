from contextlib import asynccontextmanager
from fastapi import FastAPI
from src.config.settings import settings
from src.config.logging import setup_logging
from src.api.routes import router
import structlog

# Initialize logging configuration before app bootstrap
setup_logging(settings.LOG_LEVEL)
logger = structlog.get_logger()

@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("FastAPI application starting up", project=settings.PROJECT_NAME)
    yield
    logger.info("FastAPI application shutting down")

app = FastAPI(
    title=settings.PROJECT_NAME,
    openapi_url=f"{settings.API_V1_STR}/openapi.json",
    lifespan=lifespan
)

# Register endpoints
app.include_router(router, prefix=settings.API_V1_STR)
app.include_router(router)  # Register at root level too for health checks
