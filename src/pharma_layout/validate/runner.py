"""Gate execution.

Runs every enabled gate in dependency order, feeding each result forward so a
gate whose prerequisite failed reports BLOCKED rather than producing a
misleading answer of its own.

Importing this module registers the gates: the decorator populates the registry
at import time, so the set of checks is discovered rather than listed in two
places that can drift.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace

from pharma_layout.model.enums import Severity
from pharma_layout.validate import gates as _gates  # noqa: F401 - registers the gate set
from pharma_layout.validate.gate import GateContext, GateResult, ValidationReport, registry

__all__ = ["run_gates"]


def run_gates(
    ctx: GateContext, *, severity_for: Callable[[str], Severity | None]
) -> ValidationReport:
    """Execute the registered gates.

    ``severity_for`` returns ``None`` for a gate the configuration disabled.
    A disabled gate is omitted from the report entirely rather than recorded as
    passing -- claiming a check succeeded when it never ran is the failure mode
    this whole layer exists to prevent.
    """
    results: dict[str, GateResult] = {}
    for check in registry.all():
        severity = severity_for(check.gate_id)
        if severity is None:
            continue
        # Rebuild the context each time so a gate sees every prior result but
        # cannot mutate what an earlier one recorded.
        #
        # `replace` rather than a field-by-field copy: the list left `rasters`
        # behind on the day it was added, and every gate reading it saw an
        # empty tuple and reported NOT_APPLICABLE -- a check that never ran,
        # recorded as one that did not apply, which is the failure this layer
        # exists to prevent. A copy that names its fields has to be edited
        # every time the context grows; this one cannot be forgotten.
        step = replace(ctx, results=dict(results))
        results[check.gate_id] = check.run(step, severity)

    return ValidationReport(results=tuple(results[k] for k in sorted(results)))
