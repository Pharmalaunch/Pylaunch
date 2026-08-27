"""§16k: what the raster has to prove after it has been produced.

    After rasterisation, confirm that the raster exists, is non-empty, includes
    the complete composition bounds and preserves the entire Top Site Context
    Row, middle building, Bottom Utility Row, full legend and all flow layers
    inside the canvas. Compare a deterministic element-count manifest derived
    from the vector composition with the approved publication package and with
    the rasterized content bounds; rasterisation success alone is not a release
    criterion.                                                          -- §16k

**The element count comes from the file, and that is the whole point of it.**
Every other gate in this build reads `RenderedSheet.ledger`, which is what the
renderer says it drew. §16k asks for a manifest "derived from the vector
composition". Those were two documents until `80efd3f`: twenty-eight route
casings existed in the emitted SVG and in no ledger, and were painting over
equipment bodies while `G41_PRE_RASTER_COMPLETENESS` reported zero occlusions.
Nothing that read the ledger could have found them.

**What is deliberately not claimed here.** §16k closes with a blank-area scan
over every building envelope -- "a large unlabelled blank rectangle is a
blocking failure even when all rooms themselves render correctly". That is
§16l's unmapped-void figure, which this build reports at 35.6% of the drawn
envelope and cannot gate: there is no wall record, no residual-area record and
no §8e-2 residual space audit, so every void is unmapped by construction and no
input could produce another answer. The figure goes to the reviewer through the
open items; this gate does not imply the scan happened.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from decimal import Decimal
from pathlib import Path

from pharma_layout.model.enums import Severity
from pharma_layout.model.fdm import FacilityDataModel
from pharma_layout.render.canvas import RenderedSheet
from pharma_layout.render.manifest import manifest_for
from pharma_layout.render.release import RasterSheet
from pharma_layout.validate.gate import Evidence, GateContext, gate

#: The tags the canvas emits. Counted from the file rather than from a parse
#: tree: the composition is a flat sequence of self-contained elements with no
#: groups and no cascade, so there is nothing a parser would resolve that a
#: count would miss, and a 1.8 MB tree is built for no gain.
_DRAWN_TAGS: tuple[str, ...] = ("rect", "path", "text", "circle", "ellipse")

#: One element in the file is unclaimed by construction: the canvas ground,
#: written by `Canvas.write` itself. It is the whole sheet in the paper colour
#: beneath every layer, so it can occlude nothing -- there is nothing under it
#: -- and it belongs to the canvas rather than to any of the pages that slice
#: one ledger between them.
_GROUND = 1

#: The rounding of one integer height. Measured on both tracked fixtures the
#: raster's pixel height matches the viewBox exactly; a tolerance larger than
#: this would stop distinguishing a rounded edge from a cropped drawing.
_HEIGHT_SLACK = 1

_VIEWBOX = re.compile(r'viewBox="([^"]+)"')
#: The `viewBox` states four numbers and the extent is the last two.
_VIEWBOX_FIELDS = 4
#: How much of the file to read for the header. The `<svg>` element is first and
#: the font face that follows it is hundreds of kilobytes of base64.
_HEAD_BYTES = 512


def _rasters(ctx: GateContext) -> tuple[RasterSheet, ...]:
    return tuple(r for r in ctx.rasters if isinstance(r, RasterSheet))


def _sheets(ctx: GateContext) -> tuple[RenderedSheet, ...]:
    return tuple(s for s in ctx.sheets if isinstance(s, RenderedSheet))


def _model(ctx: GateContext) -> FacilityDataModel:
    assert isinstance(ctx.model, FacilityDataModel)
    return ctx.model


def _extent(vector: Path) -> tuple[Decimal, Decimal] | None:
    """The composition's own coordinate extent, from its viewBox."""
    head = vector.read_bytes()[:_HEAD_BYTES].decode("utf-8", "replace")
    found = _VIEWBOX.search(head)
    if not found:
        return None
    parts = found.group(1).split()
    if len(parts) != _VIEWBOX_FIELDS:
        return None
    return Decimal(parts[2]), Decimal(parts[3])


