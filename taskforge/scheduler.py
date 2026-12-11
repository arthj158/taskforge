import logging
import time
from datetime import timedelta

from sqlalchemy import or_, select

from taskforge.celery_app import celery
from taskforge.config import settings
from taskforge.database import SessionLocal
from taskforge.models import Job, JobStatus, utcnow
from taskforge import worker_tasks  # noqa: F401 - register the Celery task

logger = logging.getLogger(__name__)


def recover_expired_jobs(session) -> None:
    now = utcnow()
    expired_workers = session.scalars(
        select(Job)
        .where(Job.status == JobStatus.RUNNING, Job.lease_expires_at < now)
        .with_for_update(skip_locked=True)
    ).all()
    for job in expired_workers:
        job.last_error = "Worker lease expired before the job completed."
        job.lease_expires_at = None
        if job.attempts < job.max_attempts:
            job.status = JobStatus.QUEUED
            job.scheduled_at = now
        else:
            job.status = JobStatus.FAILED
            job.finished_at = now

    expired_dispatches = session.scalars(
        select(Job)
        .where(Job.status == JobStatus.DISPATCHED, Job.dispatch_expires_at < now)
        .with_for_update(skip_locked=True)
    ).all()
    for job in expired_dispatches:
        job.status = JobStatus.QUEUED
        job.dispatch_expires_at = None
        job.scheduled_at = now


def dispatch_ready_jobs(batch_size: int = 50) -> int:
    now = utcnow()
    job_ids: list[str] = []
    with SessionLocal.begin() as session:
        recover_expired_jobs(session)
        candidates = session.scalars(
            select(Job)
            .where(
                Job.status == JobStatus.QUEUED,
                Job.scheduled_at <= now,
                or_(Job.next_attempt_at.is_(None), Job.next_attempt_at <= now),
            )
            .order_by(Job.priority.asc(), Job.scheduled_at.asc(), Job.created_at.asc())
            .limit(batch_size)
            .with_for_update(skip_locked=True)
        ).all()

        for job in candidates:
            states = [dependency.status for dependency in job.dependencies]
            if any(state in (JobStatus.FAILED, JobStatus.CANCELLED) for state in states):
                job.status = JobStatus.FAILED
                job.last_error = "A prerequisite job failed or was cancelled."
                job.finished_at = now
                continue
            if any(state != JobStatus.SUCCEEDED for state in states):
                continue
            job.status = JobStatus.DISPATCHED
            job.dispatch_expires_at = now + timedelta(seconds=settings.dispatch_lease_seconds)
            job_ids.append(str(job.id))

    dispatched = 0
    for job_id in job_ids:
        try:
            celery.send_task("taskforge.execute_job", args=[job_id], queue="jobs")
            dispatched += 1
        except Exception:
            logger.exception("Could not dispatch job %s; it will be retried", job_id)
            with SessionLocal.begin() as session:
                job = session.get(Job, job_id)
                if job is not None and job.status == JobStatus.DISPATCHED:
                    job.status = JobStatus.QUEUED
                    job.dispatch_expires_at = None
    return dispatched


def run_scheduler() -> None:
    logger.info("TaskForge scheduler started")
    while True:
        try:
            dispatch_ready_jobs()
        except Exception:
            logger.exception("Scheduler iteration failed")
        time.sleep(settings.scheduler_poll_seconds)


if __name__ == "__main__":
    logging.basicConfig(level=settings.taskforge_log_level)
    run_scheduler()

