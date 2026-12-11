from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    database_url: str = "postgresql+psycopg://taskforge:taskforge@localhost:5432/taskforge"
    celery_broker_url: str = "amqp://taskforge:taskforge@localhost:5672/taskforge"
    redis_url: str = "redis://localhost:6379/0"
    scheduler_poll_seconds: float = 2
    worker_lease_seconds: int = 3600
    dispatch_lease_seconds: int = 60
    taskforge_log_level: str = "INFO"

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()

