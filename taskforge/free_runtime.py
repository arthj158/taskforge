"""Run the API and its small demo worker stack in one Render free web service."""

import os
import signal
import subprocess
import sys
import time

from taskforge.database import create_tables


def main() -> None:
    create_tables()

    processes = [
        subprocess.Popen(
            [
                sys.executable,
                "-m",
                "uvicorn",
                "taskforge.api:app",
                "--host",
                "0.0.0.0",
                "--port",
                os.getenv("PORT", "10000"),
            ]
        ),
        subprocess.Popen(
            [
                "celery",
                "-A",
                "taskforge.celery_app:celery",
                "worker",
                "--loglevel=INFO",
                "--concurrency=1",
                "--pool=solo",
                "--queues=jobs",
            ]
        ),
        subprocess.Popen([sys.executable, "-m", "taskforge.scheduler"]),
    ]
    shutting_down = False

    def stop_children(_signal_number: int, _frame: object) -> None:
        nonlocal shutting_down
        shutting_down = True

    signal.signal(signal.SIGTERM, stop_children)
    signal.signal(signal.SIGINT, stop_children)

    try:
        while not shutting_down:
            for process in processes:
                exit_code = process.poll()
                if exit_code is not None:
                    raise RuntimeError(f"TaskForge process exited unexpectedly ({exit_code})")
            time.sleep(1)
    finally:
        for process in processes:
            if process.poll() is None:
                process.terminate()
        for process in processes:
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()


if __name__ == "__main__":
    main()
