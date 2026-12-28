# License and Provenance Statement

## Task Identification

| Field | Value |
| --- | --- |
| Task ID | `edtech_queue_recover_harbor_16996` |
| Track / Category | `B4-edtech-incident-diagnosis-recovery` |
| Repository | `edtech_queue_recover_harbor_16996` |
| Delivery Date (UTC) | `2026-12-28` |
| Contributor | `BirchDeploy` |

## Originality and Provenance

All task specifications, degraded incident workspaces, synthetic incident logs, reference and alternative recovery patches, verification tests, mutation catalogs, milestone DAG definitions, synthetic online-education datasets (`seed=616996`), and audit scripts in this repository were authored clean-room by `BirchDeploy` specifically for this delivery.

This delivery was not created by stripping code from any third-party repository or re-packaging confidential employer, school, learner, or proprietary source code. All synthetic courses (`CRS-01` through `CRS-12`), learners (`LRN-0001` through `LRN-0420` using `@edtech.example.test` per RFC 2606), rubric submissions, and outage telemetry are generated deterministically offline for reproducible verification.

## License Grant and AI Training / Evaluation Rights

All original materials in this repository are licensed under the MIT License (full text below).

In addition to the permissions in the MIT License, the contributor grants the commissioning party, the platform, and their designated licensees a perpetual, irrevocable, worldwide, non-exclusive, royalty-free, transferable, and sublicensable license to use, copy, store, distribute, publicly display, modify, adapt, translate, reformat, and create derivative works from all original materials in this repository for:

- Training, pre-training, post-training, fine-tuning, reinforcement learning, and distillation of artificial intelligence and machine learning models.
- Automated and human benchmark evaluation, scoring, calibration, and safety or anti-cheat auditing.
- Redaction, re-packaging, synthetic augmentation, and incorporation into internal or commercial benchmark datasets.

## Data Hygiene and Compliance Attestation

Before delivery, the repository was scanned with automated SPDX license policy (`--strict-unknown --fail-on-weak-copyleft`), secret regex, and PII checks. The contributor attests that this repository contains:

- No real production data, student records, grades, or internal corporate logs.
- No live credentials, API tokens, cloud access keys, GitHub personal access tokens, or private cryptographic keys.
- No real personal identifying information (no real names, emails, phone numbers, national IDs, or public IPs).
- Zero copyleft and zero weak-copyleft dependencies (pure-Python `pg8000==1.31.2` under BSD-3-Clause replaces LGPL PostgreSQL drivers, and pure-stdlib ASGI invocation in tests avoids MPL-2.0 transitive packages so all runtime and verification dependencies remain strictly permissive).

## Third-Party Dependencies and Assets

All container images and Python packages used in this repository are strictly permissive and documented below. See `audit/spdx_inventory.json` for the machine-readable inventory.

| Component | Version | Ecosystem | SPDX License | Source URL | Usage Scope |
| --- | --- | --- | --- | --- | --- |
| `python:3.12-slim` | `3.12` | Docker / Python | `PSF-2.0` | `https://hub.docker.com/_/python` | Runtime base image |
| `postgres:16-alpine` | `16` | Docker / Database | `PostgreSQL` | `https://hub.docker.com/_/postgres` | Offline relational store |
| `fastapi` | `0.115.6` | Python | `MIT` | `https://pypi.org/project/fastapi/0.115.6/` | Recovery & queue HTTP API |
| `uvicorn` | `0.32.1` | Python | `BSD-3-Clause` | `https://pypi.org/project/uvicorn/0.32.1/` | ASGI server |
| `pydantic` | `2.10.3` | Python | `MIT` | `https://pypi.org/project/pydantic/2.10.3/` | Request/response schemas |
| `pg8000` | `1.31.2` | Python | `BSD-3-Clause` | `https://pypi.org/project/pg8000/1.31.2/` | Pure-Python PostgreSQL 16 driver |
| `pyyaml` | `6.0.2` | Python | `MIT` | `https://pypi.org/project/PyYAML/6.0.2/` | Task metadata serialization |
| `pytest` | `8.3.4` | Python | `MIT` | `https://pypi.org/project/pytest/8.3.4/` | Verification test runner |
| `ruff` | `0.8.4` | Python | `MIT` | `https://pypi.org/project/ruff/0.8.4/` | Static lint gate |

## Verification Artifacts

- `audit/compliance_scan.txt`: automated strict zero-copyleft SPDX, secret regex, and PII scan summary.
- `audit/spdx_inventory.json`: structured SPDX dependency inventory.
- `audit/SHA256SUMS`: deterministic SHA-256 integrity manifest covering repository files.
- `audit/mutation_report.json`: AST/domain mutation testing report across 24 mutants.
- `audit/milestones_report.json`: DAG topological sort, M1-M4 checkpoint replay, and `milestones/trace.jsonl` report.
- `audit/model_trial_log.jsonl`, `audit/model_trial_report.md`, and `audit/anti_cheat_audit.md`: isolated model trial trace and anti-cheat audit record.

## MIT License

Copyright (c) 2026 BirchDeploy

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
