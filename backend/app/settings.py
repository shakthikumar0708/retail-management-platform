import os
from dataclasses import dataclass

@dataclass(frozen=True)
class Settings:
    app_name: str = os.getenv("APP_NAME", "Retail Management Platform")
    app_env: str = os.getenv("APP_ENV", "development")
    database_url: str = os.getenv("DATABASE_URL", "sqlite:///./retail_demo.db")
    cors_origins: str = os.getenv("CORS_ORIGINS", "http://localhost:8080")

settings = Settings()
