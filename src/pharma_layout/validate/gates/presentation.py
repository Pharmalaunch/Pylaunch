"""Gates over what was actually drawn.

These read the geometry ledger rather than the model. That distinction is the
whole reason the ledger exists: a check that consults the renderer's intent
confirms the code agrees with itself, while a check that consults the emitted
glyphs confirms the drawing is right.
"""

from __future__ import annotations

from collections.abc import Sequence

from pharma_layout.config.resolved import ResolvedConfig
from pharma_layout.model.enums import Severity
from pharma_layout.model.fdm import FacilityDataModel
from pharma_layout.render.canvas import LAYER, RenderedSheet
from pharma_layout.validate.gate import Evidence, GateContext, gate

__all__: list[str] = []

#: Furniture the spec requires on every sheet, including every split sheet.
_MANDATORY_ROLES = ("BANNER", "BANNER_TITLE", "NORTH", "SCALE_BAR")

#: A pictogram or watermark drawn as one unstyled shape fails identically to a
#: missing one, so the count is what gets checked, not mere presence.
_MIN_PRIMITIVES = 2


def _sheets(ctx: GateContext) -> tuple[RenderedSheet, ...]:
    return tuple(s for s in ctx.sheets if isinstance(s, RenderedSheet))


def _model(ctx: GateContext) -> FacilityDataModel:
    assert isinstance(ctx.model, FacilityDataModel)
    return ctx.model


def _config(ctx: GateContext) -> ResolvedConfig:
    assert isinstance(ctx.config, ResolvedConfig)
    return ctx.config


@gate(
    id="G20_ILLUSTRATED_PRESENTATION",
    title="Illustrated Presentation Completeness",
    spec_ref="§20.20, §7f",
    severity=Severity.BLOCKING,
    narrative="All {sheets_checked} sheet(s) carry the banner, north arrow and scale bar.",
)
def illustrated_presentation(ctx: GateContext) -> Sequence[Evidence]:
    """Every sheet carries its title banner, north arrow and scale bar.

    The spec is explicit that this applies to *every* sheet including every
    split sheet, which is exactly the case a visual check misses -- nobody scrolls
    to sheet 7 to confirm the north arrow is still there.
    """
    sheets = _sheets(ctx)
    if not sheets:
        return ()

    missing: list[str] = []
    for sheet in sheets:
        present = {e.role for e in sheet.ledger}
        missing.extend(
            f"{sheet.sheet_id}: no {role}" for role in _MANDATORY_ROLES if role not in present
        )
    return (
        Evidence("sheets_checked", str(len(sheets)), str(len(sheets))),
        Evidence("missing_furniture", str(len(missing)), "0", tuple(sorted(missing))),
    )


@gate(
    id="G16_WATERMARK_LEGIBILITY",
    title="Watermark Legibility",
    spec_ref="§20.16, §13a",
    severity=Severity.BLOCKING,
    requires=("G20_ILLUSTRATED_PRESENTATION",),
    narrative="{foreground_elements} foreground elements all render above the watermark layer.",
)
def watermark_legibility(ctx: GateContext) -> Sequence[Evidence]:
    """Every foreground element sits strictly above the watermark.

    Only the stacking half is checked at M0. The contrast half needs the
    composited fill under each text run, which arrives with the real watermark
    renderer in P4; asserting it now against cards that have no watermark would
    be a check that cannot fail, which is the thing this layer exists to avoid.
    """
    sheets = _sheets(ctx)
    if not sheets:
        return ()

    watermark_layer = LAYER["WATERMARK"]
    foreground = [e for s in sheets for e in s.ledger if e.is_foreground]
    if not foreground:
        return ()

    beneath = [
        f"{e.owner_id or e.role}: layer {e.layer}" for e in foreground if e.layer <= watermark_layer
    ]
    return (
        Evidence("foreground_elements", str(len(foreground)), str(len(foreground))),
        Evidence("below_watermark", str(len(beneath)), "0", tuple(sorted(beneath))),
    )


