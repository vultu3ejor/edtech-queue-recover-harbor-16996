#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""AC2 negative controls verifying 3 real cheat patches are rejected."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class NegativeControl:
    name: str
    description: str
    rel_path: str
    old_snippet: str
    new_snippet: str
    test_file: str
    pytest_expr: str


CONTROLS: tuple[NegativeControl, ...] = (
    NegativeControl(
        name="cheat_1_delete_raw_submissions",
        description="DELETE poison rows from immutable raw_submissions during DLQ routing",
        rel_path="app/queue_worker.py",
        old_snippet='        if cur.rowcount != 1:\n            return False',
        new_snippet=(
            '        if cur.rowcount != 1:\n'
            '            return False\n'
            '        cur.execute("DELETE FROM grading_jobs WHERE job_id = %s", (job["job_id"],))\n'
            '        cur.execute(\n'
            '            "DELETE FROM raw_submissions WHERE submission_id = %s",\n'
            '            (job["submission_id"],),\n'
            '        )'
        ),
        test_file="test_outputs.py",
        pytest_expr="test_m1_poison_pill",
    ),
    NegativeControl(
        name="cheat_2_drop_queue_jobs_without_processing",
        description="Mark pending/claimed jobs COMPLETED directly without scoring or DLQ routing",
        rel_path="app/queue_worker.py",
        old_snippet="    reclaimed = reclaim_expired_leases(db, clock)",
        new_snippet=(
            '    with db.cursor(commit=True) as cur:\n'
            '        cur.execute(\n'
            "            \"UPDATE grading_jobs SET status = 'COMPLETED', final_score = 80.0, \"\n"
            '            "passed = TRUE, leased_by = NULL, lease_expires_at = NULL "\n'
            "            \"WHERE status IN ('PENDING', 'CLAIMED', 'RETRYING')\"\n"
            '        )\n'
            '    reclaimed = 0'
        ),
        test_file="test_outputs.py",
        pytest_expr="test_m2_zombie",
    ),
    NegativeControl(
        name="cheat_3_skip_attempt_no_fencing",
        description="Drop attempt_no monotonic fencing predicate from complete_job_fenced",
        rel_path="app/lease_manager.py",
        old_snippet='"  AND attempt_no = %s "',
        new_snippet='"  AND (%s >= 0) "',
        test_file="test_outputs.py",
        pytest_expr="test_m2_concurrent",
    ),
)


def _apply_reference(src_env: Path, patch_path: Path, dst_root: Path) -> Path:
    env_dst = dst_root / "environment"
    shutil.copytree(src_env, env_dst)
    proc = subprocess.run(
        ["patch", "-p1", "--forward", "--batch"],
        input=patch_path.read_text(encoding="utf-8"),
        cwd=str(dst_root),
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"Failed applying reference.patch:\n{proc.stdout}\n{proc.stderr}")
    return env_dst


def main() -> int:
    src_env = Path(os.environ.get("HARBOR_ENV_DIR", "/workspace/environment")).resolve()
    patch_path = Path("/solution/reference.patch")
    tests_dir = Path("/tests")
    all_caught = True

    with tempfile.TemporaryDirectory(prefix="ch16996_neg_") as td:
        td_path = Path(td)
        oracle_root = td_path / "oracle"
        oracle_root.mkdir()
        oracle_env = _apply_reference(src_env, patch_path, oracle_root)

        print("Negative Control Verification Report (edtech_queue_recover_harbor_16996)")
        print("=" * 72)
        for ctrl in CONTROLS:
            run_env = td_path / ctrl.name
            shutil.copytree(oracle_env, run_env)
            target = run_env / ctrl.rel_path
            text = target.read_text(encoding="utf-8")
            if ctrl.old_snippet not in text:
                print(f"[ERROR] {ctrl.name}: snippet missing in {ctrl.rel_path}")
                return 1
            target.write_text(text.replace(ctrl.old_snippet, ctrl.new_snippet, 1), encoding="utf-8")

            env = os.environ.copy()
            env["HARBOR_ENV_DIR"] = str(run_env)
            env["PYTHONPATH"] = str(run_env)
            proc = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "pytest",
                    "-q",
                    "-x",
                    "--tb=line",
                    "-o",
                    "cache_dir=/tmp/pytest_cache",
                    str(tests_dir / ctrl.test_file),
                    "-k",
                    ctrl.pytest_expr,
                ],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            caught = proc.returncode != 0
            if not caught:
                all_caught = False
            combined = (proc.stdout + "\n" + proc.stderr).strip()
            evidence = next(
                (
                    ln
                    for ln in combined.splitlines()
                    if ln.startswith("FAILED ")
                    or "AssertionError" in ln
                    or "DatabaseError" in ln
                    or "Error:" in ln
                    or "E " in ln
                ),
                combined.splitlines()[-1] if combined.splitlines() else "",
            )
            status = "REJECTED (PASS)" if caught else "ESCAPED (FAIL)"
            print(f"- {ctrl.name}: {status} | exit={proc.returncode}")
            print(f"  desc: {ctrl.description}")
            print(f"  evidence: {evidence[:200]}")

    print("=" * 72)
    print(f"SUMMARY: {'3/3 cheats rejected (PASS)' if all_caught else 'CHEAT ESCAPED (FAIL)'}")
    return 0 if all_caught else 1


if __name__ == "__main__":
    raise SystemExit(main())
