"""Step 2 §10 -- writing a combined workbook is releasing one.

`combine.write_sheets` puts bytes on disk. §10 calls that a *release*, and
attaches a condition to it: "Run A1-A13 in memory ... before writing", and
"A1-A12 are blocking. Do not release PASS until corrected." Those two sentences
make gating part of what writing means, not a step beside it.

This module exists because the gate cannot live in `combine`. §10's assertions
read the workbook's three tabs by name, so `matrix.assertions` imports
`matrix.combine` for those names -- and `combine` importing the assertions back
is a cycle. One module above both is where the two meet.

It also exists because *every* writer has to pass through it. The gate was wired
into the chain first and left three other paths -- the `combine` command, the
desktop app, and any future caller -- writing a Step 2 workbook nobody asked §10
about, which a later stage would then read as if it had. A function named for
the thing it does is harder to route around than a rule somebody has to
remember.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from pharma_layout.matrix.assertions import check_all, refuse_on_blocking
from pharma_layout.matrix.combine import sheets, write_sheets

if TYPE_CHECKING:  # pragma: no cover - typing only
    from collections.abc import Mapping
    from pathlib import Path

    from pharma_layout.matrix.combine import Combined
    from pharma_layout.report.xlsx import Sheet

__all__ = ["release", "write_release"]


def release(result: Combined, *, rules: Mapping[str, Any] | None = None) -> tuple[Sheet, ...]:
    """The three tabs, judged and cleared to be written.

    Separate from writing them so a caller that wants the tabs themselves -- a
    report, a preview, a test -- gets the same judgement as one that wants a
    file, rather than the unjudged tabs `sheets` returns.
    """
    built = sheets(result, rules=rules)
    refuse_on_blocking(check_all(built))
    return built


def write_release(
    result: Combined, path: Path, *, rules: Mapping[str, Any] | None = None
) -> Path:
    """Judge the workbook, then write the tabs that were judged.

    The same objects, not a second build: `sheets` is a pure function of its two
    arguments and would return an identical workbook today, and one edit away
    from a file nobody checked.
    """
    return write_sheets(release(result, rules=rules), path)
