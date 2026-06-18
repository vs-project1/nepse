from typing import Literal
from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    ENVIRONMENT: Literal["development", "production", "testing"] = "development"
    DATABASE_URL: str = "postgresql://postgres:postgrespassword@localhost:5432/nepse_dev"
    REDIS_URL: str = "redis://localhost:6379/0"
    LOG_LEVEL: str = "info"
    
    # API Settings
    PROJECT_NAME: str = "NEPSE Data Platform"
    API_V1_STR: str = "/api/v1"

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

settings = Settings()
