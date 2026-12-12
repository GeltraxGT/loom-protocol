"""Loom Protocol: concurrency as textile (simulation only).

Public API: ``simulate(policy, scenario, seed, **params) -> dict`` of
JSON-serialisable metrics, ``generate_jobs`` for the seeded job stream,
``draft_masks`` / ``draft_order`` for the pattern draft. Policies:
``loom``, ``thread_pool``, ``event_loop``. Scenarios: ``uniform``,
``patterned``, ``mismatched``, ``bursty``, ``fault``. See loom.core.
"""

from .core import (
    POLICIES,
    SCENARIOS,
    Job,
    draft_masks,
    draft_order,
    generate_jobs,
    simulate,
)

__all__ = [
    "POLICIES",
    "SCENARIOS",
    "Job",
    "draft_masks",
    "draft_order",
    "generate_jobs",
    "simulate",
]
