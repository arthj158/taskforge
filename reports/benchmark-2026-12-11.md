# TaskForge benchmark

**Run date:** 2026-12-11  
**Environment:** Local Docker Compose, one Celery worker container, concurrency set to 4  
**Command:** `python -u scripts/benchmark.py --jobs 100`

## Results

| Measure | Result |
| --- | ---: |
| Jobs submitted | 100 (83 addition, 17 sleep) |
| Jobs completed with correct results | 100 / 100 |
| End-to-end run time | 5.53 seconds |
| Completion throughput | 18.10 jobs/second |
| Median enqueue latency | 84.3 ms |
| Queue-to-completion latency, p50 | 2.71 seconds |
| Queue-to-completion latency, p95 | 3.87 seconds |
| Peak overlapping jobs observed | 4 |
| Dependency ordering | Pass |
| Idempotent submission | Pass |

The script submits a mixed batch of `add` and short `sleep` tasks, checks each stored result, and measures completion times from the job records. It then verifies that a dependent job starts after its prerequisite completes and that duplicate submissions with the same idempotency key return the same job ID.

These are measurements from one short run on a local development setup. They describe this machine and configuration; they are not a production capacity guarantee.

## Resume wording

Built a Python distributed job scheduler and benchmarked 100 mixed asynchronous jobs at 18.1 jobs/second with 100% result validation; verified four-way worker concurrency, dependency ordering, and idempotent submissions.
