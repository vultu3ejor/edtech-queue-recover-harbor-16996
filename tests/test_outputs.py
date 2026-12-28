# SPDX-License-Identifier: MIT
"""Unified pytest entrypoint exporting all M1 through M4 verification tests."""

from __future__ import annotations

from test_m1_dlq import (
    test_m1_dlq_small_scale_routing,
    test_m1_poison_pill_dlq_and_exponential_backoff,
    test_m1_rubric_validator_and_exponential_backoff,
    test_m1_seed_determinism_and_outage_baseline,
)
from test_m2_leases import (
    test_m2_concurrent_16_workers_skip_locked_and_monotonic_fencing,
    test_m2_zombie_reclamation_and_full_queue_drain,
)
from test_m3_locks import (
    test_m3_canonical_locks_16_workers_zero_deadlocks,
    test_m3_rollup_accuracy_boundary_and_503_mapping,
)
from test_m4_reconcile import (
    test_m4_append_only_reconcile_awards_immutability_and_idempotency,
    test_m4_reconcile_small_scale_invariants,
)

__all__ = [
    "test_m1_dlq_small_scale_routing",
    "test_m1_poison_pill_dlq_and_exponential_backoff",
    "test_m1_rubric_validator_and_exponential_backoff",
    "test_m1_seed_determinism_and_outage_baseline",
    "test_m2_concurrent_16_workers_skip_locked_and_monotonic_fencing",
    "test_m2_zombie_reclamation_and_full_queue_drain",
    "test_m3_canonical_locks_16_workers_zero_deadlocks",
    "test_m3_rollup_accuracy_boundary_and_503_mapping",
    "test_m4_append_only_reconcile_awards_immutability_and_idempotency",
    "test_m4_reconcile_small_scale_invariants",
]
