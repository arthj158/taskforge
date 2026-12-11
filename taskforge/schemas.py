from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field, model_validator

from taskforge.handlers import HANDLERS

class JobCreate(BaseModel):
    task_type: str = Field(min_length=1, max_length=80, pattern=r"^[a-z][a-z0-9_]*$")
    payload: dict[str, Any] = Field(default_factory=dict)
    scheduled_at: datetime | None = None
    priority: int = Field(default=5, ge=1, le=10, description="1 is highest priority; 10 is lowest")
    max_attempts: int = Field(default=3, ge=1, le=10)
    dependencies: list[UUID] = Field(default_factory=list)
    idempotency_key: str | None = Field(default=None, max_length=200)

    @model_validator(mode="after")
    def check_payload(self) -> "JobCreate":
        if self.task_type not in HANDLERS:
            raise ValueError(f"unknown task type: {self.task_type}")
        if self.task_type == "add":
            numbers = self.payload.get("numbers")
            if not isinstance(numbers, list) or not numbers or any(
                not isinstance(value, (int, float)) or isinstance(value, bool) for value in numbers
            ):
                raise ValueError("add tasks need a non-empty 'numbers' list of numeric values")
        if self.task_type == "sleep":
            seconds = self.payload.get("seconds")
            if not isinstance(seconds, (int, float)) or isinstance(seconds, bool) or not 0 <= seconds <= 300:
                raise ValueError("sleep tasks need 'seconds' between 0 and 300")
        return self


class JobRead(BaseModel):
    id: UUID
    task_type: str
    payload: dict[str, Any]
    status: str
    priority: int
    attempts: int
    max_attempts: int
    scheduled_at: datetime
    next_attempt_at: datetime | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    dependencies: list[UUID] = Field(default_factory=list)
    result: dict[str, Any] | None
    last_error: str | None

    @classmethod
    def from_job(cls, job: Any) -> "JobRead":
        return cls(
            id=job.id,
            task_type=job.task_type,
            payload=job.payload,
            status=job.status.value,
            priority=job.priority,
            attempts=job.attempts,
            max_attempts=job.max_attempts,
            scheduled_at=job.scheduled_at,
            next_attempt_at=job.next_attempt_at,
            created_at=job.created_at,
            started_at=job.started_at,
            finished_at=job.finished_at,
            dependencies=[dependency.id for dependency in job.dependencies],
            result=job.result,
            last_error=job.last_error,
        )


class JobList(BaseModel):
    items: list[JobRead]
    limit: int
    offset: int

