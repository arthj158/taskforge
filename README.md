# TaskForge

TaskForge is a small distributed job scheduler written in Python. It accepts jobs over a REST API, stores their state in PostgreSQL, and dispatches ready work through RabbitMQ to Celery workers. Redis stores Celery's short-lived task results; PostgreSQL remains the source of truth for job state.

## Start the services

1. Install Docker Desktop and make sure it is running.
2. In PowerShell, change to the project folder, copy the example settings, and start the services:

   ```powershell
   Set-Location "$HOME\OneDrive\Documents\taskforge"
   Copy-Item .env.example .env
   docker compose up --build
   ```

The TaskForge dashboard is available at <http://localhost:8000>. Open <http://localhost:8000/docs> for the interactive API. RabbitMQ's management page is at <http://localhost:15672> (`taskforge` / `taskforge`).

## Deploy to Render

The repository includes a `render.yaml` Blueprint for Render's free tier. It runs the API, one Celery worker, and the scheduler in a single web service, with free Render Key Value (Redis) as the Celery broker and result backend. It uses the existing `linkly-db` Postgres instance with a separate `taskforge` schema, keeping TaskForge tables apart from Linkly's tables.

Free services sleep while idle, so scheduled jobs will pause when the web service is asleep and resume after it wakes. Free Postgres expires after 30 days, and free Key Value does not persist data. Use the local Docker Compose setup or paid, separate services for an always-on deployment with persistent queues and database storage. See [Render's Blueprint reference](https://render.com/docs/blueprint-spec) for current free-tier details.

## Try it

Create an addition job:

```powershell
Invoke-RestMethod -Method Post -Uri http://localhost:8000/jobs `
  -ContentType 'application/json' `
  -Body '{"task_type":"add","payload":{"numbers":[4,8,15]},"priority":2,"max_attempts":3}'
```

Schedule work for a specific time (include a timezone):

```json
{
  "task_type": "echo",
  "payload": {"message": "Run this later"},
  "scheduled_at": "2026-12-12T09:30:00+05:30"
}
```

Current example task types are `echo`, `add`, and `sleep`. Add application work by writing a handler in `taskforge/handlers.py` and registering its name in `HANDLERS`. Job payloads are JSON and handlers should be safe to retry: a worker can lose its lease after completing an external side effect but before saving the result.

## API overview

| Method | Path | Purpose |
| --- | --- | --- |
| `POST` | `/jobs` | Create a job, optionally scheduled, prioritized, retried, and dependent on earlier jobs |
| `GET` | `/jobs` | List recent jobs; filter with `?status=queued` |
| `GET` | `/jobs/{id}` | Read a job and its prerequisite IDs |
| `POST` | `/jobs/{id}/cancel` | Cancel a queued or dispatched job |
| `GET` | `/analytics` | Counts by status and average successful runtime per task type |
| `GET` | `/workers` | Worker heartbeat status |
| `GET` | `/health` | API and database health |

The dashboard shows queue counts, recent job status, and worker heartbeats. Use **Create job** to submit an `echo`, `add`, or `sleep` task. The job list refreshes automatically every five seconds.

## Benchmark

With TaskForge running, execute the repeatable local benchmark:

```powershell
python -u scripts\benchmark.py --jobs 100
```

The script validates task results and reports throughput, enqueue time, queue-to-completion latency, observed concurrency, dependency ordering, and idempotency. The recorded run is in [reports/benchmark-2026-12-11.md](reports/benchmark-2026-12-11.md); its resume bullet is specific to that local test configuration.

Priority is 1 (highest) through 10 (lowest). Dependencies only release after every prerequisite succeeds. If a prerequisite fails or is cancelled, its dependent job fails with an explanatory error. Retries use exponential backoff capped at five minutes. PostgreSQL row locks let multiple scheduler instances claim different jobs safely. Worker and dispatch leases recover work after a process disappears.

## Local development

Python 3.11 or newer is required. Start PostgreSQL, RabbitMQ, and Redis, then install and run:

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -e .
uvicorn taskforge.api:app --reload
```

In separate terminals, run a worker and scheduler:

```powershell
celery -A taskforge.celery_app:celery worker --loglevel=INFO --concurrency=4
python -m taskforge.scheduler
```

For production use, add database migrations, authentication, request limits, and task-specific authorization before exposing the API publicly.

