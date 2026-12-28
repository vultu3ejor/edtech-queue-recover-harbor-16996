# Checkpoint M4: Append-Only Ledger Reconciliation, Idempotent Awards & Immutability

Applies full `m4.patch` (M1 + M2 + M3 + `environment/app/reconcile_service.py`) and runs the complete `tests/test_outputs.py` suite confirming `lag == 0`, `18` DLQ rows, `0` deadlocks, `24` append-only corrections, `95` recovered awards (`140` total), `drift == 0`, idempotent re-runs, and `raw_submissions` SHA-256 unchanged.
