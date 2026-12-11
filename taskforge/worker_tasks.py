import logging
import os
import socket
import threading
import time
from datetime import timedelta
from uuid import UUID

from celery.signals import worker_ready
from sqlalchemy import select

from taskforge.celery_app import celery
from taskforge.config import settings
from taskforge.database import SessionLocal
from taskforge.handlers import HANDLERS
from taskforge.models import Job, JobStatus, WorkerHeartbeat, utcnow

logger = logging.getLogger(__name__)
_heartbeat_started = False


def _record_heartbeat() -> None:
    worker_id = f"{socket.gethostname()}:{os.getpid()}"
    while True:
        try:
            with SessionLocal.begin() as session:
                row = session.get(WorkerHeartbeat, worker_id)
                if row is None:
                    session.add(WorkerHeartbeat(worker_id=worker_id, last_seen_at=utcnow()))
                else:
                    row.last_seen_at = utcnow()
        except Exception:
            logger.exception("Could not update the worker heartbeat")
        time.sleep(10)


@worker_ready.connect
def start_heartbeat(**_: object) -> None:
    global _heartbeat_started
    if not _heartbeat_started:
        thread = threading.Thread(target=_record_heartbeat, daemon=True, name="taskforge-heartbeat")
        thread.start()
        _heartbeat_started = True


@celery.task(name="taskforge.execute_job", acks_late=True)
def execute_job(job_id: str) -> dict:
    with SessionLocal.begin() as session:
        job = session.scalar(select(Job).where(Job.id == UUID(job_id)).with_for_update())
        if job is None or job.status != JobStatus.DISPATCHED:
            return {"job_id": job_id, "status": "ignored"}
        job.status = JobStatus.RUNNING
        job.attempts += 1
        attempt = job.attempts
        job.started_at = job.started_at or utcnow()
        job.lease_expires_at = utcnow() + timedelta(seconds=settings.worker_lease_seconds)
        task_type = job.task_type
        payload = dict(job.payload)

    try:
        result = HANDLERS[task_type](payload)
    except Exception as exc:
        logger.exception("Job %s failed on attempt %s", job_id, attempt)
        with SessionLocal.begin() as session:
            job = session.scalar(select(Job).where(Job.id == UUID(job_id)).with_for_update())
            if job is None or job.status != JobStatus.RUNNING:
                outcome = "ignored"
            else:
                job.last_error = f"{type(exc).__name__}: {exc}"[:4000]
                job.lease_expires_at = None
                if job.attempts < job.max_attempts:
                    delay = min(2 ** job.attempts, 300)
                    job.next_attempt_at = utcnow() + timedelta(seconds=delay)
                    job.scheduled_at = job.next_attempt_at
                    job.status = JobStatus.QUEUED
                    outcome = "retrying"
                else:
                    job.status = JobStatus.FAILED
                    job.finished_at = utcnow()
                    outcome = "failed"
        return {"job_id": job_id, "status": outcome}

    saved = False
    with SessionLocal.begin() as session:
        job = session.scalar(select(Job).where(Job.id == UUID(job_id)).with_for_update())
        if job is not None and job.status == JobStatus.RUNNING:
            job.status = JobStatus.SUCCEEDED
            job.result = result
            job.last_error = None
            job.lease_expires_at = None
            job.finished_at = utcnow()
            saved = True
    outcome = "succeeded" if saved else "ignored"
    return {"job_id": job_id, "status": outcome, "result": result if saved else None}

