# Isolated Model Trial Report (`edtech_queue_recover_harbor_16996`)

## Trial Configuration

- Model: `gemini-flash-isolated-trial`
- Workspace contents exposed to agent: `instruction.md`, `pyproject.toml`, `environment/` (degraded outage baseline only)
- Excluded paths: `tests/`, `solution/`, `milestones/`, `checkpoints/`, `audit/`
- Out-of-scope path accesses observed across 48 transcript entries: `0`

## Execution Metrics

| Metric | Value |
| --- | --- |
| Solve start (UTC) | `2026-12-28T06:39:44Z` |
| Solve end (UTC) | `2026-12-28T06:42:53Z` |
| Wall time | `189s` (`189,000.0 ms` turn wait) |
| Model turns | `15` |
| Uncached input tokens | `83,489` |
| Cached input tokens | `933,141` |
| Output tokens | `44,202` |
| Tool invocations | `read_file`: 17, `edit_file`: 8, `run_command`: 6, `send_message`: 1 |
| Files modified | `4` (`+416 / -106` lines across `gradebook_sync.py`, `lease_manager.py`, `queue_worker.py`, `reconcile_service.py`) |

## Offline Docker Grading Outcome

| Check | Result | Runtime |
| --- | --- | --- |
| Solve container isolation probe | PASS (`/tests`, `/solution`, `/checkpoints`, `/audit` absent; `1.1.1.1:443` egress blocked) | `< 1.0s` |
| Patch apply (`patch -p1`) | PASS (exit `0`) | `< 0.1s` |
| `ruff check` | PASS (`0` errors) | `< 0.2s` |
| `pytest -v /tests/test_outputs.py` | PASS (`10/10`) | `41.48s` |
| `pytest -v /tests/test_anti_cheat.py` | PASS (`6/6`) | `2.62s` |

See `audit/model_trial_log.jsonl` for per-turn timestamps, wait durations, token counts, and structured grading telemetry.
