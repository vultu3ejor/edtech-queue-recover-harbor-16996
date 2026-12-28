# Checkpoint M1: Outage Baseline, Poison-Pill Guard, Exponential Backoff & Grading DLQ

Applies `m1.patch` (`environment/app/queue_worker.py`) over the degraded baseline and verifies:
- `seed=616996` deterministic counts and `logs/incident.jsonl` symptom coverage
- Strict rubric/UTF-8 validation, exponential backoff curve, and 18/18 poison pills routed to `grading_dlq`
- M2-M4 boundary checks (zombie reclamation still 0, reconcile still raises `NotImplementedError`)
