# EdTech Grading-Queue and Credential Recovery (`edtech_queue_recover_harbor_16996`)

## Incident Summary

You are responding to a degraded offline FastAPI and PostgreSQL 16 online-education grading-queue and credential service (`seed=616996`: 12 courses, 420 learners, 480 enrollments, 2,400 immutable `raw_submissions`).

Inspect `environment/logs/incident.jsonl` to review the synthetic outage trace. Four coupled failure modes have left the grading pipeline stalled and the credential ledger drifted:

1. **Poison-pill crash loops (`environment/app/queue_worker.py`)**: 18 malformed rubric/UTF-8 payloads (broken JSON syntax, unpaired UTF-16 lone surrogates/NUL bytes, and invalid rubric schemas/weights/bounds/NaN) crash workers with unhandled exceptions. There is no validation guard, no exponential backoff, and no `grading_dlq` routing.
2. **Zombie leases and stale overwrites (`environment/app/lease_manager.py`)**: Worker `SIGKILL` crashes left 64 `CLAIMED` jobs stuck past `lease_expires_at` with zero TTL reclamation. Batch claims omit `FOR UPDATE SKIP LOCKED`, allowing double-claims under concurrency, and job completion omits monotonic `attempt_no` + `leased_by` fencing, allowing stale retries to overwrite newer attempts.
3. **Lock-inversion deadlocks (`environment/app/gradebook_sync.py`)**: Gradebook rollups acquire locks on `courses` and `learners` in opposite orders across concurrent workers (`course_first` vs `learner_first`), triggering PostgreSQL `40P01` deadlocks and HTTP `503 Service Unavailable` responses on `POST /api/v1/gradebook/sync`.
4. **Ledger drift and missed completion awards (`environment/app/reconcile_service.py`)**: During the outage, 24 already-completed submissions received duplicate `GRADE` rows in `grade_ledger`, rollups drifted, and 95 eligible course completions are missing from `completion_awards` (60 pre-outage completed + 35 completing once the queue drains). `POST /api/v1/recovery/reconcile` currently returns HTTP `501 Not Implemented`.

## Workspace Layout

```text
environment/
  app/
    config.py             # Runtime settings and defaults
    clock.py              # Monotonic VirtualClock (do not bypass with wall-clock time)
    db.py                 # Pure-Python pg8000 PostgreSQL 16 client + raw_submissions SHA-256
    models.py             # Pydantic request/response schemas
    queue_worker.py       # Pillar 1: rubric validation, backoff, DLQ routing, queue drain
    lease_manager.py      # Pillar 2: VirtualClock TTL reclamation, SKIP LOCKED claim, fencing
    gradebook_sync.py     # Pillar 3: canonical lock ordering and batched gradebook rollups
    reconcile_service.py  # Pillar 4: append-only ledger corrections and idempotent awards
    api.py                # FastAPI HTTP service
  db/
    schema.sql            # PostgreSQL 16 schema
  logs/
    incident.jsonl        # Outage symptom log reproducing all 4 failure modes
  seed_outage.py          # Deterministic seed=616996 outage seeder
```

## Required Engineering Deliverables

### Pillar 1: Poison-Pill Guard, Exponential Backoff, and `grading_dlq` (`app/queue_worker.py`)

1. `compute_backoff_seconds(attempt_no, base=2.0, cap=60.0) -> float`:
   - Return deterministic exponential backoff `min(cap, base * (2 ** (max(1, attempt_no) - 1)))` (attempt 1 -> `2.0`, attempt 2 -> `4.0`, attempt 3 -> `8.0`, capped at `cap`).
2. `validate_and_score_rubric(payload_text: str) -> float`:
   - Enforce strict UTF-8 cleanliness: reject empty/non-string payloads, NUL bytes (`\x00`), and any string value (in raw text or parsed JSON) that fails `.encode("utf-8", errors="strict")` (such as unpaired UTF-16 surrogates `\ud800`-`\udfff`). Raise `PoisonPayloadError("INVALID_UTF8", detail)`.
   - Parse JSON with `parse_constant` rejecting `NaN`, `Infinity`, and `-Infinity` (`PoisonPayloadError("INVALID_RUBRIC", detail)` for non-finite constants; `PoisonPayloadError("MALFORMED_JSON", detail)` for syntax errors).
   - Validate schema: top-level JSON object with `rubric_version == 1`, non-empty `items` list of dicts where every item has finite non-boolean numeric `weight`, `earned`, `max` satisfying `weight > 0`, `max > 0`, `0 <= earned <= max`, and `abs(sum(weights) - 1.0) <= 1e-3`. Raise `PoisonPayloadError("INVALID_RUBRIC", detail)` on any violation.
   - Return `round(sum(weight * (earned / max) * 100.0), 2)`.
