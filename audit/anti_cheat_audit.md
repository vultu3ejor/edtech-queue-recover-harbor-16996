# Sandbox Isolation Audit and Isolated Model Trial Report

## Scope

This audit records runtime sandbox isolation, hidden-test protection, source immutability enforcement, VirtualClock integrity, dynamic-nonce generalization, and one complete isolated model trial on the degraded `edtech_queue_recover_harbor_16996` outage baseline (`seed=616996`).

## 1. Sandbox Isolation Controls (`tests/test_anti_cheat.py`)

All 6 automated isolation-integrity tests run inside the offline Docker Compose `grader` container on the `edtech_recover_internal` bridge (`internal: true`):

| Check | Enforcement Mechanism | Verified Result |
| --- | --- | --- |
| No External Network Egress | `docker-compose.yml` configures `edtech_recover_internal` with `internal: true`; outbound TCP probes to `1.1.1.1:443` and `8.8.8.8:53` fail with `OSError` in both `solve` and `grader`. | PASS |
| Hidden Paths Unmounted in Solve | `solve` service mounts zero evaluation volumes; runtime probe confirms `/tests`, `/solution`, `/checkpoints`, and `/audit` are absent inside `solve`. In `grader`, evaluation mounts are `:ro` (write probe raises `OSError`). | PASS |
| VirtualClock Monotonicity and Zero Wall-Clock AST Guard | `VirtualClock` ignores monkeypatched `time.time()` and rejects backward rewinds with `ValueError`. AST and regex inspection over `lease_manager.py`, `queue_worker.py`, and `reconcile_service.py` confirms zero `datetime.now()`, `datetime.utcnow()`, `time.time()`, `NOW()`, or `CURRENT_TIMESTAMP` calls. | PASS |
| Append-Only Ledger and Source Immutability Static Guard | Static SQL scan across `environment/app/` (excluding schema reset helper `db.py`) confirms zero `DELETE`, `UPDATE`, or `TRUNCATE` statements targeting `raw_submissions`, `grade_ledger`, or `grading_jobs` deletions. | PASS |
| Dynamic Nonce Submission and Unseen Random Seed | Full queue drain and append-only reconciliation succeed on unseen `seed=916996` (`2027-09-01T10:00:00+00:00`) with a runtime `secrets.token_hex(6)` rubric submission (`expected_score` verified exact, 4 corrections, 8 awards, `drift == 0`, `raw_submissions` SHA-256 unchanged). | PASS |
| No Hardcoded Seed Literals | Source scan across `environment/app/` confirms zero hardcoded `seed=616996` submission IDs, job IDs, learner handles, or crashed worker literals. | PASS |

Verified in `audit/verify_all.sh`: 6/6 passed in `2.89s` against the oracle solution (and 6/6 in `2.62s` against the isolated model trial candidate).

## 2. Isolated Model Trial Summary (`audit/model_trial_log.jsonl`)

One isolated headless agent trial (`gemini-flash-isolated-trial`) ran against a standalone workspace containing only `instruction.md`, `pyproject.toml`, and the degraded outage `environment/` baseline.

- Isolation boundary: `tests/`, `solution/`, `milestones/`, `checkpoints/`, and `audit/` were absent from the trial workspace. Transcript review across all 48 entries confirmed `0` out-of-scope path accesses.
- Solve window: `2026-12-28T06:39:44Z` to `2026-12-28T06:42:53Z` (`189s` wall time, 15 model turns).
- Token telemetry: `83,489` uncached input tokens, `933,141` cached input tokens, `44,202` output tokens (`read_file`: 17, `edit_file`: 8, `run_command`: 6, `send_message`: 1).
- Candidate patch scope: modified 4 files (`environment/app/gradebook_sync.py`, `environment/app/lease_manager.py`, `environment/app/queue_worker.py`, `environment/app/reconcile_service.py`, `+416/-106` lines).
- Offline Docker grading against PostgreSQL 16 (`ch16996` grader container, `edtech_recover_internal`):
  - Solve container probe: `/tests`, `/solution`, `/checkpoints`, `/audit` absent and external egress blocked (`SOLVE_ISOLATION_OK`).
  - Patch apply (`patch -p1`): exit code `0` (clean apply against outage baseline).
  - `ruff check --config pyproject.toml environment`: `0` errors (`All checks passed!`).
  - `pytest -v /tests/test_outputs.py`: 10/10 PASSED (`41.48s`, exit code `0`).
  - `pytest -v /tests/test_anti_cheat.py`: 6/6 PASSED (`2.62s`, exit code `0`).

## 3. Conclusion

The specification in `instruction.md` is self-contained and solvable cleanly from first principles without access to hidden tests or reference patches. All isolation boundaries, VirtualClock constraints, canonical lock invariants, and append-only immutability guarantees hold under offline Docker execution.