def _clipped(
    sheets: Sequence[RenderedSheet],
    raster: RasterSheet,
    per_unit: Decimal,
    wanted: frozenset[str],
) -> list[str]:
    """§16b's structural records, mapped to pixels and asked to be on the page.

    §16 on the two lanes: neither "may be reduced, clipped or dropped because of
    canvas pressure; the canvas grows instead". A record whose pixel rectangle
    runs off the raster is that failure, and it is the one a rasteriser produces
    by succeeding -- returning a picture of the top of the drawing.
    """
    out: list[str] = []
    for sheet in sheets:
        for entry in sheet.ledger:
            if entry.role not in wanted:
                continue
            right = Decimal(str(entry.rect.right)) * per_unit
            bottom = Decimal(str(entry.rect.bottom)) * per_unit
            left = Decimal(str(entry.rect.x)) * per_unit
            top = Decimal(str(entry.rect.y)) * per_unit
            if left < 0 or top < 0 or right > raster.width_px or bottom > raster.height_px:
                out.append(
                    f"{entry.role} {entry.owner_id or 'legend'} runs to "
                    f"({right:.0f}, {bottom:.0f}) on a {raster.width_px}x"
                    f"{raster.height_px} raster"
                )
    return out


def _structural_roles(model: FacilityDataModel) -> frozenset[str]:
    """The roles §16b calls structural and unconditional.

    Read off the manifest rather than listed again here, so a record added
    there is checked here without anybody remembering to.
    """
    return frozenset(r.role for r in manifest_for(model).records if r.structural)


@gate(
    id="G42_RASTER_RELEASE",
    title="Raster Release",
    spec_ref="§16k",
    severity=Severity.BLOCKING,
    requires=("G40_DRAWING_MANIFEST", "G41_PRE_RASTER_COMPLETENESS"),
    narrative="{rasters} raster(s) released: {empty} are empty, {short} do not carry the "
    "whole composition, {clipped} mandatory record(s) fall outside the canvas and "
    "{unclaimed} drawn element(s) no ledger entry claims.",
)
def raster_release(ctx: GateContext) -> Sequence[Evidence]:
    """Read the written file, not the intention to write one."""
    rasters = _rasters(ctx)
    sheets = _sheets(ctx)
    if not rasters or not sheets:
        return ()

    structural = _structural_roles(_model(ctx))

    empty: list[str] = []
    short: list[str] = []
    clipped: list[str] = []
    unclaimed = 0

    for raster in rasters:
        name = Path(raster.path).name
        if raster.byte_count <= 0 or raster.width_px <= 0 or raster.height_px <= 0:
            empty.append(
                f"{name}: {raster.byte_count} byte(s), "
                f"{raster.width_px}x{raster.height_px}"
            )
            continue

        vector = Path(raster.vector)
        extent = _extent(vector)
        if extent is None:
            short.append(f"{name}: its vector states no composition extent")
            continue
        view_w, view_h = extent
        per_unit = Decimal(raster.width_px) / view_w
        expected = int((view_h * per_unit).to_integral_value())
        if abs(expected - raster.height_px) > _HEIGHT_SLACK:
            short.append(
                f"{name}: {raster.height_px}px tall for a composition needing {expected}px"
            )
            continue

        drawn = vector.read_text(encoding="utf-8")
        emitted = sum(drawn.count(f"<{tag}") for tag in _DRAWN_TAGS)
        claimed = sum(
            e.primitive_count for s in sheets if s.path == raster.vector for e in s.ledger
        )
        unclaimed += max(0, emitted - _GROUND - claimed)
        clipped.extend(
            _clipped(
                [s for s in sheets if s.path == raster.vector], raster, per_unit, structural
            )
        )

    return (
        Evidence("rasters", str(len(rasters)), str(len(rasters))),
        Evidence("empty", str(len(empty)), "0", tuple(sorted(empty))),
        Evidence("short", str(len(short)), "0", tuple(sorted(short))),
        Evidence("clipped", str(len(clipped)), "0", tuple(sorted(clipped)[:8])),
        Evidence("unclaimed", str(unclaimed), "0"),
    )