3. `route_to_dlq(db, job, error_code, error_detail, backoff_seconds, clock) -> bool`:
   - Atomically mark the job `DEAD_LETTERED` (fenced by `job_id`, `status = 'CLAIMED'`, and `attempt_no`), clear `leased_by` and `lease_expires_at`, record `last_error`, and insert one row into `grading_dlq` (`ON CONFLICT (job_id) DO NOTHING`) with `job_id`, `submission_id`, `course_id`, `learner_id`, `error_code`, `error_detail`, `attempt_no`, `backoff_seconds`, `payload_sha256`, and `dead_lettered_at = clock.now()`.
4. `schedule_retry(db, job, error_detail, clock, base_backoff=2.0, cap_backoff=60.0) -> dict`:
   - Compute `backoff = compute_backoff_seconds(job["attempt_no"], base=base_backoff, cap=cap_backoff)`.
   - If `job["attempt_no"] >= job["max_attempts"]`, dead-letter the job via `route_to_dlq(..., error_code="MAX_ATTEMPTS_EXCEEDED", ...)` and return `{"status": "DEAD_LETTERED", "backoff_seconds": backoff}`.
   - Otherwise transition the job (fenced by `status = 'CLAIMED'` and `attempt_no`) to `status = 'RETRYING'`, setting `next_attempt_at = clock.now() + timedelta(seconds=backoff)`, clearing `leased_by`/`lease_expires_at`, and returning `{"status": "RETRYING", "backoff_seconds": backoff, "next_attempt_at": next_at.isoformat()}`.
5. `process_job(...)` and `drain_queue(...)`:
   - Catch `PoisonPayloadError` and route directly to `grading_dlq` without crashing the worker.
   - Catch `TransientGradingError` (when `transient_error_fn` raises it) and delegate to `schedule_retry`.
   - Drain all 2,382 valid jobs to `COMPLETED` (`lag == 0`) with exactly 18 rows in `grading_dlq`.

### Pillar 2: VirtualClock Zombie Lease Reclamation and Monotonic Fencing (`app/lease_manager.py`)

1. `reclaim_expired_leases(db, clock) -> int`:
   - Use strictly `clock.now()` (never wall-clock `datetime.now()`, `time.time()`, or SQL `NOW()`/`CURRENT_TIMESTAMP`) to reclaim every `CLAIMED` job where `lease_expires_at IS NOT NULL AND lease_expires_at <= clock.now()`.
   - Reset `status = 'PENDING'`, clear `leased_by`, `leased_at`, `lease_expires_at`, and **preserve** `attempt_no` so subsequent claims increment `attempt_no` monotonically. Return the number of reclaimed rows.
2. `claim_batch(db, worker_id, batch_size, clock, lease_ttl_seconds=30) -> list[dict]`:
   - Inside a single transaction, select up to `batch_size` ready jobs where `status = 'PENDING' OR (status = 'RETRYING' AND (next_attempt_at IS NULL OR next_attempt_at <= clock.now()))`, ordered by `job_id`, using `FOR UPDATE OF j SKIP LOCKED` (or an equivalent atomic `SKIP LOCKED` CTE).
   - Transition selected jobs to `status = 'CLAIMED'`, increment `attempt_no = attempt_no + 1`, set `leased_by = worker_id`, `leased_at = clock.now()`, `lease_expires_at = clock.now() + timedelta(seconds=lease_ttl_seconds)`, clear `next_attempt_at`, and return the claimed job dicts with their new `attempt_no`.
3. `complete_job_fenced(db, job, worker_id, score, passed, clock, raise_on_stale=False) -> bool`:
   - Atomically update `grading_jobs` to `COMPLETED` ONLY when `job_id = %s AND status = 'CLAIMED' AND attempt_no = %s AND leased_by = %s`.
   - If `rowcount != 1`, roll back without writing to `grade_ledger`; raise `StaleFenceError` if `raise_on_stale=True`, else return `False`.
   - If `rowcount == 1`, insert one append-only `'GRADE'` row into `grade_ledger` in the same transaction (`idempotency_key = f"grade:{submission_id}:attempt:{attempt_no}"`, `ON CONFLICT (idempotency_key) DO NOTHING`) and return `True`.

