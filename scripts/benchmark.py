"""Run a small end-to-end TaskForge benchmark against a running instance."""

from __future__ import annotations

import argparse
import json
import math
import statistics
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4


def request_json(base_url: str, path: str, method: str = "GET", body: dict | None = None) -> dict:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    request = urllib.request.Request(
        f"{base_url.rstrip('/')}{path}",
        data=data,
        method=method,
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            return json.loads(response.read())
    except urllib.error.HTTPError as error:
        detail = error.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"{method} {path} returned HTTP {error.code}: {detail}") from error


def parse_time(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def percentile(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    position = max(0, math.ceil(fraction * len(ordered)) - 1)
    return ordered[position]


def wait_for_jobs(base_url: str, job_ids: set[str], timeout: int) -> dict[str, dict]:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        data = request_json(base_url, "/jobs?limit=200")
        jobs = {job["id"]: job for job in data["items"] if job["id"] in job_ids}
        if len(jobs) == len(job_ids) and all(
            job["status"] in {"succeeded", "failed", "cancelled"} for job in jobs.values()
        ):
            return jobs
        time.sleep(0.25)
    raise TimeoutError(f"Timed out waiting for {len(job_ids)} jobs to finish")


def submit_job(base_url: str, index: int) -> tuple[dict, float]:
    if index % 6 == 0:
        task_type = "sleep"
        payload = {"seconds": 0.4}
    else:
        task_type = "add"
        numbers = [index, index + 1, index + 2, 10]
        payload = {"numbers": numbers}

    request = {
        "task_type": task_type,
        "payload": payload,
        "priority": 5,
        "max_attempts": 2,
        "idempotency_key": f"benchmark-{uuid4()}",
    }
    started = time.perf_counter()
    job = request_json(base_url, "/jobs", "POST", request)
    return job, time.perf_counter() - started


def verify_result(job: dict) -> bool:
    if job["status"] != "succeeded":
        return False
    result = job.get("result") or {}
    if job["task_type"] == "add":
        return result.get("sum") == sum(job["payload"]["numbers"])
    if job["task_type"] == "sleep":
        return result.get("slept_seconds") == job["payload"]["seconds"]
    return False


def peak_concurrency(jobs: list[dict]) -> int:
    events = []
    for job in jobs:
        if job.get("started_at") and job.get("finished_at"):
            events.append((parse_time(job["started_at"]), 1))
            events.append((parse_time(job["finished_at"]), -1))
    active = peak = 0
    for _, change in sorted(events, key=lambda event: (event[0], event[1])):
        active += change
        peak = max(peak, active)
    return peak


def run(base_url: str, count: int, timeout: int) -> list[str]:
    if count < 1:
        raise ValueError("count must be positive")

    health = request_json(base_url, "/health")
    if health.get("status") != "ok":
        raise RuntimeError("TaskForge health endpoint did not return ok")

    print(f"Submitting {count} jobs to {base_url}…")
    started = time.perf_counter()
    created = []
    enqueue_times = []
    with ThreadPoolExecutor(max_workers=8) as pool:
        futures = [pool.submit(submit_job, base_url, index) for index in range(count)]
        for future in as_completed(futures):
            job, elapsed = future.result()
            created.append(job)
            enqueue_times.append(elapsed)

    batch_ids = {job["id"] for job in created}
    completed = wait_for_jobs(base_url, batch_ids, timeout)
    elapsed = time.perf_counter() - started
    benchmark_jobs = list(completed.values())
    passed = sum(verify_result(job) for job in benchmark_jobs)
    if passed != count:
        failures = [job["id"] for job in benchmark_jobs if not verify_result(job)]
        raise RuntimeError(f"{passed}/{count} jobs passed result checks; failures: {failures}")

    latencies = [
        (parse_time(job["finished_at"]) - parse_time(job["created_at"])).total_seconds()
        for job in benchmark_jobs
    ]
    print(f"Completed and validated: {passed}/{count}")
    print(f"Elapsed time: {elapsed:.2f} s")
    print(f"Completion throughput: {count / elapsed:.2f} jobs/s")
    print(f"Enqueue latency median: {statistics.median(enqueue_times) * 1000:.1f} ms")
    print(f"Queue-to-completion latency p50: {percentile(latencies, 0.50):.2f} s")
    print(f"Queue-to-completion latency p95: {percentile(latencies, 0.95):.2f} s")
    print(f"Peak overlapping jobs: {peak_concurrency(benchmark_jobs)}")

    return list(batch_ids)


def verify_features(base_url: str, timeout: int) -> tuple[bool, bool]:
    parent = request_json(base_url, "/jobs", "POST", {
        "task_type": "add", "payload": {"numbers": [20, 22]}, "max_attempts": 2,
    })
    child = request_json(base_url, "/jobs", "POST", {
        "task_type": "add", "payload": {"numbers": [1, 2]},
        "dependencies": [parent["id"]], "max_attempts": 2,
    })
    dependency_jobs = wait_for_jobs(base_url, {parent["id"], child["id"]}, timeout)
    parent_job = dependency_jobs[parent["id"]]
    child_job = dependency_jobs[child["id"]]
    dependency_ok = (
        parent_job["status"] == "succeeded"
        and child_job["status"] == "succeeded"
        and parse_time(parent_job["finished_at"]) <= parse_time(child_job["started_at"])
    )

    key = f"benchmark-idempotency-{uuid4()}"
    payload = {"task_type": "add", "payload": {"numbers": [6, 7]}, "idempotency_key": key}
    first = request_json(base_url, "/jobs", "POST", payload)
    second = request_json(base_url, "/jobs", "POST", payload)
    idempotency_ok = first["id"] == second["id"]
    wait_for_jobs(base_url, {first["id"]}, timeout)
    return dependency_ok, idempotency_ok


def main() -> None:
    parser = argparse.ArgumentParser(description="Benchmark a running TaskForge instance.")
    parser.add_argument("--base-url", default="http://localhost:8000")
    parser.add_argument("--jobs", type=int, default=100)
    parser.add_argument("--timeout", type=int, default=120)
    args = parser.parse_args()

    run(args.base_url, args.jobs, args.timeout)
    dependency_ok, idempotency_ok = verify_features(args.base_url, args.timeout)
    print(f"Dependency ordering: {'PASS' if dependency_ok else 'FAIL'}")
    print(f"Idempotent submission: {'PASS' if idempotency_ok else 'FAIL'}")
    if not dependency_ok or not idempotency_ok:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
