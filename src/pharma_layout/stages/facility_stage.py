"""Group 3 -- the room and equipment registers, the floor plan, the schematics.

Reads the Step 2 workbook and, where one exists, the Vendor List; derives rooms
from the operations, places them, draws them, and writes the five files a
reviewer actually looks at.

**This group imports nothing from groups 1 or 2.** It reads their *files*, with
its own reader, carrying its own copies of the tab names. That independence is
real rather than incidental -- it is what lets the facility be rebuilt from a
hand-edited matrix with no vendor list at all, and it is enforced by the stage
import guard rather than left to review.

**An absent Vendor List is ordinary.** Two matrix tabs are enough to build a
facility; group 2 has not necessarily run, and refusing here would make a
perfectly buildable plant conditional on a lookup nobody asked for.
"""

from __future__ import annotations

from pathlib import Path

from pharma_layout.config.resolved import ResolvedConfig
from pharma_layout.stages.contracts import (
    FacilityInputs,
    FacilityResult,
    assert_em2,
    assert_vendor_list,
)

__all__ = ["run"]


def run(inputs: FacilityInputs, out_dir: Path, config: ResolvedConfig) -> FacilityResult:
    """Build and write the facility package."""
    from pharma_layout.pipeline import RunContext, generate  # noqa: PLC0415

    assert_em2(inputs.em2)
    # The matrix goes in too: the columns alone cannot say whether these two
    # files are of each other, and a pair that is not joins to nothing in
    # silence. What comes back is the route that matched them, which travels out
    # with the result rather than being inferred by whoever reads a price.
    route = (
        assert_vendor_list(inputs.vendor_list, em2=inputs.em2)
        if inputs.vendor_list is not None
        else ""
    )
    out_dir.mkdir(parents=True, exist_ok=True)

    context = RunContext.build(
        config,
        out_dir,
        sheet=inputs.sheet,
        option=inputs.option,
        vendor_choice=inputs.vendor_choice,
        vendor_list=inputs.vendor_list,
        strict=inputs.strict,
        allow_fail=inputs.allow_fail,
    )
    result = generate(inputs.em2, context)

    return FacilityResult(
        artifacts=tuple(result.artifacts),
        model=result.model,
        scale=context.scale,
        formatter=context.formatter,
        rooms=result.model.counts.rooms,
        corridors=result.model.counts.corridors,
        blocking=tuple(r.gate_id for r in result.validation.blocking),
        join_route=route,
    )
