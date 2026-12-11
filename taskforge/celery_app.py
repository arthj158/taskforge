from celery import Celery

from taskforge.config import settings

celery = Celery("taskforge", broker=settings.celery_broker_url)
celery.conf.update(
    result_backend=settings.redis_url,
    result_expires=86400,
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    task_track_started=True,
    broker_connection_retry_on_startup=True,
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    broker_transport_options={"visibility_timeout": 7200},
    task_routes={"taskforge.execute_job": {"queue": "jobs"}},
)

# Importing the worker module registers the task with Celery.
import taskforge.worker_tasks  # noqa: E402, F401

