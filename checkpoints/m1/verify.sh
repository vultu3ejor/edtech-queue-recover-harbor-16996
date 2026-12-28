#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Checkpoint M1 verifier: validates seed=616996, poison-pill DLQ, and M2/M4 unimplemented bounds.

set -euo pipefail

PROJECT="${COMPOSE_PROJECT_NAME:-ch16996}"
docker compose -p "${PROJECT}" up -d --wait db >/dev/null
docker compose -p "${PROJECT}" run --rm -T grader bash -c '
set -euo pipefail
WORK=/tmp/ckpt_m1
rm -rf "${WORK}" && mkdir -p "${WORK}"
cp -r /workspace/environment "${WORK}/environment"
cd "${WORK}"
patch -p1 --forward --batch < /checkpoints/m1/m1.patch >/dev/null
export HARBOR_ENV_DIR="${WORK}/environment"
export PYTHONPATH="${WORK}/environment"
pytest -q -o cache_dir=/tmp/pytest_cache /tests/test_outputs.py -k "test_m1_"
python3 - <<PY
from app.clock import VirtualClock
from app.db import DatabaseClient
from app.lease_manager import reclaim_expired_leases
from app.reconcile_service import reconcile_recovery
from seed_outage import seed_database

db = DatabaseClient()
clk = VirtualClock()
try:
    seed_database(db)
    if reclaim_expired_leases(db, clk) != 0:
        raise SystemExit("M1 checkpoint unexpectedly implemented M2 zombie lease reclamation")
    try:
        reconcile_recovery(db, clk)
        raise SystemExit("M1 checkpoint unexpectedly implemented M4 reconcile_recovery")
    except NotImplementedError:
        pass
finally:
    db.close()
print("M1 boundary check OK: poison-pill DLQ verified, M2/M4 still pending")
PY
'
