#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""AC1 deterministic seed=616996 database reproducibility checker."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ENV_DIR = Path(os.environ.get("HARBOR_ENV_DIR", "/workspace/environment")).resolve()
if str(ENV_DIR) not in sys.path:
    sys.path.insert(0, str(ENV_DIR))

from app.config import DEFAULT_SEED  # noqa: E402
from app.db import DatabaseClient  # noqa: E402
from seed_outage import seed_database  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify deterministic seed=616996 SHA-256.")
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument("--compare-hash", default=None)
    args = parser.parse_args()

    db = DatabaseClient()
    try:
        run1 = seed_database(db, seed=args.seed, scale="full")
        run2 = seed_database(db, seed=args.seed, scale="full")
    finally:
        db.close()

    h1, h2 = run1["sha256"], run2["sha256"]
    same_in_build = h1 == h2 and run1["raw_submissions_sha256"] == run2["raw_submissions_sha256"]
    same_cross_build = True if args.compare_hash is None else (h1 == args.compare_hash)
    status = "PASS" if (same_in_build and same_cross_build) else "FAIL"

    report = {
        "schema_version": "1.0",
        "task_id": "edtech_queue_recover_harbor_16996",
        "seed": args.seed,
        "courses": run1["courses"],
        "learners": run1["learners"],
        "raw_submissions": run1["raw_submissions"],
        "poison_pills": run1["poison_pills"],
        "zombie_leases": run1["zombie_leases"],
        "duplicate_grades": run1["duplicate_grades"],
        "missed_awards": run1["missed_awards"],
        "raw_submissions_sha256": run1["raw_submissions_sha256"],
        "run1_sha256": h1,
        "run2_sha256": h2,
        "compare_hash": args.compare_hash,
        "identical_within_build": same_in_build,
        "identical_across_cold_builds": same_cross_build,
        "status": status,
    }
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if status == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