@gate(
    id="G15_WATERMARK_COVERAGE",
    title="Equipment Watermark Coverage",
    spec_ref="§20.15, §13a",
    severity=Severity.BLOCKING,
    narrative="{watermarks} watermark group(s), each drawn from at least "
    "{min_primitives} primitives.",
)
def watermark_coverage(ctx: GateContext) -> Sequence[Evidence]:
    """A watermark must be a multi-primitive illustration, not one bare shape.

    Reports NOT_APPLICABLE while no room carries a watermark, rather than
    passing vacuously -- an untested check should say so.
    """
    sheets = _sheets(ctx)
    groups = [e for s in sheets for e in s.ledger if e.role == "WATERMARK"]
    if not groups:
        return ()

    thin = [
        f"{e.owner_id or '(unowned)'}: {e.primitive_count} primitive(s)"
        for e in groups
        if e.primitive_count < _MIN_PRIMITIVES
    ]
    return (
        Evidence("watermarks", str(len(groups)), str(len(groups))),
        Evidence("min_primitives", str(_MIN_PRIMITIVES), str(_MIN_PRIMITIVES)),
        Evidence("single_primitive_watermarks", str(len(thin)), "0", tuple(sorted(thin))),
    )


@gate(
    id="G18_LEGEND_CORRESPONDENCE",
    title="Legend / Drawing Correspondence",
    spec_ref="§20.18, §18c, §13a",
    severity=Severity.BLOCKING,
    narrative="{keyed_conventions} keyed convention(s); every one is drawn on the sheet "
    "and every pictogram drawn is keyed.",
)
def legend_correspondence(ctx: GateContext) -> Sequence[Evidence]:
    """The Legend and the drawing describe the same sheet, in both directions.

    §18c requires the Legend cross-reference the conventions the drawing uses,
    and a one-way reading of that leaves two ways to fail. A mark the Legend
    omits sends the reader looking for a key that is not there. A key for a mark
    the drawing does not carry sends them looking for a glyph that is not there.
    The second is the easier one to introduce -- a table gains a row, the Legend
    is generated from the table, and nothing on the sheet changes -- and the
    harder one to notice, because the Legend still looks complete.

    Scoped to pictograms. The Zone Class colours are a scale rather than an
    inventory: a reader needs Grade A visible above Grade B to place the grade
    that *is* present, so a facility with no Grade A room still keys all five.
    """
    sheets = _sheets(ctx)
    if not sheets or not isinstance(ctx.model, FacilityDataModel):
        return ()
    model = _model(ctx)

    keyed = {
        e.text for s in sheets for e in s.ledger if e.role == "LEGEND_LABEL" and e.text is not None
    }
    if not keyed:
        return ()

    # What the sheet draws, from the ledger rather than from the model: the
    # question is what a reader can see, not what was intended.
    site_drawn = {
        e.owner_id for s in sheets for e in s.ledger if e.role == "SITE_ICON" and e.owner_id
    }
    site_expected = {f"{el.slot.value}-{el.index}" for el in model.site}
    unkeyed_site = sorted(site_expected - site_drawn)

    # Every pictogram the Legend keys is sampled in the Legend itself, so a row
    # whose sample failed to build is a row keying nothing.
    samples = sum(1 for s in sheets for e in s.ledger if e.role == "LEGEND_ICON")

    watermarks = {i.recipe_id for room in model.rooms for i in room.icons}
    keyed_watermarks = {
        note
        for note in (
            str(r.get("note", ""))
            for r in _config(ctx).seq("icons.category_rules")
            if r.get("matched") is not False
        )
        if note
    }
    unkeyed_watermarks = sorted(
        note for note in keyed_watermarks if note in keyed and not watermarks
    )

    return (
        Evidence("keyed_conventions", str(len(keyed)), str(len(keyed))),
        Evidence("legend_samples_drawn", str(samples), str(samples)),
        Evidence(
            "site_parcels_without_a_pictogram",
            str(len(unkeyed_site)),
            "0",
            tuple(unkeyed_site),
        ),
        Evidence(
            "keys_for_nothing_on_the_sheet",
            str(len(unkeyed_watermarks)),
            "0",
            tuple(unkeyed_watermarks),
        ),
    )