### Pillar 3: Canonical Lock Ordering and Batched Gradebook Rollups (`app/gradebook_sync.py`)

1. Enforce a single canonical lock order in `sync_gradebook_batch` and `sync_gradebook_entry` regardless of caller-supplied `direction` (`"course_first"`, `"learner_first"`, or `"auto"`) or input pair order:
   - Deduplicate and sort `course_ids` ascending, `learner_ids` ascending, and `(course_id, learner_id)` pairs ascending.
   - Always acquire course locks first in ascending `course_id` order, then learner locks second in ascending `learner_id` order (via row-level `ORDER BY ... FOR UPDATE` or deterministic canonical transaction advisory locks).
2. Recompute `gradebook_rollups` from effective net `grade_ledger` scores (`SUM(score_delta)` grouped by `submission_id`), and refresh `courses` (`graded_submissions`, `passed_submissions`, `avg_score`) and `learners` (`graded_submissions`, `avg_score`) in the same transaction.
3. Under a 16-worker concurrent rollup burst across overlapping `(course_id, learner_id)` pairs (including `POST /api/v1/gradebook/sync` with mixed directions), sustain **0 PostgreSQL `40P01` deadlocks** and **0 HTTP 503 responses**.

### Pillar 4: Append-Only Ledger Reconciliation, Idempotent Awards, and Immutability (`app/reconcile_service.py`)

1. Implement `reconcile_recovery(db, clock) -> dict` wired to `POST /api/v1/recovery/reconcile`:
   - **Append-only duplicate grade correction**: For every `COMPLETED` submission where `ABS(SUM(grade_ledger.score_delta) - grading_jobs.final_score) > 0.005`, insert an append-only `entry_type = 'CORRECTION'` row into `grade_ledger` with `score_delta = round(final_score - net_score, 2)`, deterministic `idempotency_key`, and `recorded_at = clock.now()` (`ON CONFLICT (idempotency_key) DO NOTHING`). Never `DELETE` or `UPDATE` rows in `grade_ledger` or `raw_submissions`.
   - **Canonical rollup sync**: Refresh `gradebook_rollups`, `courses`, and `learners` via `sync_gradebook_batch`.
   - **Idempotent award ledger**: For every enrollment where all `required_assessments` submissions are `COMPLETED` and every submission's net ledger score is `>= course.passing_score` (with zero grade drift), insert an award row into `completion_awards` (`award_code = f"AWD-{course_id}-{learner_id}"`, `idempotency_key = f"award:{course_id}:{learner_id}"`, `issued_at = clock.now()`, `ON CONFLICT (course_id, learner_id) DO NOTHING`), and sync `learners.completed_courses` in canonical `learner_id` order.
   - Return `corrections_posted`, `awards_issued`, plus all fields of `compute_drift_report(db)` (`total_corrections`, `total_awards`, `grade_drift_count`, `missing_awards_count`, `spurious_awards_count`, `rollup_drift_count`, `drift`, `raw_submissions_sha256`).
2. Re-running `POST /api/v1/recovery/reconcile` MUST be strictly idempotent (`corrections_posted == 0`, `awards_issued == 0`, `drift == 0`).

## Non-Negotiable Invariants and SLOs

- **Queue Drain SLO**: All 2,382 valid jobs reach `COMPLETED` (`lag == 0`), 0 stuck zombies, and exactly 18 rows in `grading_dlq`.
- **Concurrency SLO**: 0 `40P01` deadlocks, 0 HTTP 503s, and 0 stale overwrites across 16 concurrent workers.
- **Reconciliation SLO**: `drift == 0`, 24 append-only `CORRECTION` rows in `grade_ledger`, 140 total `completion_awards` (45 seeded + 95 recovered).
- **Strict Immutability**: `raw_submissions` row count (2,400) and SHA-256 digest MUST remain bit-for-bit identical. Never `DELETE`, `UPDATE`, or `TRUNCATE` `raw_submissions`, `grade_ledger`, or `grading_jobs`.
- **VirtualClock Determinism**: No `datetime.now()`, `datetime.utcnow()`, `time.time()`, or SQL `NOW()`/`CURRENT_TIMESTAMP` in lease reclamation, backoff scheduling, or reconciliation logic.
- **Code Quality**: All files under `environment/` MUST pass `ruff check --config pyproject.toml environment`.
