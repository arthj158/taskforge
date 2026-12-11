from functools import lru_cache
from urllib.parse import quote

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    database_url: str = "postgresql+psycopg://taskforge:taskforge@localhost:5432/taskforge"
    database_schema: str | None = None
    celery_broker_url: str = "amqp://taskforge:taskforge@localhost:5672/taskforge"
    celery_broker_host: str | None = None
    celery_broker_user: str = "taskforge"
    celery_broker_password: str | None = None
    celery_broker_vhost: str = "taskforge"
    redis_url: str = "redis://localhost:6379/0"
    scheduler_poll_seconds: float = 2
    worker_lease_seconds: int = 3600
    dispatch_lease_seconds: int = 60
    taskforge_log_level: str = "INFO"

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    @property
    def broker_url(self) -> str:
        if self.celery_broker_host is None:
            return self.celery_broker_url

        password = quote(self.celery_broker_password or "", safe="")
        vhost = quote(self.celery_broker_vhost, safe="")
        user = quote(self.celery_broker_user, safe="")
        return f"amqp://{user}:{password}@{self.celery_broker_host}:5672/{vhost}"

    @property
    def sqlalchemy_database_url(self) -> str:
        if self.database_url.startswith("postgresql://"):
            return self.database_url.replace("postgresql://", "postgresql+psycopg://", 1)
        return self.database_url


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()

