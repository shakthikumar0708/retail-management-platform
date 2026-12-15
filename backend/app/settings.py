import os
from dataclasses import dataclass
from dotenv import load_dotenv

# Load repository-root .env for local runs; production secrets should be injected by the host.
load_dotenv()


@dataclass(frozen=True)
class Settings:
    app_name: str = os.getenv("APP_NAME", "Retail Management Platform")
    app_env: str = os.getenv("APP_ENV", "development").lower()
    database_url: str = os.getenv("DATABASE_URL", "sqlite:///./retail_demo.db")
    jwt_secret_key: str = os.getenv("JWT_SECRET_KEY", "")
    jwt_issuer: str = os.getenv("JWT_ISSUER", "retail-management-platform")
    jwt_audience: str = os.getenv("JWT_AUDIENCE", "retail-management-platform-api")
    access_token_ttl_minutes: int = int(os.getenv("ACCESS_TOKEN_TTL_MINUTES", "20"))
    refresh_session_ttl_days: int = int(os.getenv("REFRESH_SESSION_TTL_DAYS", "30"))
    cors_origins: tuple[str, ...] = tuple(
        item.strip() for item in os.getenv("CORS_ORIGINS", "http://localhost:8080").split(",") if item.strip()
    )
    trusted_hosts: tuple[str, ...] = tuple(
        item.strip() for item in os.getenv("TRUSTED_HOSTS", "localhost,127.0.0.1,testserver").split(",") if item.strip()
    )
    rate_limit_storage_uri: str = os.getenv("RATE_LIMIT_STORAGE_URI", "memory://")
    trust_proxy_headers: bool = os.getenv("TRUST_PROXY_HEADERS", "false").lower() in {"true", "1", "yes"}

    def validate(self) -> None:
        if len(self.jwt_secret_key) < 64 or any(char not in "0123456789abcdefABCDEF" for char in self.jwt_secret_key):
            raise RuntimeError("JWT_SECRET_KEY must be at least 64 hexadecimal characters from a cryptographically secure random generator.")
        if not 1 <= self.access_token_ttl_minutes <= 60:
            raise RuntimeError("ACCESS_TOKEN_TTL_MINUTES must be between 1 and 60.")
        if not 1 <= self.refresh_session_ttl_days <= 90:
            raise RuntimeError("REFRESH_SESSION_TTL_DAYS must be between 1 and 90.")
        if self.app_env == "production":
            if self.database_url.startswith("sqlite"):
                raise RuntimeError("SQLite is not permitted in production. Configure PostgreSQL.")
            if not any(marker in self.database_url.lower() for marker in ("sslmode=require", "sslmode=verify-ca", "sslmode=verify-full")):
                raise RuntimeError("Production PostgreSQL DATABASE_URL must enable TLS with sslmode=require or stronger.")
            if not self.cors_origins or "*" in self.cors_origins:
                raise RuntimeError("Production CORS must list explicit trusted HTTPS origins.")
            if any(not origin.startswith("https://") for origin in self.cors_origins):
                raise RuntimeError("Production CORS origins must use HTTPS.")
            if not self.trusted_hosts or "*" in self.trusted_hosts:
                raise RuntimeError("Production TRUSTED_HOSTS must list explicit hostnames.")
            if not self.rate_limit_storage_uri.startswith("rediss://"):
                raise RuntimeError("Production rate limiting must use Redis over TLS (rediss://).")
            if not self.trust_proxy_headers:
                raise RuntimeError("Enable TRUST_PROXY_HEADERS only when the API is reachable exclusively through a trusted reverse proxy.")


settings = Settings()
