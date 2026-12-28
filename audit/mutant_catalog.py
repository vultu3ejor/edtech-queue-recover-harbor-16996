# SPDX-License-Identifier: MIT
"""Catalog of 24 AST-verified domain mutants across all 4 EdTech recovery pillars."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class MutantSpec:
    mutant_id: str
    module: str
    rel_path: str
    ast_category: str
    description: str
    old_snippet: str
    new_snippet: str
    pytest_expr: str


from mutant_specs_p12 import P12_MUTANTS  # noqa: E402
from mutant_specs_p34 import P34_MUTANTS  # noqa: E402

MUTANTS: tuple[MutantSpec, ...] = P12_MUTANTS + P34_MUTANTS
