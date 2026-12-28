#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""AC3 AST/domain mutation harness executing 24 mutants across Pillars 1-4 (<120s)."""

from __future__ import annotations

import argparse
import ast
import difflib
import importlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from mutant_catalog import MUTANTS  # noqa: E402


def _prepare_oracle_dir(src_env: Path, patch_path: Path, dst_root: Path) -> Path:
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


def _run_pytest_forked(env_dir: Path, tests_dir: Path, expr: str | None = None) -> tuple[int, str]:
    with tempfile.NamedTemporaryFile(mode="w+", prefix="ch16996_mut_out_", delete=False) as tf:
        out_path = Path(tf.name)
    pid = os.fork()
    if pid == 0:
        rc = 2
        try:
            fd = os.open(str(out_path), os.O_WRONLY | os.O_TRUNC)
            os.dup2(fd, 1)
            os.dup2(fd, 2)
            os.close(fd)
            os.environ["HARBOR_ENV_DIR"] = str(env_dir)
            os.environ["PYTHONPATH"] = str(env_dir)
            sys.path.insert(0, str(tests_dir))
            sys.path.insert(0, str(env_dir))
            pytest_mod = importlib.import_module("pytest")
            pytest_args = [
                "-q",
                "-x",
                "--tb=line",
                "-o",
                "cache_dir=/tmp/pytest_cache",
                str(tests_dir / "test_outputs.py"),
            ]
            if expr:
                pytest_args.extend(["-k", expr])
            rc = int(pytest_mod.main(pytest_args))
        except BaseException as exc:
            sys.stderr.write(f"FORK_CHILD_ERROR: {exc}\n")
            rc = 2
        finally:
            sys.stdout.flush()
            sys.stderr.flush()
        os._exit(rc)

    _, status = os.waitpid(pid, 0)
    rc = os.waitstatus_to_exitcode(status)
    output = out_path.read_text(encoding="utf-8", errors="replace").strip()
    out_path.unlink(missing_ok=True)
    return rc, output


def main() -> int:
    parser = argparse.ArgumentParser(description="Run fast AST/domain mutation audit.")
    parser.add_argument("--env-dir", default="/workspace/environment")
    parser.add_argument("--patch", default="/solution/reference.patch")
    parser.add_argument("--tests-dir", default="/tests")
    parser.add_argument("--min-kill-rate", type=float, default=0.90)
    parser.add_argument("--budget-seconds", type=float, default=120.0)
    parser.add_argument("--out", default=None)
    args = parser.parse_args()

    t_start = time.monotonic()
    # Pre-import heavy third-party libraries once before os.fork() (zero app/DB state).
    for mod_name in ("pytest", "fastapi", "pydantic", "pg8000.dbapi", "uvicorn"):
        importlib.import_module(mod_name)

    src_env = Path(args.env_dir).resolve()
    patch_path = Path(args.patch).resolve()
    tests_dir = Path(args.tests_dir).resolve()

    with tempfile.TemporaryDirectory(prefix="ch16996_mut_") as td:
        td_path = Path(td)
        oracle_root = td_path / "oracle"
        oracle_root.mkdir()
        oracle_env = _prepare_oracle_dir(src_env, patch_path, oracle_root)

        base_rc, base_out = _run_pytest_forked(
            oracle_env,
            tests_dir,
            expr="test_m1_rubric_validator or test_m4_reconcile_small_scale",
        )
        if base_rc != 0:
            sys.stderr.write(f"ERROR: unmutated oracle failed baseline tests:\n{base_out}\n")
            return 1

        results = []
        killed = 0
        survived = 0

        for spec in MUTANTS:
            m_start = time.monotonic()
            run_env = td_path / f"run_{spec.mutant_id}"
            shutil.copytree(oracle_env, run_env)
            target_file = run_env / spec.rel_path
            original = target_file.read_text(encoding="utf-8")

            if spec.old_snippet not in original:
                raise RuntimeError(
                    f"Mutant {spec.mutant_id}: target snippet not found in {spec.rel_path}"
                )

            mutated = original.replace(spec.old_snippet, spec.new_snippet, 1)
            if mutated == original:
                raise RuntimeError(f"Mutant {spec.mutant_id} produced a no-op mutation")

            ast.parse(mutated, filename=spec.rel_path)
            target_file.write_text(mutated, encoding="utf-8")

            diff_lines = list(
                difflib.unified_diff(
                    original.splitlines(),
                    mutated.splitlines(),
                    fromfile=f"a/{spec.rel_path}",
                    tofile=f"b/{spec.rel_path}",
                    lineterm="",
                    n=1,
                )
            )
            rc, out = _run_pytest_forked(run_env, tests_dir, expr=spec.pytest_expr)
            dur_ms = round((time.monotonic() - m_start) * 1000.0, 2)
            status = "KILLED" if rc != 0 else "SURVIVED"
            if status == "KILLED":
                killed += 1
            else:
                survived += 1

            first_fail = next(
                (
                    ln
                    for ln in out.splitlines()
                    if ln.startswith("FAILED ")
                    or "AssertionError" in ln
                    or "ValueError" in ln
                    or "DatabaseError" in ln
                    or "Error:" in ln
                ),
                out.splitlines()[-1] if out.splitlines() else "",
            )
            results.append(
                {
                    "mutant_id": spec.mutant_id,
                    "module": spec.module,
                    "file": spec.rel_path,
                    "ast_category": spec.ast_category,
                    "description": spec.description,
                    "status": status,
                    "exit_code": rc,
                    "duration_ms": dur_ms,
                    "evidence_line": first_fail[:240],
                    "diff": "\n".join(diff_lines),
                }
            )
            shutil.rmtree(run_env, ignore_errors=True)

    elapsed_s = round(time.monotonic() - t_start, 2)
    total = len(results)
    kill_rate = round(killed / total, 4) if total else 0.0
    passed = total >= 24 and kill_rate >= args.min_kill_rate and elapsed_s < args.budget_seconds

    report = {
        "schema_version": "1.0",
        "task_id": "edtech_queue_recover_harbor_16996",
        "status": "PASS" if passed else "FAIL",
        "summary": {
            "total_mutants": total,
            "killed": killed,
            "survived": survived,
            "kill_rate": kill_rate,
            "min_kill_rate": args.min_kill_rate,
            "elapsed_seconds": elapsed_s,
            "budget_seconds": args.budget_seconds,
        },
        "mutants": results,
    }
    payload = json.dumps(report, indent=2, sort_keys=True) + "\n"
    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(payload, encoding="utf-8")
    sys.stdout.write(payload)
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
