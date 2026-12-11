from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from uuid import UUID

from fastapi import Depends, FastAPI, HTTPException, Query, status
from fastapi.staticfiles import StaticFiles
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from taskforge.database import create_tables, get_session
from taskforge.models import Job, JobStatus, WorkerHeartbeat, utcnow
from taskforge.schemas import JobCreate, JobList, JobRead


@asynccontextmanager
async def lifespan(_: FastAPI):
    create_tables()
    yield


app = FastAPI(
    title="TaskForge",
    description="Schedule and monitor background jobs across Python workers.",
    version="0.1.0",
    lifespan=lifespan,
)


@app.get("/health")
def health(session: Session = Depends(get_session)) -> dict[str, str]:
    session.execute(text("SELECT 1"))
    return {"status": "ok"}


@app.post("/jobs", response_model=JobRead, status_code=status.HTTP_201_CREATED)
def create_job(request: JobCreate, session: Session = Depends(get_session)) -> JobRead:
    if request.scheduled_at is None:
        scheduled_at = utcnow()
    elif request.scheduled_at.tzinfo is None:
        raise HTTPException(status_code=422, detail="scheduled_at must include a timezone")
    else:
        scheduled_at = request.scheduled_at.astimezone(timezone.utc)

    if request.idempotency_key:
        existing = session.scalar(
            select(Job).where(Job.idempotency_key == request.idempotency_key)
        )
        if existing is not None:
            return JobRead.from_job(existing)

    dependencies = []
    if request.dependencies:
        dependencies = session.scalars(
            select(Job).where(Job.id.in_(set(request.dependencies)))
        ).all()
        found = {job.id for job in dependencies}
        missing = set(request.dependencies) - found
        if missing:
            raise HTTPException(
                status_code=404,
                detail=f"Unknown dependency job IDs: {', '.join(map(str, sorted(missing)))}",
            )

    job = Job(
        task_type=request.task_type,
        payload=request.payload,
        priority=request.priority,
        max_attempts=request.max_attempts,
        scheduled_at=scheduled_at,
        idempotency_key=request.idempotency_key,
        dependencies=dependencies,
    )
    session.add(job)
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        if request.idempotency_key:
            existing = session.scalar(
                select(Job).where(Job.idempotency_key == request.idempotency_key)
            )
            if existing is not None:
                return JobRead.from_job(existing)
        raise HTTPException(status_code=409, detail="Could not save this job")
    session.refresh(job)
    return JobRead.from_job(job)


@app.get("/jobs", response_model=JobList)
def list_jobs(
    status_filter: JobStatus | None = Query(default=None, alias="status"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    session: Session = Depends(get_session),
) -> JobList:
    statement = select(Job).order_by(Job.created_at.desc()).limit(limit).offset(offset)
    if status_filter is not None:
        statement = statement.where(Job.status == status_filter)
    jobs = session.scalars(statement).all()
    return JobList(items=[JobRead.from_job(job) for job in jobs], limit=limit, offset=offset)


@app.get("/jobs/{job_id}", response_model=JobRead)
def get_job(job_id: UUID, session: Session = Depends(get_session)) -> JobRead:
    job = session.get(Job, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")
    return JobRead.from_job(job)


@app.post("/jobs/{job_id}/cancel", response_model=JobRead)
def cancel_job(job_id: UUID, session: Session = Depends(get_session)) -> JobRead:
    job = session.scalar(select(Job).where(Job.id == job_id).with_for_update())
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")
    if job.status not in (JobStatus.QUEUED, JobStatus.DISPATCHED):
        raise HTTPException(status_code=409, detail=f"A {job.status.value} job cannot be cancelled")
    job.status = JobStatus.CANCELLED
    job.finished_at = utcnow()
    job.dispatch_expires_at = None
    session.commit()
    session.refresh(job)
    return JobRead.from_job(job)


@app.get("/analytics")
def analytics(session: Session = Depends(get_session)) -> dict:
    counts = session.execute(
        select(Job.status, func.count(Job.id)).group_by(Job.status)
    ).all()
    completed = session.execute(
        select(Job.task_type, Job.started_at, Job.finished_at).where(
            Job.status == JobStatus.SUCCEEDED,
            Job.started_at.is_not(None),
            Job.finished_at.is_not(None),
        )
    ).all()
    durations: dict[str, list[float]] = {}
    for task_type, started_at, finished_at in completed:
        durations.setdefault(task_type, []).append((finished_at - started_at).total_seconds())
    runtimes = [seconds for values in durations.values() for seconds in values]
    average_runtime = sum(runtimes) / len(runtimes) if runtimes else None
    return {
        "jobs_by_status": {job_status.value: count for job_status, count in counts},
        "average_success_seconds": round(float(average_runtime), 3) if average_runtime is not None else None,
        "average_success_seconds_by_type": {
            task_type: round(sum(seconds) / len(seconds), 3)
            for task_type, seconds in durations.items()
        },
    }


@app.get("/workers")
def workers(session: Session = Depends(get_session)) -> dict:
    now = utcnow()
    rows = session.scalars(
        select(WorkerHeartbeat).order_by(WorkerHeartbeat.last_seen_at.desc())
    ).all()
    return {
        "workers": [
            {
                "worker_id": row.worker_id,
                "last_seen_at": row.last_seen_at,
                "healthy": (now - row.last_seen_at).total_seconds() < 30,
            }
            for row in rows
        ]
    }


app.mount(
    "/",
    StaticFiles(directory=Path(__file__).parent / "static", html=True),
    name="frontend",
)

