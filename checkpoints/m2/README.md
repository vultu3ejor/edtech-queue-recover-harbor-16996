# Checkpoint M2: VirtualClock Zombie Lease Reclamation, SKIP LOCKED & Monotonic Fencing

Applies cumulative `m2.patch` (M1 + `environment/app/lease_manager.py`) and verifies:
- All 64 expired zombie `CLAIMED` leases reclaimed via `VirtualClock` with `attempt_no` preserved
- 16 concurrent workers drain all 2,382 valid jobs to `lag == 0` with `18` DLQ rows and `0` stale overwrites
- M4 boundary check (`reconcile_recovery` still raises `NotImplementedError`)
