"""Plant-level requirement identity for Step 2.

Step 2's output is a plant equipment register, not a drug register. That change
is carried entirely by the three things in this module: a per-row traceability
id, an option-independent requirement family, and a stable identity for that
family that does not move between Option tiers.

**Nothing here reads a column by position.** Every accessor takes the header
index the caller built, because §1 forbids fixed column letters and a matrix
with one extra column inserted would otherwise be silently misread.
"""

from __future__ import annotations

from collections.abc import Sequence

__all__ = ["source_record_ids"]


def source_record_ids(rows: Sequence[tuple[object, ...]]) -> tuple[str, ...]:
    """§1's `SR-000001…`, one per row, in source order.

    Six digits rather than the minimum: an id that changes width partway down a
    portfolio sorts wrongly as text, and §0 puts the ceiling at 300+ products
    rather than at a number this can be fitted to.

    A counter is right here and wrong as durable identity -- inserting a row
    renumbers every row below it. :mod:`pharma_layout.model.lineid` is what
    survives an edit; this is what cites a position within one workbook.
    """
    return tuple(f"SR-{n:06d}" for n in range(1, len(rows) + 1))
