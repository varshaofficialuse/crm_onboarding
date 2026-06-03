from functools import lru_cache
from typing import Literal
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class DatabaseSettings(BaseSettings):
    url: str = Field(default="postgresql+asyncpg://crm:crm@postgres:5432/crm", alias="DATABASE_URL")
    test_url: str = Field(default="sqlite+aiosqlite:///:memory:", alias="TEST_DATABASE_URL")
    pool_size: int = Field(default=10, alias="DATABASE_POOL_SIZE")
    max_overflow: int = Field(default=20, alias="DATABASE_MAX_OVERFLOW")
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", populate_by_name=True)


class RedisSettings(BaseSettings):
    url: str = Field(default="redis://redis:6379/0", alias="REDIS_URL")
    lock_ttl_seconds: int = Field(default=300, alias="LOCK_TTL_SECONDS")
    idempotency_ttl_seconds: int = Field(default=86400, alias="IDEMPOTENCY_TTL_SECONDS")
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", populate_by_name=True)


class CelerySettings(BaseSettings):
    broker_url: str = Field(default="redis://redis:6379/1", alias="CELERY_BROKER_URL")
    result_backend: str = Field(default="redis://redis:6379/2", alias="CELERY_RESULT_BACKEND")
    task_always_eager: bool = Field(default=False, alias="CELERY_TASK_ALWAYS_EAGER")
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", populate_by_name=True)


class StorageSettings(BaseSettings):
    adapter: Literal["local", "s3"] = Field(default="local", alias="STORAGE_ADAPTER")
    local_path: str = Field(default="uploads", alias="STORAGE_LOCAL_PATH")
    max_attachment_size_mb: int = Field(default=10, alias="MAX_ATTACHMENT_SIZE_MB")
    allowed_mime_types: str = Field(
        default="application/pdf,image/jpeg,image/png", alias="ALLOWED_MIME_TYPES"
    )
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", populate_by_name=True)

    @property
    def allowed_mimes(self) -> list[str]:
        return [m.strip() for m in self.allowed_mime_types.split(",") if m.strip()]


class Settings(BaseSettings):
    app_name: str = Field(default="crm-onboarding", alias="APP_NAME")
    environment: str = Field(default="local", alias="ENVIRONMENT")
    debug: bool = Field(default=True, alias="DEBUG")
    api_prefix: str = Field(default="/api/v1", alias="API_PREFIX")
    rate_limit_rps: int = Field(default=10, alias="RATE_LIMIT_RPS")
    sla_hours: int = Field(default=24, alias="SLA_HOURS")
    vip_domains: str = Field(default="", alias="VIP_DOMAINS")
    webhook_url: str = Field(default="", alias="WEBHOOK_URL")
    # PROD-01: Optional API key for admin endpoint protection
    # Empty string = auth disabled (dev mode); set a strong secret in production
    admin_api_key: str = Field(default="", alias="ADMIN_API_KEY")
    database: DatabaseSettings = DatabaseSettings()
    redis: RedisSettings = RedisSettings()
    celery: CelerySettings = CelerySettings()
    storage: StorageSettings = StorageSettings()
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", populate_by_name=True)

    @property
    def vip_domain_list(self) -> list[str]:
        return [d.strip().lower() for d in self.vip_domains.split(",") if d.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
