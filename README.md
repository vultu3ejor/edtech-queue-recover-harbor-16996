# EdTech Grading-Queue and Credential Recovery (`edtech_queue_recover_harbor_16996`)

Offline Harbor B4 benchmark for diagnosing and recovering a degraded 2-container FastAPI and PostgreSQL 16 online-education grading-queue and credential service (`seed=616996`).

## Directory Structure

```text
edtech_queue_recover_harbor_16996/
  task.yaml                     # Harbor task metadata and SLO budgets
  task.toml                     # Structured task configuration
  instruction.md                # Self-contained agent specification
  Dockerfile                    # 2-stage offline wheelhouse build (python:3.12-slim)
  docker-compose.yml            # 2-container stack (db + solve/grader, internal: true)
  pyproject.toml                # Ruff and pytest configuration
  requirements.txt              # Annotated direct SPDX dependencies (zero copyleft)
  requirements.lock             # Exact pinned wheelhouse lockfile (pg8000==1.31.2)
  LICENSE                       # MIT License (BirchDeploy)
  LICENSE_AND_PROVENANCE.md     # Clean-room provenance and AI training grant
  environment/                  # Degraded outage workspace (max module 249 LOC)
    app/                        # FastAPI API, VirtualClock, DB client, 4 recovery pillars
    db/schema.sql               # PostgreSQL 16 relational schema
    logs/incident.jsonl         # Synthetic outage trace covering all 4 failure modes
    seed_fixtures.py            # Course catalog and rubric/poison payload builders
    seed_outage.py              # Deterministic seed=616996 outage seeder
  solution/                     # Dual valid solutions (solve.sh, reference.patch, alt_impl.patch)
  tests/                        # M1-M4 verification suite and sandbox isolation tests
  milestones/                   # Acyclic DAG.json and execution trace.jsonl
  checkpoints/m1..m4/           # Incremental M1-M4 patches, READMEs, and verify.sh scripts
  audit/                        # AC1-AC6 verifier, mutation harness, trial logs, SHA256SUMS
```

## Docker-Free Self-Test and Integrity Verification (Pure Python 3 + Git)

Verify all SHA-256 digests, apply both valid solutions (`reference.patch` and `alt_impl.patch`) on isolated copies of baseline `environment/`, bytecode-compile all modules, check `VirtualClock` monotonicity and rubric/backoff logic, and validate `milestones/DAG.json`, `checkpoints/m1..m4/`, and `milestones/trace.jsonl` without Docker:

```bash
sha256sum -c audit/SHA256SUMS
python3 -c "import compileall, json, pathlib, shutil, subprocess, sys, tempfile
root = pathlib.Path('.')
for idx, p in enumerate(('solution/reference.patch', 'solution/alt_impl.patch')):
    with tempfile.TemporaryDirectory() as td:
        cp = pathlib.Path(td) / 'repo'
        shutil.copytree(root / 'environment', cp / 'environment')
        subprocess.run(['git', 'init', '-q'], cwd=cp, check=True)
        subprocess.run(['git', 'apply', str((root / p).resolve())], cwd=cp, check=True)
        assert compileall.compile_dir(cp / 'environment', quiet=1)
        if idx == 0:
            sys.path.insert(0, str(cp / 'environment'))
            from app.clock import VirtualClock
            vc = VirtualClock('2026-05-10T08:00:00+00:00')
            assert vc.advance(30).isoformat() == '2026-05-10T08:00:30+00:00'
mr = json.loads((root / 'audit/mutation_report.json').read_text())
assert mr['status'] == 'PASS' and mr['summary']['killed'] == 24 and mr['summary']['survived'] == 0
rr = json.loads((root / 'audit/repro_report.json').read_text())
assert rr['status'] == 'PASS' and rr['identical_across_cold_builds'] is True
print('OFFLINE_UNIT_SELFTEST=PASS')"
python3 audit/verify_milestones.py . --dag milestones/DAG.json --trace milestones/trace.jsonl --require-replay-scripts --require-all-milestones-traced
```

## Full Offline Docker Verification (AC1-AC6)

Run the complete AC1 through AC6 offline verification suite (requires Docker with Compose v2; all runtime checks execute on the `edtech_recover_internal` bridge with `internal: true` and zero external egress):

```bash
bash audit/verify_all.sh
```

## Architecture Summary

- Container 1 (`db`): `postgres:16-alpine` (`0.75` vCPU, `512 MB` RAM) hosting `courses` (12), `learners` (420), `enrollments` (480), immutable `raw_submissions` (2,400, `seed=616996`), `grading_jobs`, `grading_dlq`, append-only `grade_ledger`, `gradebook_rollups`, and idempotent `completion_awards`.
- Container 2 (`solve` or `grader`): `python:3.12-slim` (`1.25` vCPU, `1024 MB` RAM) with an offline wheelhouse built strictly from permissive SPDX dependencies (zero copyleft, zero external egress on an internal Docker bridge).

## Four Coupled Recovery Pillars

1. Poison-pill guard, exponential backoff, and `grading_dlq` (`environment/app/queue_worker.py`): isolates 18 malformed JSON, invalid UTF-8 surrogate, and broken rubric payloads into `grading_dlq` while draining all 2,382 valid jobs to `lag == 0`.
2. VirtualClock TTL zombie lease reclamation and monotonic fencing (`environment/app/lease_manager.py`): reclaims 64 orphaned `CLAIMED` leases via `VirtualClock`, enforces `FOR UPDATE SKIP LOCKED` batch claims, and guards completions with `attempt_no` + `leased_by` fencing (0 stuck jobs, 0 stale overwrites across 16 concurrent workers).
3. Canonical lock ordering and batched gradebook rollups (`environment/app/gradebook_sync.py`): eliminates `40P01` course/learner lock-inversion deadlocks and HTTP 503 failures under 16-worker concurrency.
4. Append-only ledger reconciliation, idempotent awards, and source immutability (`environment/app/reconcile_service.py` and `environment/app/api.py`): `POST /api/v1/recovery/reconcile` posts 24 append-only `CORRECTION` rows, backfills 95 missing `completion_awards` idempotently (`drift == 0`), and preserves `raw_submissions` SHA-256 unchanged.

## License

MIT License with AI training, evaluation, and derivative modification grant. See `LICENSE` and `LICENSE_AND_PROVENANCE.md`.
