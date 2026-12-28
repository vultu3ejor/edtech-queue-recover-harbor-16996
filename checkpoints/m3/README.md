# Checkpoint M3: Canonical Lock Ordering & Batched Gradebook Rollups

Applies cumulative `m3.patch` (M1 + M2 + `environment/app/gradebook_sync.py`) and verifies:
- Canonical `courses(asc) -> learners(asc)` lock acquisition regardless of caller `direction`
- 0 PostgreSQL `40P01` deadlocks and 0 HTTP `503` responses across 16 concurrent workers
- M4 boundary check (`reconcile_recovery` still raises `NotImplementedError`)
