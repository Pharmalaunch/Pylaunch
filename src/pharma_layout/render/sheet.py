"""Sheet composition.

**The renderer draws the placements it is given. It never computes its own.**
That is the single rule this module exists to keep. A renderer that re-derived
positions would be a second layout engine, and the two would drift -- which is
how a drawing and a register come to state different things about the same
facility. Card rectangles, corridor bands and door symbols all come out of the
model; sheet extents are the building envelope plus a margin.

Composition only. The card itself lives in :mod:`~pharma_layout.render.card` and
the legend in :mod:`~pharma_layout.render.legend`, because each is a substantial
piece of typography with its own rules and neither should be read through the
other.
"""

from __future__ import annotations

import base64
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from importlib import resources
from pathlib import Path
from typing import Final

from pharma_layout.config.resolved import ResolvedConfig
from pharma_layout.derive.heights import prevailing
from pharma_layout.errors import RenderError
from pharma_layout.layout.cells import CellSizer, baseline, line_box
from pharma_layout.layout.plan import item_dimensions
from pharma_layout.layout.sheets import KIND_CAMPUS, KIND_LEGEND_INDEX, KIND_PANEL
from pharma_layout.metrics import FontMetrics, metrics_for
from pharma_layout.model.dim import Dim, DimFormatter
from pharma_layout.model.entities import (
    Building,
    Corridor,
    Door,
    EquipmentPlacement,
    FlowLeg,
    Room,
    SheetPlan,
    Shutter,
    SiteElement,
    VehicleRoute,
)
from pharma_layout.model.enums import Confidence, Edge, FlowKind, SiteSlot
from pharma_layout.model.fdm import FacilityDataModel
from pharma_layout.model.geometry import Point, Polyline, Rect
from pharma_layout.model.panels import PanelView, panel
from pharma_layout.model.units import Scale, Units
from pharma_layout.naming import artifact_name
from pharma_layout.render.canvas import Canvas, RenderedSheet, casing_width
from pharma_layout.render.card import CardPainter, CardStyle
from pharma_layout.render.casing import withhold
from pharma_layout.render.equipment import EquipmentPainter, EquipmentStyle
from pharma_layout.render.lane import AnnotationLane, Callout, LaneStyle
from pharma_layout.render.legend import DELIVERY_MARK, Drawn, LegendPainter, LegendStyle
from pharma_layout.render.pages import (
    PageStyle,
    campus_depth,
    index_depth,
    paint_campus,
    paint_index,
)
from pharma_layout.render.panels import layers_for
from pharma_layout.render.recipes import RecipeBook, emit
from pharma_layout.render.schedule import Row, SchedulePainter, ScheduleStyle
from pharma_layout.render.zones import ZoneRunPainter, ZoneRunStyle, ZoneSpine

__all__ = ["SheetStyle", "render_sheets"]

_PAD = Units(Decimal(28))
#: Depth of the strip below the legend, which carries the graphic scale bar.
_FOOTER_H = Units(Decimal(64))
#: Clear paper between two pages of a split File 2, with the page rule in it.
_PAGE_GAP = Units(Decimal(72))
#: Below this many pages there is no set, so nothing needs numbering.
_A_SET: Final = 2
#: Title block. The depth is summed from these rather than fixed, so the band
#: grows to hold what it carries instead of the lines closing up on each other.
_BANNER_INSET = Units(Decimal(20))
_BANNER_LEFT = Units(Decimal(26))
#: Clear space inside the band above the title and below the note, and between
#: each of the three blocks. Equal top and bottom: the band was padded 19 above
#: and 12 below, which reads as type sliding off the foot of its own block.
_BANNER_PAD: Final = Decimal(14)
_BANNER_GAP: Final = Decimal(5)
_BANNER_TITLE_SIZE: Final = Decimal(20)
_BANNER_SUB_SIZE: Final = Decimal(11)
_BANNER_SUB_TRACKING: Final = Decimal("0.4")
_BANNER_NOTE_SIZE: Final = Decimal("9.5")
#: What the title block says the sheet is, and the pill around it.
#:
#: It read `ILLUSTRATIVE / NOT-TO-SCALE` on all eight pages of a drawing whose
#: own scale bar, at the foot of each of them, measured four real metres and
#: printed the rate. Both statements were about the same sheet and one of them
#: was false -- the §22g defect the scale-bar caption three hundred lines below
#: was rewritten twice to avoid, while this said the opposite in larger type at
#: the head of the page.
#:
#: The two say one thing now, and they say it in their own registers: this is a
#: pill and that is a sentence, so sharing a literal would make one of them
#: read wrongly. What binds them is
#: `TestNothingElseOnTheSheetContradictsTheBar`, which asks the whole sheet
#: rather than one role -- scoping the old rule to `SCALE_LABEL` is exactly how
#: this survived.
_BANNER_STAMP: Final = "TO SCALE / ARRANGEMENT ASSUMED"
_BANNER_STAMP_SIZE: Final = Decimal(10)
_BANNER_STAMP_TRACKING: Final = Decimal("1.1")
_BANNER_STAMP_PAD_X: Final = Decimal(14)
_BANNER_STAMP_PAD_Y: Final = Decimal(18)
#: Width kept clear on the right of the banner for the stamp and the revision
#: line, so the product run wraps before it reaches them. The stamp measures
#: 240 units in the pill against this; it was 219 before and the wording that
#: replaced it is the longest that still clears the run.
_BANNER_STAMP_RESERVE = Units(Decimal(300))
#: Margin from a corridor band's ends to its service annotations, the side of
#: the chip that keys a zone it serves, and the length of the flow arrow.
_CORRIDOR_INSET = Units(Decimal(22))
_CORRIDOR_CHIP = Units(Decimal(17))
_CORRIDOR_ARROW = Units(Decimal(44))
#: The `format.text_case` value that sets the sheet in capitals.
_UPPER: Final = "upper"
#: The `card.detail_level` value that drops the equipment detail from the sheet.
_SPEC_CARD: Final = "spec"
#: Offset and opacity of the shadow under a corridor band. Cards take theirs
#: from ``card.shadow_*``; the band matches so the sheet has one light source.
_BAND_SHADOW = (Decimal("2.5"), Decimal("0.10"))
#: Side of the pictogram inside a site parcel.
_SITE_GLYPH = Decimal(34)
#: Depth of the paper run that punches a door opening through a card wall.
_WALL_BREAK = Decimal(5)

#: The clear-width label beside a door opening. Small: it is a check somebody
#: makes deliberately, not something the drawing should shout, and it sits in
#: the corridor where the flow lines already are.
_DOOR_LABEL_SIZE = Decimal("7.5")
#: How far off the wall the label sits, clear of the opening break above it.
_DOOR_LABEL_OFFSET = Decimal(9)
#: The delivery mark sits a line further out than the width it qualifies, and
#: smaller: the width is the number a reader came for, the mark is why it does
#: not settle the question. Its offset is derived from the width label's rather
#: than chosen, because the two are one stack -- a door in a bottom wall draws
#: both upward, and eighteen units cleared the label by a tenth of a unit.
_DELIVERY_MARK_SIZE = Decimal("6.4")
_DELIVERY_MARK_GAP = Decimal("3.5")
_DELIVERY_MARK_OFFSET = _DOOR_LABEL_OFFSET + _DOOR_LABEL_SIZE + _DELIVERY_MARK_GAP

#: Type size in the annotation lane. Smaller than a card's, because a callout
#: is read once when a reader follows its leader rather than scanned across the
#: plan, and because the lane's width is charged to the canvas.
_CALLOUT_SIZE: Final = Decimal("8.2")

#: The provenance strip at the foot: small, right-aligned, out of the way of the
#: scale bar on the left. It is a record somebody consults, not something the
#: drawing should announce.
_PROVENANCE_SIZE = Decimal("8.5")
_PROVENANCE_LEADING = Decimal(11)
_PROVENANCE_FOOT = Decimal(34)

#: The corridor clear width, printed at the band's right end where the service
#: annotation is not.
_CORRIDOR_WIDTH_SIZE = Decimal("7.5")
_CORRIDOR_WIDTH_PAD = Decimal(10)

#: How deep a lane is drawn when it resolved no children, and how far it sits
#: from the building. A lane with nothing in it still has to be somewhere: §16
#: forbids dropping it, so what a reader sees is an empty band rather than an
#: absence they have to notice.
_EMPTY_LANE_DEPTH: Final = Decimal(56)
_EMPTY_LANE_GAP: Final = Decimal(24)
#: Dashed, and lighter than a site parcel's own outline. §16a classes the lane
#: backing as presentation with zero physical area, so it must not read as a
#: wall or a boundary -- §16l fails a "non-physical grouping frame that appears
#: as building area".
_LANE_DASH: Final = "3 4"

#: The line under a utility element: smaller than its name, because the name is
#: what a reader looks for and the counts are what they check.
_SITE_CAPTION_SIZE = Decimal("7.5")

#: A panel's own heading, above the filtered plan.
_PANEL_HEADING_SIZE = Decimal("12")
_PANEL_QUESTION_SIZE = Decimal("8.5")
_PANEL_HEADING_LEADING = Decimal(16)
#: The dash the personnel trace is drawn with, against the solid material one, so
#: the two are told apart by pattern and not by colour alone -- which they follow
#: the same path, they must be. Matches the reference's 7-on 4-off.
_PERSONNEL_FLOW_DASH: Final = "7 4"

#: Route and flow-leg pen weights. Named because the casing beneath each is
#: derived from them: a literal repeated at the stroke and at the clearance
#: would let the two drift, and a casing cleared for the wrong width is a
#: casing that still covers an edge.
_ROUTE_W: Final = Decimal("3.2")
_FLOW_W: Final = Decimal("2.2")


@dataclass(frozen=True, slots=True)
class SheetStyle:
    """Every colour and font the sheet draws with.

    Loaded from ``palette`` rather than hard-coded. §7f is the clause a reviewer
    is most likely to want to argue with -- it governs how the whole drawing
    reads -- and a palette in code is the one part of it they could not change
    without a release.
    """

    paper: str
    card_paper: str
    ink: str
    ink_soft: str
    ink_muted: str
    shadow: str
    banner: str
    banner_text: str
    banner_sub: str
    banner_meta: str
    accent: str
    corridor_fill: str
    corridor_stroke: str
    corridor_label_fill: str
    corridor_label_text: str
    site_fill: str
    site_stroke: str
    utility_fill: str
    utility_stroke: str
    boundary: str
    route: str
    material_flow: str
    personnel_flow: str
    shutter_fill: str
    equipment_fill: str
    equipment_stroke: str
    sans: str
    serif: str

    @classmethod
    def from_config(cls, config: ResolvedConfig) -> SheetStyle:
        return cls(**{f: str(config.text(f"palette.{f}")) for f in cls.__slots__})


def render_sheets(
    model: FacilityDataModel,
    config: ResolvedConfig,
    formatter: DimFormatter,
    scale: Scale,
    out_dir: Path,
    *,
    metrics: FontMetrics | None = None,
    style: SheetStyle | None = None,
    banner_note: str | None = None,
) -> tuple[RenderedSheet, ...]:
    """Draw one sheet per building from the packed model.

    ``banner_note`` overrides the title block's caption. The default names the
    drawing as File 2 of the two-file package; File 3's schematic diagrams pass
    their own -- naming the flow they isolate -- so a page that is not File 2
    does not carry File 2's caption.
    """
    metrics = metrics or metrics_for(config)
    style = style or SheetStyle.from_config(config)
    out_dir.mkdir(parents=True, exist_ok=True)
    building = model.buildings[0]

    # The banner sits above the plot, so everything below it shifts down by the
    # banner's own height rather than the drawing being redrawn to fit. That
    # height is measured, not fixed: the product run in the title block wraps,
    # and a facility making two hundred products states all two hundred. The
    # foot of the sheet is deeper than the side margins because the scale bar
    # lives there, below the legend, and a margin sized for whitespace would put
    # the two on top of each other.
    extent = _drawn_extent(model, building, config, metrics)
    width = extent.right + _PAD
    banner = _BannerBox.measure(model, metrics, width)
    shift = banner.band.bottom + _PAD
    plan_depth = extent.bottom + shift + _FOOTER_H

    # Every planned page is measured before any is painted: they share one file
    # stacked vertically, and the canvas has to know the total before the first
    # glyph lands. §18a makes File 2 a set past the split threshold and is
    # explicit that each is a page inside the one output, never a separate file.
    plans = model.sheets or (
        SheetPlan(sheet_id="S01", index=1, kind="single", building_id=None, room_ids=()),
    )
    depths = tuple(_page_depth(plan, model, plan_depth, banner.band.bottom) for plan in plans)
    height = sum(depths, Units(Decimal(0))) + _PAGE_GAP * Decimal(len(plans) - 1)

    canvas = Canvas(
        sheet_id=plans[0].sheet_id,
        width=width,
        height=height,
        max_bytes=config.integer("limits.max_svg_bytes"),
        pretty=config.flag("output.svg_pretty"),
        upper=_upper(config, metrics),
    )

    sizer = CellSizer.from_config(config, scale, metrics)
    card = CardPainter.from_config(
        config,
        sizer,
        metrics,
        formatter,
        CardStyle(
            ink=style.ink,
            ink_soft=style.ink_soft,
            ink_muted=style.ink_muted,
            tag_fill=style.card_paper,
            tag_stroke=style.ink_soft,
            tag_text=style.ink,
            badge_fill=style.ink,
            badge_text=style.card_paper,
            footer_fill=style.card_paper,
            shadow=style.shadow,
            paper=style.paper,
            sans=style.sans,
            serif=style.serif,
        ),
    )
    legend = LegendPainter.from_config(config, metrics) if config.flag("legend.enabled") else None

    _embed_font(canvas, config)

    page_style = PageStyle(
        ink=style.ink,
        ink_soft=style.ink_soft,
        ink_muted=style.ink_muted,
        paper=style.paper,
        card_paper=style.card_paper,
        band=style.corridor_fill,
        boundary=style.boundary,
        sans=style.sans,
        serif=style.serif,
    )
    rendered: list[RenderedSheet] = []
    marks: list[int] = []
    top = Units(Decimal(0))

    for plan, depth in zip(plans, depths, strict=True):
        marks.append(len(canvas.ledger))
        # Furniture first, and from one place. §20 requires the banner, north
        # arrow and scale bar on every sheet including every split sheet, and a
        # page that painted its own could forget one.
        _banner(
            canvas,
            config=config,
            style=style,
            metrics=metrics,
            box=banner.at(top),
            note=banner_note,
        )
        _north_arrow(canvas, style=style, width=width, banner=top + banner.band.bottom)
        _scale_bar(canvas, style=style, metrics=metrics, height=top + depth, scale=scale)
        _provenance(
            canvas,
            model=model,
            config=config,
            style=style,
            metrics=metrics,
            scale=scale,
            width=width,
            height=top + depth,
        )
        _page_mark(canvas, plan, len(plans), style=style, metrics=metrics, width=width, top=top)
        if plan.kind == KIND_CAMPUS:
            paint_campus(
                canvas,
                model,
                style=page_style,
                metrics=metrics,
                spine=ZoneSpine.from_config(config),
                tint=config.decimal("zone_runs.tint_opacity"),
                top=top + banner.band.bottom,
                width=width,
            )
        elif plan.kind == KIND_LEGEND_INDEX:
            paint_index(
                canvas,
                model,
                plans,
                style=page_style,
                metrics=metrics,
                top=top + banner.band.bottom,
                width=width,
            )
        else:
            view = panel(plan.panel_code) if plan.kind == KIND_PANEL else None
            if view is not None:
                _panel_heading(
                    canvas, view, style=style, metrics=metrics, top=top + banner.band.bottom
                )
                # Visibility only: the same painters, over the same model, on a
                # canvas that has been told what to drop.
                canvas.suppressed = layers_for(view)
            try:
                _floor_plan(
                    canvas,
                    model,
                    building,
                    config=config,
                    style=style,
                    metrics=metrics,
                    card=card,
                    legend=legend,
                    shift=top + shift,
                )
            finally:
                canvas.suppressed = frozenset()
        top = top + depth + _PAGE_GAP

    path = out_dir / artifact_name(config, "file2", ".svg")
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        written = canvas.write(handle, background=style.paper)

    ledger = canvas.ledger
    bounds = [*marks, len(ledger)]
    for index, (plan, depth) in enumerate(zip(plans, depths, strict=True)):
        rendered.append(
            RenderedSheet(
                sheet_id=plan.sheet_id,
                index=plan.index,
                width=width,
                height=depth,
                path=str(path),
                byte_count=written if index == 0 else 0,
                ledger=ledger[bounds[index] : bounds[index + 1]],
            )
        )
    return tuple(rendered)


def _page_depth(
    plan: SheetPlan, model: FacilityDataModel, floor_plan: Units, banner: Units
) -> Units:
    """How deep one page of the set is, title block and scale-bar strip included.

    The body depths the page modules report start below the banner and end
    above the footer, because that is the space they are handed to paint in.
    The *page* is that plus both, and forgetting either is not subtle: the
    banner on a fifty-product run is 248 units of wrapped product names, and
    leaving it out of the sum put the scale bar through the last zone band.
    """
    if plan.kind == KIND_CAMPUS:
        return banner + campus_depth(model) + _FOOTER_H
    if plan.kind == KIND_LEGEND_INDEX:
        return banner + index_depth(model) + _FOOTER_H
    return floor_plan


def _page_mark(
    canvas: Canvas,
    plan: SheetPlan,
    total: int,
    *,
    style: SheetStyle,
    metrics: FontMetrics,
    width: Units,
    top: Units,
) -> None:
    """Which page of the set this is, and a rule where the previous one ended.

    One file carrying three pages needs to say where each begins, or a reader
    scrolling through a drawing nine metres long cannot tell a new sheet from
    more of the last one.
    """
    if total < _A_SET:
        return
    text = f"Sheet {plan.index} of {total}"
    canvas.text(
        "PAGE_NUMBER",
        Point(width - _PAD, top + _BANNER_INSET - Units(Decimal(6))),
        text,
        layer="TITLE",
        size=Decimal(9),
        fill=style.ink_muted,
        family=style.sans,
        anchor="end",
        advance=metrics.advance(text, Decimal(9)),
    )
    if plan.index > 1:
        canvas.rect(
            "PAGE_BREAK",
            Rect(_PAD, top - _PAGE_GAP / Decimal(2), width - _PAD * Decimal(2), Units(Decimal(1))),
            layer="SHEET",
            fill=style.ink_soft,
            stroke="none",
        )


def _floor_plan(
    canvas: Canvas,
    model: FacilityDataModel,
    building: Building,
    *,
    config: ResolvedConfig,
    style: SheetStyle,
    metrics: FontMetrics,
    card: CardPainter,
    legend: LegendPainter | None,
    shift: Units,
) -> None:
    """The floor plan itself: site, corridors, cards, schedule and legend."""
    if model.site_boundary is not None:
        _boundary(canvas, model.site_boundary, shift, style=style, metrics=metrics)

    _site(canvas, model, building, shift, style=style, metrics=metrics, config=config)

    for corridor in building.corridors:
        _corridor(canvas, corridor, shift, style=style, metrics=metrics, config=config)

    # Above the cards in reading order and beneath them in the stack: the tint
    # groups the run, the cards sit on top of it, and the spine and the label
    # come back over on the label layer.
    runs = ZoneRunPainter.from_config(config, metrics)
    run_style = ZoneRunStyle(
        ink=style.ink, ink_muted=style.ink_muted, paper=style.paper, sans=style.sans
    )
    for run in building.zone_runs:
        runs.paint(canvas, run, _shifted(run.band, shift), style=run_style)

    # The same map layout measured the equipment block against, from the same
    # function, so the space reserved and the lines drawn cannot disagree.
    item_dims = item_dimensions(model, config)
    bodies = EquipmentPainter.from_config(config, card.sizer.scale, metrics)
    body_style = EquipmentStyle(
        fill=style.equipment_fill,
        stroke=style.equipment_stroke,
        ink=style.ink,
        ink_soft=style.ink_soft,
        sans=style.sans,
    )
    units = EquipmentPainter.by_room(model.units)
    tall = _exceptional_heights(model, building)
    lane = AnnotationLane(metrics, _CALLOUT_SIZE)
    callouts = _callouts(model, building, card=card, bodies=bodies, units=units, tall=tall)
    relocated = frozenset(c.room_id for c in callouts)
    catalogue = {item.sid: item for item in model.equipment}
    for placement in building.placements:
        card.paint(
            canvas,
            model.room(placement.room_id),
            _shifted(placement.rect, shift),
            item_dims,
            _shifted(placement.card, shift),
            exceptional_height=placement.room_id in tall,
            relocated=placement.room_id in relocated,
        )
        bodies.paint(
            canvas,
            _shifted(placement.rect, shift),
            units.get(placement.room_id, ()),
            catalogue,
            style=body_style,
        )
        if placement.door is not None:
            _door(
                canvas,
                placement.door,
                shift,
                style=style,
                metrics=metrics,
                formatter=card.formatter,
                clear=model.room(placement.room_id).door,
                single_leaf_max=config.decimal("doors.single_leaf_max_m"),
                blocked=model.room(placement.room_id).delivery_blocked,
            )
        if placement.shutter is not None:
            _shutter(canvas, placement.shutter, shift, style=style)

    # Painted after the bodies rather than before them, though they are stacked
    # above by `LAYER` either way -- the canvas sorts at write time, so the file
    # is unchanged. What moving them buys is that the ledger now *holds* the
    # bodies when a route asks what it may not paint over. §16i names the set:
    # "the footprint, the mark, the identifier or the annotation".
    obstacles = _physical_obstacles(canvas)
    for route in model.routes:
        _route(canvas, route, shift, style=style, metrics=metrics, clear=obstacles)

    for leg in model.flows:
        _flow_leg(canvas, leg, shift, style=style, clear=obstacles)

    lane.paint(
        canvas,
        building.envelope,
        callouts,
        shift,
        style=LaneStyle(
            ink=style.ink,
            ink_soft=style.ink_soft,
            ink_muted=style.ink_muted,
            rule=style.corridor_stroke,
            sans=style.sans,
        ),
    )

    if _show_schedule(config):
        box = _schedule_box(model, building, config, metrics)
        SchedulePainter.from_config(config, metrics).paint(
            canvas,
            Rect(box.x, box.y + shift, box.width, box.height),
            _schedule_rows(model, config),
            style=ScheduleStyle(
                ink=style.ink,
                ink_soft=style.ink_soft,
                ink_muted=style.ink_muted,
                paper=style.paper,
                card_paper=style.card_paper,
                band=style.corridor_fill,
                sans=style.sans,
                serif=style.serif,
            ),
        )

    if legend is not None:
        box = _legend_box(model, building, config, metrics)
        legend.paint(
            canvas,
            Rect(box.x, box.y + shift, box.width, box.height),
            drawn=_conventions(model),
            style=LegendStyle(
                ink=style.ink,
                ink_soft=style.ink_soft,
                ink_muted=style.ink_muted,
                paper=style.paper,
                card_paper=style.card_paper,
                shutter_fill=style.shutter_fill,
                sans=style.sans,
                serif=style.serif,
                material_flow=style.material_flow,
                personnel_flow=style.personnel_flow,
                route=style.route,
                corridor_fill=style.corridor_fill,
                corridor_stroke=style.corridor_stroke,
            ),
        )


def _show_schedule(config: ResolvedConfig) -> bool:
    """Whether the equipment schedule is drawn on the sheet.

    The four-field spec card withholds equipment to the Equipment Register (File
    2), so a schedule repeating it on the drawing is the clutter the spec card
    exists to remove -- and it is what buries the flow overlay on a schematic. It
    is still gated by ``schedule.enabled`` for the rich card, which does carry its
    equipment on the sheet.
    """
    return config.flag("schedule.enabled") and config.text("card.detail_level") != _SPEC_CARD


def _upper(config: ResolvedConfig, metrics: FontMetrics) -> bool:
    """Whether to set the sheet in capitals, refusing the pairing that lies.

    Case changes a string's width in a proportional face by about a third, and
    the sheet is laid out against measurements taken before the case is
    applied. Against a monospaced face the two are identical and the treatment
    is free; against Helvetica every wrap, card and column would be out by that
    third, and the containment gates would report it as a sheet-wide failure
    rather than as the one wrong setting it is. So the combination is refused
    at the point it would take effect, with the reason.
    """
    if config.text("format.text_case") != _UPPER:
        return False
    if not metrics.is_monospace:
        raise RenderError(
            "E-RND-011",
            f"`format.text_case` is {_UPPER!r} against the proportional {metrics.name!r} metrics.",
            remediation="Capitals are measured as the lower-case string they were laid out "
            "from, which only holds for a monospaced face. Set `palette.metrics` to a "
            "monospaced table, or `format.text_case` to `as_written`.",
            context={"metrics": metrics.name},
        )
    return True


#: The weights the sheet is set in, and the CSS weight each answers to.
_FACES: Final = (("JetBrainsMono-Regular.woff2", 400), ("JetBrainsMono-Bold.woff2", 700))


def _embed_font(canvas: Canvas, config: ResolvedConfig) -> None:
    """Carry the typeface inside the drawing, so it travels with it.

    Not decoration. Every wrap, card width and column boundary on this sheet
    was computed against JetBrains Mono's exact advance -- 600 units of a
    1000-unit em for every glyph -- so a viewer that substitutes a different
    monospace does not merely change how the sheet looks, it changes how wide
    every string is and walks the text out of the boxes measured for it. The
    file is a deliverable: it gets emailed, embedded in File 1 and opened on
    machines nobody here controls.

    Base64 inside `<defs>` rather than a linked file, because a linked file is
    a second thing to send and a relative path that breaks the moment the SVG
    is moved. It costs about a quarter of a megabyte, against a size ceiling
    three orders of magnitude above that.
    """
    if not config.flag("output.embed_font"):
        return
    faces = "".join(_face(name, weight) for name, weight in _FACES)
    canvas.define(f'<style type="text/css">{faces}</style>')


def _face(name: str, weight: int) -> str:
    """One `@font-face` rule with the file itself as its source."""
    data = (resources.files("pharma_layout.web") / name).read_bytes()
    encoded = base64.b64encode(data).decode("ascii")
    return (
        "@font-face{font-family:'JetBrains Mono';font-style:normal;"
        f"font-weight:{weight};"
        f"src:url(data:font/woff2;base64,{encoded}) format('woff2');}}"
    )


def _conventions(model: FacilityDataModel) -> Drawn:
    """Which keyed conventions this sheet actually draws.

    One function, read by the legend when it decides what to key and by the
    correspondence gate when it checks the two agree.
    """
    return Drawn.everything(
        site=(element.pictogram_id for element in model.site),
        landscaping=bool(model.landscaping),
        watermark=(icon.recipe_id for room in model.rooms for icon in room.icons),
        zones=(run.zone for b in model.buildings for run in b.zone_runs),
    )


def _drawn_extent(
    model: FacilityDataModel, building: Building, config: ResolvedConfig, metrics: FontMetrics
) -> Rect:
    """Everything actually drawn, so nothing falls off the sheet.

    Computed rather than assumed: the boundary line runs outside the building,
    the truck routes run outside that, and the legend sits below the last site
    box. A sheet sized from the room grid alone clips all three.
    """
    extent = building.envelope
    for box in (e.rect for e in model.site):
        extent = extent.union(box)
    for line in (*(r.polyline for r in model.routes), *(f.polyline for f in model.flows)):
        extent = extent.union(line.bounds())
    if model.site_boundary is not None:
        extent = extent.union(model.site_boundary.bounds())
    if config.flag("legend.enabled"):
        extent = extent.union(_legend_box(model, building, config, metrics))
    if _show_schedule(config):
        extent = extent.union(_schedule_box(model, building, config, metrics))
    return extent


def _schedule_rows(model: FacilityDataModel, config: ResolvedConfig) -> tuple[Row, ...]:
    return SchedulePainter.rows(model.rooms, model.equipment, DimFormatter.from_config(config))


def _schedule_box(
    model: FacilityDataModel, building: Building, config: ResolvedConfig, metrics: FontMetrics
) -> Rect:
    """The schedule sits under the room grid, above the legend.

    Below the legend rather than above it. The legend is what a reader needs to
    read the *drawing*; the schedule is a reference table they consult once they
    have a room in mind. Putting the table between the plan and its key pushes
    the key off the bottom of the sheet for a facility of any size.
    """
    below = max((e.rect.bottom for e in model.site), default=building.envelope.bottom)
    if config.flag("legend.enabled"):
        below = _legend_box(model, building, config, metrics).bottom
    painter = SchedulePainter.from_config(config, metrics)
    rows = _schedule_rows(model, config)
    return Rect(
        building.envelope.x,
        below + painter.gap,
        building.envelope.width,
        painter.depth(rows, building.envelope.width),
    )


def _legend_box(
    model: FacilityDataModel, building: Building, config: ResolvedConfig, metrics: FontMetrics
) -> Rect:
    """The legend spans the room-grid width, below the Bottom Utility Row.

    Its depth comes from the painter that fills it. Sizing the box from a config
    constant meant every row or note added to the legend had to be paid for by
    hand, and the failure when it was not is the box's own contents running out
    through its foot and across the scale bar.
    """
    below = max((e.rect.bottom for e in model.site), default=building.envelope.bottom)
    painter = LegendPainter.from_config(config, metrics)
    drawn = _conventions(model)
    # Width, like depth, is asked for rather than assumed. A building narrower
    # than the key itself is a legend running out through its own frame, and
    # §16c's answer to that is a wider canvas, not clipped type.
    width = max(building.envelope.width, painter.least_width(drawn))
    return Rect(building.envelope.x, below + painter.gap, width, painter.depth(width, drawn))


def _callouts(
    model: FacilityDataModel,
    building: Building,
    *,
    card: CardPainter,
    bodies: EquipmentPainter,
    units: Mapping[str, tuple[EquipmentPlacement, ...]],
    tall: frozenset[str],
) -> tuple[Callout, ...]:
    """The rooms whose annotation cannot stay on the card, and what it says.

    Decided before anything is drawn, from geometry the model already carries:
    a room's band overlaps a body or it does not, and the answer cannot depend
    on the order the two happen to be painted in.

    A relocated room keeps its identity on the card. §16e sends "the band
    content" to the callout, and a card that kept nothing would leave a reader
    tracing a leader to discover which room they were looking at -- the identity
    is what makes a leader followable, not what it carries.
    """
    catalogue = {item.sid: item for item in model.equipment}
    out: list[Callout] = []
    for placement in building.placements:
        placed = units.get(placement.room_id, ())
        if not placed:
            continue
        room = model.room(placement.room_id)
        drawn = [
            bodies.body_rect(placement.rect, unit, catalogue[unit.sid])
            for unit in placed
            if unit.sid in catalogue
        ]
        # `placement.rect`, which is what `CardPainter.paint` gives the spec
        # card, and never `placement.card`. The two are different rectangles --
        # one is the room at true scale, the other the device band reserved for
        # it in the row -- and measuring against the wrong one cleared 158 rooms
        # whose type the card then drew over a machine. That was §16i's whole
        # remaining occlusion, and it was not the estimate that caused it: the
        # estimate was replaced first, on a guess, and the number did not move.
        names = card.name_lines(room, placement.rect)
        rows = card.spec_rows(room, names, placement.room_id in tall)
        if not any(
            _overlaps(glyph, body)
            for glyph, *_ in card.spec_layout(placement.rect, rows, len(names))
            for body in drawn
        ):
            continue
        out.append(
            Callout(
                room_id=room.room_id,
                lines=(
                    ("CALLOUT_ID", room.room_id),
                    *((role, text) for text, _, role, _, _ in rows[1:] if text),
                ),
                anchor=Point(placement.rect.right, placement.rect.centre.y),
            )
        )
    return tuple(out)


def _overlaps(a: Rect, b: Rect) -> bool:
    return not (
        a.right.value <= b.x.value
        or b.right.value <= a.x.value
        or a.bottom.value <= b.y.value
        or b.bottom.value <= a.y.value
    )


def _exceptional_heights(model: FacilityDataModel, building: Building) -> frozenset[str]:
    """Rooms whose clear height is not the prevailing one in their own row.

    §16e(f) marks them, and the comparison is per row rather than per building
    on purpose: a plant room among process rooms is the exception a reader needs
    flagged, and a row of plant rooms is not a row of exceptions.
    """
    rows: dict[int, list[Room]] = {}
    for placement in building.placements:
        rows.setdefault(placement.row, []).append(model.room(placement.room_id))
    out: set[str] = set()
    for members in rows.values():
        usual = prevailing(members)
        if usual is None:
            continue
        out.update(r.room_id for r in members if r.clear_height != usual)
    return frozenset(out)


def _shifted(rect: Rect, dy: Units) -> Rect:
    return Rect(rect.x, rect.y + dy, rect.width, rect.height)


def _band(width: Units, height: Units) -> Rect:
    """The title block's own rectangle, inset from the sheet edge."""
    return Rect(_BANNER_INSET, _BANNER_INSET, width - _BANNER_INSET * 2, height - _BANNER_INSET)


def _products(model: FacilityDataModel) -> str:
    return " · ".join(model.drugs) if model.drugs else "no products declared"


@dataclass(frozen=True, slots=True)
class _BannerBox:
    """Every baseline in the title block, and the depth they add up to.

    The block used to be positioned from both ends at once: the title and the
    product run measured down from the top of the band, the file note and the
    revision line up from its bottom, and the band's own depth came from a
    constant plus a line per wrap. Nothing checked that the two stacks met.
    They did not -- the products ran into the note by 1.2 units on the
    workbook this was calibrated against, with 12.5 units of empty band below
    them, and a
    facility naming enough products to wrap twice would have driven them
    further in rather than deepening the band.

    So the depth is a sum of the parts, in one direction, and every baseline
    comes from the same walk. A line cannot be added here without the band
    growing to hold it.
    """

    band: Rect
    title_baseline: Units
    sub_lines: tuple[str, ...]
    sub_baselines: tuple[Units, ...]
    note_baseline: Units
    pill: Rect

    def at(self, top: Units) -> _BannerBox:
        """The same block, measured for a page whose top edge is ``top``.

        Every page of a split File 2 carries the title block, and they are all
        in one file at different offsets. Shifting the measured box is what
        keeps one measurement behind all three rather than three walks that
        could drift.
        """
        if not top.value:
            return self
        return _BannerBox(
            band=_shifted(self.band, top),
            title_baseline=self.title_baseline + top,
            sub_lines=self.sub_lines,
            sub_baselines=tuple(at + top for at in self.sub_baselines),
            note_baseline=self.note_baseline + top,
            pill=_shifted(self.pill, top),
        )

    @property
    def stamp_baseline(self) -> Units:
        """The stamp, optically centred in its own pill rather than 19 down from its top."""
        return baseline(self.pill.y, _BANNER_STAMP_SIZE, self.pill.height)

    @classmethod
    def measure(cls, model: FacilityDataModel, metrics: FontMetrics, width: Units) -> _BannerBox:
        """Walk the stack once, from the top of the band down."""
        band = _band(width, cls.depth(model, metrics, width))
        cursor = band.y + Units(_BANNER_PAD)

        title_box = line_box(_BANNER_TITLE_SIZE)
        title_baseline = baseline(cursor, _BANNER_TITLE_SIZE, title_box)
        pill_h = Units(_BANNER_STAMP_SIZE + _BANNER_STAMP_PAD_Y)
        pill_w = cls._stamp_width(metrics)
        pill = Rect(
            band.right - _BANNER_LEFT - pill_w,
            cursor + (title_box - pill_h) / Decimal(2),
            pill_w,
            pill_h,
        )
        cursor = cursor + title_box + Units(_BANNER_GAP)

        sub_box = line_box(_BANNER_SUB_SIZE)
        sub_lines = cls._sub_lines(model, metrics, width)
        sub_baselines = tuple(
            baseline(cursor + sub_box * index, _BANNER_SUB_SIZE, sub_box)
            for index in range(len(sub_lines))
        )
        cursor = cursor + sub_box * len(sub_lines) + Units(_BANNER_GAP)

        note_box = line_box(_BANNER_NOTE_SIZE)
        return cls(
            band=band,
            title_baseline=title_baseline,
            sub_lines=sub_lines,
            sub_baselines=sub_baselines,
            note_baseline=baseline(cursor, _BANNER_NOTE_SIZE, note_box),
            pill=pill,
        )

    @classmethod
    def depth(cls, model: FacilityDataModel, metrics: FontMetrics, width: Units) -> Units:
        """How deep the band has to be, measured before it exists.

        Only the product run wraps, and the width it wraps against comes from
        the sheet rather than from the band, so this does not need the band it
        is about to size.
        """
        lines = cls._sub_lines(model, metrics, width)
        content = (
            line_box(_BANNER_TITLE_SIZE)
            + line_box(_BANNER_SUB_SIZE) * len(lines)
            + line_box(_BANNER_NOTE_SIZE)
            + Units(_BANNER_GAP) * Decimal(2)
        )
        return content + Units(_BANNER_PAD) * Decimal(2) + _BANNER_INSET

    @staticmethod
    def _sub_lines(model: FacilityDataModel, metrics: FontMetrics, width: Units) -> tuple[str, ...]:
        return metrics.wrap(
            _products(model),
            _BANNER_SUB_SIZE,
            _banner_text_width(width).value,
            letter_spacing=_BANNER_SUB_TRACKING,
        )

    @staticmethod
    def _stamp_width(metrics: FontMetrics) -> Units:
        text = metrics.advance(
            _BANNER_STAMP, _BANNER_STAMP_SIZE, bold=True, letter_spacing=_BANNER_STAMP_TRACKING
        )
        return Units(text + _BANNER_STAMP_PAD_X * Decimal(2))


def _banner_text_width(width: Units) -> Units:
    """Width the product run has, with the stamp and revision block kept clear.

    Taken from the sheet width rather than from the band, because the depth
    the band needs depends on this wrap: asking the band would mean building
    one before its height is known.
    """
    return width - _BANNER_INSET * 2 - _BANNER_LEFT * 2 - _BANNER_STAMP_RESERVE


def _banner(
    canvas: Canvas,
    *,
    config: ResolvedConfig,
    style: SheetStyle,
    metrics: FontMetrics,
    box: _BannerBox,
    note: str | None = None,
) -> None:
    """Title block: what this is, what it is for, and what it is not.

    Three lines, not two. The third says the drawing is one of the package's
    files and that File 1's registers are authoritative -- §13a requires the
    drawing make that statement, and the Legend making it at the foot of a sheet
    two thousand units tall is not the same as the title block making it at the
    head. A caller drawing a sheet that is not File 2 -- a File 3 schematic --
    passes its own ``note`` so the caption names what the sheet actually is.
    """
    band = box.band
    canvas.rect("BANNER", band, layer="SHEET", fill=style.banner, radius=Decimal(4))

    left = band.x + _BANNER_LEFT
    title = config.text("project.name")
    canvas.text(
        "BANNER_TITLE",
        Point(left, box.title_baseline),
        title,
        layer="TITLE",
        size=_BANNER_TITLE_SIZE,
        fill=style.banner_text,
        family=style.serif,
        weight="bold",
        advance=metrics.advance(title, _BANNER_TITLE_SIZE, bold=True),
    )
    # Wrapped, and against the width the products actually have -- the stamp
    # pill occupies the right of the band. Every product named on the run is on
    # the sheet, so a two-product facility and a two-hundred-product one both
    # state what they cover instead of the second trailing off the edge.
    for line, at in zip(box.sub_lines, box.sub_baselines, strict=True):
        canvas.text(
            "BANNER_SUB",
            Point(left, at),
            line,
            layer="TITLE",
            size=_BANNER_SUB_SIZE,
            fill=style.banner_sub,
            family=style.sans,
            letter_spacing=_BANNER_SUB_TRACKING,
            advance=metrics.advance(line, _BANNER_SUB_SIZE, letter_spacing=_BANNER_SUB_TRACKING),
        )

    caption = note or (
        f"File 2 of 2  ·  Floor-Plan Adjacency Presentation (§7c)  ·  "
        f"Drawing {config.text('project.drawing_number_file2')}  ·  "
        "Registers in File 1 are the authoritative source for every value shown here"
    )
    canvas.text(
        "BANNER_NOTE",
        Point(left, box.note_baseline),
        caption,
        layer="TITLE",
        size=_BANNER_NOTE_SIZE,
        fill=style.banner_meta,
        family=style.sans,
        advance=metrics.advance(caption, _BANNER_NOTE_SIZE),
    )

    canvas.rect(
        "BANNER_STAMP_PILL",
        box.pill,
        layer="TITLE",
        fill="none",
        stroke=style.accent,
        stroke_width=Decimal("1.6"),
        radius=box.pill.height.value / Decimal(2),
    )
    canvas.text(
        "BANNER_STAMP",
        # Half the tracking to the right of centre: a browser lays a tracked
        # run out with a trailing gap after its last glyph and centres that,
        # which leaves the ink itself sitting half a gap left of the anchor.
        # The corridor label already corrects for this; the stamp did not.
        Point(box.pill.centre.x + Units(_BANNER_STAMP_TRACKING) / Decimal(2), box.stamp_baseline),
        _BANNER_STAMP,
        layer="TITLE",
        size=_BANNER_STAMP_SIZE,
        fill=style.accent,
        family=style.sans,
        weight="bold",
        anchor="middle",
        letter_spacing=_BANNER_STAMP_TRACKING,
        advance=metrics.advance(
            _BANNER_STAMP, _BANNER_STAMP_SIZE, bold=True, letter_spacing=_BANNER_STAMP_TRACKING
        ),
    )
    revision = (
        f"{config.text('project.status')}  ·  Rev {config.text('project.revision')}  ·  "
        f"Drawn by {config.text('project.drawn_by')}"
    )
    canvas.text(
        "BANNER_REVISION",
        Point(band.right - _BANNER_LEFT, box.note_baseline),
        revision,
        layer="TITLE",
        size=Decimal("9.5"),
        fill=style.banner_meta,
        family=style.sans,
        anchor="end",
        advance=metrics.advance(revision, Decimal("9.5")),
    )


def _north_arrow(canvas: Canvas, *, style: SheetStyle, width: Units, banner: Units) -> None:
    """Mandatory on every sheet, including every split sheet."""
    cx, cy = width - _PAD - Units(Decimal(18)), banner + Units(Decimal(34))
    x, y = cx.value, cy.value
    canvas.path(
        "NORTH",
        f"M{x},{y - 18} L{x + 8},{y + 10} L{x},{y + 3} L{x - 8},{y + 10} Z",
        Rect(
            cx - Units(Decimal(8)), cy - Units(Decimal(18)), Units(Decimal(16)), Units(Decimal(28))
        ),
        layer="LABEL",
        stroke=style.ink,
        stroke_width=Decimal(1),
        fill=style.ink,
    )


def _scale_bar(
    canvas: Canvas, *, style: SheetStyle, metrics: FontMetrics, height: Units, scale: Scale
) -> None:
    """Graphic scale bar, calibrated in metres, at the foot of the drawing area.

    Alternating filled and open divisions rather than a plain outline, because a
    chequered bar is unmistakably a graphic scale where an empty rectangle is
    ambiguous about what it is.

    The divisions are one metre each now. They were thirty units -- 0.68 m at
    this scale, and a round number of nothing -- which was defensible only while
    the caption beside them read "NOT TO SCALE": an uncalibrated bar on a
    schematic measures nothing and says so. It is not defensible now. Rooms,
    corridors and door openings all take §16a's one transform, so a reader can
    hold this bar against any of them and get a true answer, and a bar that
    cannot be held against anything would be the one false statement left at the
    foot of a true drawing.

    The caption names what is still assumed rather than dismissing the whole
    sheet. It has been rewritten twice as the sheet became true, which is the
    point of having it: it read "NOT TO SCALE / SCHEMATIC" while nothing was,
    then "EQUIPMENT SHOWN SCHEMATICALLY, NOT TO SCALE" while the rooms were and
    the machines were watermarks. Both are false now. Every body is its approved
    footprint through the same transform as its room.

    What is still assumed is the *arrangement*. §16a asks for "approved plan
    coordinates" and no input to this pipeline states one, so the positions come
    from a deterministic packing rule and are tagged ASSUMED on every unit. A
    reader may measure any body on this sheet and trust the answer; they may not
    read where it stands as a decision anybody made. §22g's rule applies to a
    drawing exactly as to a status line -- an unqualified claim covering both
    what holds and what does not is itself the defect, and so is a disclaimer
    that goes on disclaiming something that has since become true.
    """
    y = height - Units(Decimal(24))
    divisions = 4
    step = Units(scale.units_per_metre)
    bar = Rect(_PAD, y - Units(Decimal(8)), step * divisions, Units(Decimal(8)))
    for index in range(divisions):
        canvas.rect(
            "SCALE_DIVISION",
            Rect(bar.x + step * index, bar.y, step, bar.height),
            layer="LABEL",
            fill=style.ink if index % 2 == 0 else style.paper,
            stroke="none",
        )
    canvas.rect(
        "SCALE_BAR", bar, layer="LABEL", fill="none", stroke=style.ink, stroke_width=Decimal("0.9")
    )
    # Verbatim, and already in the sheet's case. The bar now states a length, and
    # the house uppercase turned "4 m" into "4 M" -- mega, not metres -- which is
    # the same trap `layout/cells.py` exempts its dimension line from. A scale
    # bar reading four megametres is worse than the uncalibrated one it replaced.
    # The rate keeps its lowercase `m` for the same reason, which is also the
    # correct SI symbol; it read "UNITS/M" before, and that was wrong the whole
    # time without mattering, because the bar it qualified measured nothing.
    label = f"{divisions} m  ·  EQUIPMENT ARRANGEMENT ASSUMED, NOT AN APPROVED LAYOUT  ·  {scale}"
    canvas.text(
        "SCALE_LABEL",
        Point(bar.right + Units(Decimal(14)), y),
        label,
        layer="LABEL",
        size=Decimal(10),
        fill=style.ink_soft,
        family=style.sans,
        weight="bold",
        letter_spacing=Decimal(1),
        advance=metrics.advance(label, Decimal(10), bold=True, letter_spacing=Decimal(1)),
        verbatim=True,
    )


def _panel_heading(
    canvas: Canvas,
    view: PanelView,
    *,
    style: SheetStyle,
    metrics: FontMetrics,
    top: Units,
) -> None:
    """What this panel filters, and what a reader can therefore check on it.

    Drawn before the canvas starts dropping layers, so the heading survives
    whatever the panel hides -- and stated as a question rather than a title,
    because a panel exists to let somebody answer one.
    """
    for index, (text, size, weight) in enumerate(
        (
            (view.heading, _PANEL_HEADING_SIZE, "bold"),
            (view.question, _PANEL_QUESTION_SIZE, "normal"),
        )
    ):
        canvas.text(
            "PANEL_HEADING" if index == 0 else "PANEL_QUESTION",
            Point(_PAD, top + Units(_PANEL_HEADING_LEADING * index) + Units(size)),
            text,
            layer="TITLE",
            size=size,
            fill=style.ink if index == 0 else style.banner_meta,
            family=style.sans,
            weight=weight,
            advance=metrics.advance(text, size, bold=weight == "bold"),
            verbatim=index == 1,
        )


def _provenance(
    canvas: Canvas,
    *,
    model: FacilityDataModel,
    config: ResolvedConfig,
    style: SheetStyle,
    metrics: FontMetrics,
    scale: Scale,
    width: Units,
    height: Units,
) -> None:
    """What produced this sheet, printed on the sheet.

    §1f of the Step 5 script makes this a release condition rather than a
    courtesy: a controlled engineering record has to be attributable "on its
    face, without reference to the session that produced it". A drawing that
    cannot say which specification it followed cannot be checked against that
    specification afterwards, and the check is the only reason to keep the
    specification.

    Two lines, and only what this build can honestly derive.

    The dimension basis is the first, because it is the one a reader acts on:
    it says how much of the geometry rests on an assumption rather than on the
    input. The second is identity -- option, scale, the specification, and the
    instruction revision if one was bound on this machine.

    **The engineering-integrity and design-maturity statuses of §22f are not
    here.** Two reasons, both real. Gates run *after* rendering in this
    pipeline, so a sheet cannot know its own result without a second pass; and
    §22f requires two non-interchangeable status channels that this build models
    as one. §22g makes an unqualified "all gates passed" a publication defect,
    so printing a single conflated figure would be worse than printing none.
    """
    assumed = sum(1 for room in model.rooms if room.dims_confidence is Confidence.ASSUMED)
    basis = (
        f"DIMENSION BASIS: {assumed} of {len(model.rooms)} rooms carry assumed geometry"
        if assumed
        else "DIMENSION BASIS: every room dimension derives from the input"
    )
    revision = config.text("meta.instruction_revision")
    identity = "  ·  ".join(
        part
        for part in (
            f"Option {model.option_selected}" if model.option_selected else "",
            str(scale),
            config.text("meta.spec_version"),
            f"instruction {revision}" if revision else "instruction as committed with this build",
        )
        if part
    )

    baseline = height - Units(_PROVENANCE_FOOT)
    for index, line in enumerate((basis, identity)):
        canvas.text(
            "PROVENANCE",
            Point(width - _PAD, baseline + Units(_PROVENANCE_LEADING * index)),
            line,
            layer="TITLE",
            size=_PROVENANCE_SIZE,
            fill=style.banner_meta,
            family=style.sans,
            anchor="end",
            advance=metrics.advance(line, _PROVENANCE_SIZE),
            verbatim=True,
        )


def _corridor(
    canvas: Canvas,
    corridor: Corridor,
    shift: Units,
    *,
    style: SheetStyle,
    metrics: FontMetrics,
    config: ResolvedConfig,
) -> None:
    """A full-width dashed band, labelled so it cannot be read as a room.

    The number goes in a pill rather than straight onto the band. A tracked run
    of text over a dashed fill is the one label on the sheet with no quiet
    background of its own, and the dashes read straight through the letterforms.
    """
    band = _shifted(corridor.band, shift)
    offset, opacity = _BAND_SHADOW
    canvas.rect(
        "CORRIDOR_SHADOW",
        Rect(band.x + Units(offset), band.y + Units(offset), band.width, band.height),
        layer="CARD_SHADOW",
        fill=style.shadow,
        radius=Decimal(6),
        opacity=opacity,
        owner_id=f"C{corridor.number}",
    )
    canvas.rect(
        "CORRIDOR_BAND",
        band,
        layer="CORRIDOR",
        fill=style.corridor_fill,
        stroke=style.corridor_stroke,
        stroke_width=Decimal("1.4"),
        dash="12 7",
        radius=Decimal(6),
        owner_id=f"C{corridor.number}",
    )
    label = config.text("corridors.label_template").format(n=corridor.number)
    spacing = config.decimal("corridors.label_letter_spacing")
    size = Decimal(13)
    advance = metrics.advance(label, size, bold=True, letter_spacing=spacing)
    pill = Rect(
        band.centre.x - Units(advance) / Decimal(2) - Units(Decimal(20)),
        band.centre.y - Units(Decimal(13)),
        Units(advance) + Units(Decimal(40)),
        Units(Decimal(26)),
    )
    canvas.rect(
        "CORRIDOR_LABEL_PILL",
        pill,
        layer="LABEL",
        fill=style.corridor_label_fill,
        stroke=style.corridor_stroke,
        stroke_width=Decimal("1.1"),
        radius=pill.height.value / Decimal(2),
        owner_id=f"C{corridor.number}",
    )
    canvas.text(
        "CORRIDOR_LABEL",
        Point(pill.centre.x + Units(spacing) / Decimal(2), pill.y + Units(Decimal(18))),
        label,
        layer="LABEL",
        size=size,
        fill=style.corridor_label_text,
        family=style.sans,
        weight="bold",
        anchor="middle",
        letter_spacing=spacing,
        advance=advance,
        owner_id=f"C{corridor.number}",
    )
    free = _corridor_service(canvas, corridor, band, style=style, metrics=metrics, config=config)
    _corridor_width(canvas, corridor, band, free, style=style, metrics=metrics, config=config)


def _corridor_width(
    canvas: Canvas,
    corridor: Corridor,
    band: Rect,
    free: Units,
    *,
    style: SheetStyle,
    metrics: FontMetrics,
    config: ResolvedConfig,
) -> None:
    """The corridor's clear width, printed on the band.

    §16e annotates every corridor band with its approved clear width, and for
    the same reason a door carries one: a reader working out whether a machine
    can be brought in is asking about the whole route, and the corridor is the
    half of it the door width does not answer.

    Printed from the configured clear width rather than from a per-corridor
    value, because that is what this build resolves -- one width for every
    corridor. §9d makes it a minimum widened segment by segment against the
    governing transport envelope, which needs a per-segment field the model does
    not carry. Stating the one figure that is true is better than implying a
    per-corridor result that is not, and the day the field arrives this reads it.

    ``free`` is the left edge of whatever the service annotation already took
    from the right of the band. This was written as "the band's right end, where
    the service annotation is not", which was simply untrue: the process-sequence
    caption is anchored there too, and the two ran through each other by
    thirty-seven units on every corridor that resolved a direction.
    """
    width = config.decimal("layout.corridor_width_m")
    text = f"{width} m clear"
    size = _CORRIDOR_WIDTH_SIZE
    right = min(band.right, free) - Units(_CORRIDOR_WIDTH_PAD)
    canvas.text(
        "CORRIDOR_WIDTH",
        Point(right, band.centre.y + Units(size / Decimal(3))),
        text,
        layer="LABEL",
        size=size,
        fill=style.ink_soft,
        family=style.sans,
        anchor="end",
        advance=metrics.advance(text, size),
        owner_id=f"C{corridor.number}",
        verbatim=True,
    )


def _corridor_service(
    canvas: Canvas,
    corridor: Corridor,
    band: Rect,
    *,
    style: SheetStyle,
    metrics: FontMetrics,
    config: ResolvedConfig,
) -> Units:
    """Which zones use this band, and which way the process runs along it.

    A corridor was a numbered strip and nothing else -- the reader could see
    that rooms doored onto it but not what it connected, and the process
    sequence, which is the reason the band is where it is, was invisible.

    The zones are keyed by their spine ordinal rather than named. A band serves
    up to four of them, the names run to twenty-five characters, and the Legend
    already maps ordinal to name to colour; chips in the ramp's own colours make
    the corridor and the run headers above it read as the same system. They are
    in the order a reader walking the band meets them, not in process order, so
    an airlock sitting between two stages shows up where it actually is.

    The arrow is drawn only where the served rooms establish a direction. A
    corridor whose rooms carry no sourced process sequence gets no arrow, which
    is the honest rendering of not knowing.

    Returns the left edge of what it took from the right of the band, so the
    clear width can be placed clear of it rather than on top of it.
    """
    if not corridor.serves:
        return band.right
    spine = ZoneSpine.from_config(config)
    size = Decimal("8.4")
    y = band.centre.y
    x = band.x + _CORRIDOR_INSET

    caption = config.text("corridors.serves_label")
    canvas.text(
        "CORRIDOR_SERVES",
        Point(x, y + Units(size * Decimal("0.36"))),
        caption,
        layer="LABEL",
        size=size,
        fill=style.ink_muted,
        family=style.sans,
        weight="bold",
        letter_spacing=Decimal("1.2"),
        advance=metrics.advance(caption, size, bold=True, letter_spacing=Decimal("1.2")),
        owner_id=f"C{corridor.number}",
    )
    x = x + Units(
        metrics.advance(caption, size, bold=True, letter_spacing=Decimal("1.2")) + Decimal(10)
    )
    for ordinal in corridor.serves:
        chip = Rect(x, y - _CORRIDOR_CHIP / Decimal(2), _CORRIDOR_CHIP, _CORRIDOR_CHIP)
        canvas.rect(
            "CORRIDOR_ZONE_CHIP",
            chip,
            layer="LABEL",
            fill=spine.colour(ordinal),
            stroke="none",
            radius=Decimal(3),
            owner_id=f"C{corridor.number}",
        )
        text = str(ordinal)
        canvas.text(
            "CORRIDOR_ZONE_CHIP_TEXT",
            Point(chip.centre.x, chip.y + _CORRIDOR_CHIP - Units(Decimal(5))),
            text,
            layer="LABEL",
            size=size,
            fill=style.paper,
            family=style.sans,
            weight="bold",
            anchor="middle",
            advance=metrics.advance(text, size, bold=True),
            owner_id=f"C{corridor.number}",
        )
        x = x + _CORRIDOR_CHIP + Units(Decimal(4))

    if corridor.flows_right is None:
        return band.right
    flow = config.text("corridors.flow_label")
    width = Units(metrics.advance(flow, size, bold=True, letter_spacing=Decimal("1.2")))
    right = band.right - _CORRIDOR_INSET
    canvas.text(
        "CORRIDOR_FLOW",
        Point(right, y + Units(size * Decimal("0.36"))),
        flow,
        layer="LABEL",
        size=size,
        fill=style.ink_muted,
        family=style.sans,
        weight="bold",
        anchor="end",
        letter_spacing=Decimal("1.2"),
        advance=width.value,
        owner_id=f"C{corridor.number}",
    )
    tail = right - width - Units(Decimal(8)) - _CORRIDOR_ARROW
    tip = tail + _CORRIDOR_ARROW
    start, end = (tail, tip) if corridor.flows_right else (tip, tail)
    head = _CORRIDOR_ARROW / Decimal(5)
    back = end - head if corridor.flows_right else end + head
    canvas.path(
        "CORRIDOR_FLOW_ARROW",
        f"M{start.value},{y.value} L{end.value},{y.value} "
        f"M{back.value},{(y - head / Decimal(2)).value} L{end.value},{y.value} "
        f"L{back.value},{(y + head / Decimal(2)).value}",
        Rect(min(start, end), y - head, _CORRIDOR_ARROW, head * Decimal(2)),
        layer="LABEL",
        stroke=style.ink_muted,
        stroke_width=Decimal("1.3"),
        fill="none",
        owner_id=f"C{corridor.number}",
    )
    return tail


def _door(
    canvas: Canvas,
    door: Door,
    shift: Units,
    *,
    style: SheetStyle,
    metrics: FontMetrics,
    formatter: DimFormatter,
    clear: Dim | None = None,
    single_leaf_max: Decimal | None = None,
    blocked: bool = False,
) -> None:
    """The standard three-part swing symbol: opening, leaf, arc.

    Two things arrive from the room rather than from the door record, because
    the door record carries geometry and the room carries the engineering
    result. ``clear`` is the approved opening from §9h, printed beside the
    symbol so a reader checking whether a machine fits does not have to leave
    the drawing for the register. ``single_leaf_max`` is §18's ceiling: above
    it the opening is drawn as two leaves, because a single leaf that wide
    would foul its own swing and a drawing of one is a drawing of something
    that could not be built.

    ``blocked`` is the third: §9h-1 sizes the opening to the governing unit,
    and a room whose governing unit is wider than the corridor gets an opening
    it can never be reached through. The width alone reads as an answer, so the
    mark is drawn beside it -- as a qualifier of the width, not of the card.

    All three default to absent, and absent means "draw it the way it was drawn
    before". A model built before the door engine existed still renders.

    A generic adjacency convention rather than a validated door schedule, which
    the Legend and Appendix A both state -- but a convention still has to be
    drawn the way the convention is drawn.

    The leaf goes *perpendicular* to the wall, at the open position, and the arc
    sweeps from its tip back to the closed position on the wall. Drawing the leaf
    along the wall instead puts it exactly under the card's own border, where it
    is invisible: what reached the sheet was a bare arc springing out of a solid
    wall with nothing to say which door it belonged to or which way it swung.

    The opening is punched first -- a short run of paper over the border -- for
    the same reason: an arc against an unbroken wall reads as decoration, and
    the break is what makes it read as a door.
    """
    hinge = Point(door.hinge.x, door.hinge.y + shift)
    leaf = Point(door.leaf_end.x, door.leaf_end.y + shift)
    radius = door.arc_radius
    into = Decimal(-1) if door.edge is Edge.TOP else Decimal(1)
    tip = Point(hinge.x, Units(hinge.y.value + into * radius))
    # The sweep runs from the open leaf tip round to the wall. Which way that
    # turns depends on both the wall the door is in and which side the leaf
    # opens towards, so it is derived rather than assumed.
    forward = leaf.x.value > hinge.x.value
    sweep = 1 if (door.edge is Edge.TOP) == forward else 0

    opening = Rect(
        Units(min(hinge.x.value, leaf.x.value)),
        hinge.y - Units(_WALL_BREAK) / Decimal(2),
        Units(abs(leaf.x.value - hinge.x.value)),
        Units(_WALL_BREAK),
    )
    canvas.rect("DOOR_OPENING", opening, layer="DOOR", fill=style.paper, owner_id=door.room_id)
    canvas.path(
        "DOOR",
        f"M{hinge.x.value},{hinge.y.value} L{tip.x.value},{tip.y.value} "
        f"M{tip.x.value},{tip.y.value} "
        f"A{radius},{radius} 0 0 {sweep} {leaf.x.value},{leaf.y.value}",
        Rect(
            Units(min(hinge.x.value, leaf.x.value)),
            Units(min(hinge.y.value, tip.y.value)),
            Units(abs(leaf.x.value - hinge.x.value)),
            Units(abs(tip.y.value - hinge.y.value)),
        ),
        layer="DOOR",
        stroke=style.ink_soft,
        stroke_width=Decimal("1.2"),
        fill="none",
        owner_id=door.room_id,
    )
    # The leaf itself is the heaviest line of the three, which is what tells a
    # reader at a glance which way the door opens.
    double = (
        clear is not None
        and single_leaf_max is not None
        and clear.length.value > single_leaf_max
    )
    if double:
        # Two leaves, hinged at the two jambs and meeting at the centre. Each
        # swings half the span, which is what makes the pair readable as one
        # opening rather than as two doors side by side.
        centre = Decimal(hinge.x.value + leaf.x.value) / Decimal(2)
        half = abs(leaf.x.value - hinge.x.value) / Decimal(2)
        for jamb in (hinge.x.value, leaf.x.value):
            end = Units(hinge.y.value + into * half)
            canvas.path(
                "DOOR_LEAF",
                f"M{jamb},{hinge.y.value} L{jamb},{end.value}",
                Rect(Units(jamb), Units(min(hinge.y.value, end.value)),
                     Units(Decimal(0)), Units(half)),
                layer="DOOR",
                stroke=style.ink,
                stroke_width=Decimal("2.2"),
                fill="none",
                owner_id=door.room_id,
            )
        canvas.path(
            "DOOR_MEET",
            f"M{centre},{hinge.y.value} L{centre},{hinge.y.value + into * half / 2}",
            Rect(Units(centre), hinge.y, Units(Decimal(0)), Units(half / 2)),
            layer="DOOR",
            stroke=style.ink_soft,
            stroke_width=Decimal("0.8"),
            fill="none",
            owner_id=door.room_id,
        )
    else:
        canvas.path(
            "DOOR_LEAF",
            f"M{hinge.x.value},{hinge.y.value} L{tip.x.value},{tip.y.value}",
            Rect(hinge.x, Units(min(hinge.y.value, tip.y.value)),
                 Units(Decimal(0)), Units(radius)),
            layer="DOOR",
            stroke=style.ink,
            stroke_width=Decimal("2.2"),
            fill="none",
            owner_id=door.room_id,
        )

    if clear is not None:
        _door_width_label(
            canvas,
            door,
            hinge=hinge,
            leaf=leaf,
            into=into,
            clear=clear,
            style=style,
            metrics=metrics,
            formatter=formatter,
        )
    if blocked:
        _delivery_mark(canvas, door, hinge=hinge, leaf=leaf, into=into,
                       style=style, metrics=metrics)


def _delivery_mark(
    canvas: Canvas,
    door: Door,
    *,
    hinge: Point,
    leaf: Point,
    into: Decimal,
    style: SheetStyle,
    metrics: FontMetrics,
) -> None:
    """The opening the corridor cannot reach.

    A door is sized to the governing unit that has to pass it. When that unit is
    wider than the corridor serving the room, the opening is correct and
    unusable at the same time, and a drawing that prints only the width says the
    machine can be brought in. The run already computes this -- ``provenance``
    reports it as an open item -- so the only thing missing was saying it where
    the question gets asked.

    It goes beside the width rather than on the card. §16 restricts the card to
    four fields, and this qualifies none of them: the room's dimensions and its
    Zone Class are right either way. What it qualifies is the clear width, so it
    is drawn on the door's own layer, against the door's own owner.
    """
    text = DELIVERY_MARK
    size = _DELIVERY_MARK_SIZE
    advance = metrics.advance(text, size, bold=True)
    centre = Decimal(hinge.x.value + leaf.x.value) / Decimal(2)
    baseline = Units(hinge.y.value - into * _DELIVERY_MARK_OFFSET)
    canvas.text(
        "DELIVERY_BLOCKED",
        Point(Units(centre), baseline),
        text,
        layer="DOOR",
        size=size,
        fill=style.accent,
        family=style.sans,
        weight="bold",
        anchor="middle",
        advance=advance,
        owner_id=door.room_id,
        verbatim=True,
    )


def _door_width_label(
    canvas: Canvas,
    door: Door,
    *,
    hinge: Point,
    leaf: Point,
    into: Decimal,
    clear: Dim,
    style: SheetStyle,
    metrics: FontMetrics,
    formatter: DimFormatter,
) -> None:
    """The approved clear width, printed on the corridor side of the opening.

    On the corridor side deliberately: inside the room it would sit over the
    card's own text, and the width is a fact about getting *into* the room, so
    it belongs where somebody tracing a route is already looking.

    Rounded by the same formatter the register uses, so the two never disagree
    about a number a reader might check one against the other.
    """
    text = f"{formatter.number(clear.length)} m"
    size = _DOOR_LABEL_SIZE
    advance = metrics.advance(text, size)
    centre = Decimal(hinge.x.value + leaf.x.value) / Decimal(2)
    # `into` points into the room, so negating it puts the label in the corridor.
    baseline = Units(hinge.y.value - into * _DOOR_LABEL_OFFSET)
    canvas.text(
        "DOOR_WIDTH",
        Point(Units(centre), baseline),
        text,
        layer="DOOR",
        size=size,
        fill=style.ink_soft,
        family=style.sans,
        anchor="middle",
        advance=advance,
        owner_id=door.room_id,
        verbatim=True,
    )


def _polyline_d(line: Polyline, shift: Units) -> str:
    """SVG path data for a polyline, shifted under the banner."""
    points = [f"{p.x.value},{p.y.value + shift.value}" for p in line.points]
    return "M" + " L".join(points)


def _boundary(
    canvas: Canvas, line: Polyline, shift: Units, *, style: SheetStyle, metrics: FontMetrics
) -> None:
    """The property line: outer margin only, never over a room.

    Labelled, and labelled *assumed*. An unannotated dashed rectangle round a
    site plan reads as a surveyed boundary, and this one is derived from the
    building envelope plus a margin -- there is no site survey in an Equipment
    Matrix. The word is the difference between a convention and a claim.
    """
    bounds = _shifted(line.bounds(), shift)
    canvas.path(
        "SITE_BOUNDARY",
        _polyline_d(line, shift),
        bounds,
        layer="BOUNDARY",
        stroke=style.boundary,
        stroke_width=Decimal("1.6"),
        dash="14 8",
        fill="none",
        opacity=Decimal("0.55"),
    )
    label = "SITE BOUNDARY (ASSUMED)"
    canvas.text(
        "BOUNDARY_LABEL",
        Point(bounds.x + Units(Decimal(8)), bounds.y + Units(Decimal(16))),
        label,
        layer="BOUNDARY",
        size=Decimal(10),
        fill=style.boundary,
        family=style.sans,
        weight="bold",
        letter_spacing=Decimal("1.2"),
        advance=metrics.advance(label, Decimal(10), bold=True, letter_spacing=Decimal("1.2")),
    )


def _site(
    canvas: Canvas,
    model: FacilityDataModel,
    building: Building,
    shift: Units,
    *,
    style: SheetStyle,
    metrics: FontMetrics,
    config: ResolvedConfig,
) -> None:
    """Both mandatory lanes, their contents, and the planting between them.

    The lanes are drawn before their children so a backing never covers what it
    contains, which is §16d's rule read at this scale.
    """
    icons = RecipeBook.from_config(config, "icons.site_recipes", "icons.site_fallback_recipe")
    for slot in model.landscaping:
        _landscaping(canvas, slot, shift, style=style, icons=icons, config=config)
    for lane in (SiteSlot.CONTEXT_STRIP, SiteSlot.UTILITY_ROW):
        _site_lane(canvas, model, building, lane, shift, style=style)
    for element in model.site:
        _site_box(canvas, element, shift, style=style, metrics=metrics, icons=icons)


def _site_lane(
    canvas: Canvas,
    model: FacilityDataModel,
    building: Building,
    slot: SiteSlot,
    shift: Units,
    *,
    style: SheetStyle,
) -> None:
    """The backing of one mandatory lane, drawn whether or not it has content.

    §16b makes the lane a manifest record in its own right, and says why in as
    many words: "A count-based gate alone cannot protect a lane whose content
    set is empty, because a required count of zero is trivially satisfied by
    rendering nothing; the structural record makes the lane itself the object
    being counted, so a mandatory lane can never disappear by arithmetic."

    Neither lane had a drawn object before this. Both existed only as their
    children, so a facility that resolved no utility elements would have drawn
    no utility row and no gate could have noticed -- while §16 holds that
    neither row "may be reduced, clipped or dropped because of canvas pressure;
    the canvas grows instead".

    A presentation object under §16a: laid out in device space, carrying zero
    physical area, and explicitly excluded from every area and plot derivation.
    Its depth comes from its children where it has any and from the configured
    band where it has none, because an empty lane still has to be somewhere for
    a reader to see that it is empty.
    """
    members = [e for e in model.site if e.slot is slot]
    if members:
        top = min(e.rect.y.value for e in members)
        bottom = max(e.rect.bottom.value for e in members)
    elif slot is SiteSlot.CONTEXT_STRIP:
        top = building.envelope.y.value - _EMPTY_LANE_DEPTH - _EMPTY_LANE_GAP
        bottom = top + _EMPTY_LANE_DEPTH
    else:
        top = building.envelope.bottom.value + _EMPTY_LANE_GAP
        bottom = top + _EMPTY_LANE_DEPTH
    canvas.rect(
        "SITE_LANE",
        Rect(
            building.envelope.x,
            Units(top) + shift,
            building.envelope.width,
            Units(bottom - top),
        ),
        layer="SITE",
        fill="none",
        stroke=style.site_stroke,
        stroke_width=Decimal("0.7"),
        dash=_LANE_DASH,
        owner_id=str(slot),
    )


def _site_box(
    canvas: Canvas,
    element: SiteElement,
    shift: Units,
    *,
    style: SheetStyle,
    metrics: FontMetrics,
    icons: RecipeBook,
) -> None:
    """A rounded, dashed site parcel carrying its pictogram and its name.

    §7f asks for a pictogram on each site element, and the recipes and the
    element-to-recipe table were both already in the configuration -- nothing
    read them, so every parcel on the sheet was a dashed rectangle with a
    caption. The glyph is what lets a reader take in the Utility Yard, the ETP
    and the fire-water tank at a glance rather than reading three labels.
    """
    box = _shifted(element.rect, shift)
    landscaped = element.slot is SiteSlot.CONTEXT_STRIP
    offset, opacity = _BAND_SHADOW
    canvas.rect(
        "SITE_SHADOW",
        Rect(box.x + Units(offset), box.y + Units(offset), box.width, box.height),
        layer="CARD_SHADOW",
        fill=style.shadow,
        radius=Decimal(8),
        opacity=opacity,
        owner_id=f"{element.slot.value}-{element.index}",
    )
    canvas.rect(
        "SITE_BOX",
        box,
        layer="SITE",
        fill=style.site_fill if landscaped else style.utility_fill,
        stroke=style.site_stroke if landscaped else style.utility_stroke,
        stroke_width=Decimal("1.2"),
        dash="8 5",
        radius=Decimal(8),
        owner_id=f"{element.slot.value}-{element.index}",
    )
    owner = f"{element.slot.value}-{element.index}"
    # Wrapped, not shortened, for the same reason a room name is: "Truck Entry /
    # Inbound Loading Court" cut to "Truck Entry / Inbound Loading C…" costs the
    # reader the word that says what the court is for.
    lines = metrics.wrap(element.name, Decimal(10), (box.width - _PAD * 2).value)

    # Glyph above, caption below, the pair centred together. Centring the text
    # on the box and then putting a glyph over it is how a caption ends up
    # inside a pictogram.
    glyph = Units(_SITE_GLYPH)
    caption = Units(Decimal(11) * len(lines))
    top = box.centre.y - (glyph + Units(Decimal(6)) + caption) / Decimal(2)
    for part in icons.build(
        element.pictogram_id, Rect(box.centre.x - glyph / 2, top, glyph, glyph)
    ):
        emit(
            canvas,
            part,
            layer="SITE",
            role="SITE_ICON",
            primary=style.site_stroke if landscaped else style.utility_stroke,
            palette={
                "paper": style.paper,
                "ink": style.ink,
                "canopy": style.site_stroke,
                "trunk": style.utility_stroke,
                "accent": style.accent,
            },
            owner_id=owner,
        )

    first = top + glyph + Units(Decimal(6)) + Units(Decimal(9))
    for index, line in enumerate(lines):
        canvas.text(
            "SITE_LABEL",
            Point(box.centre.x, first + Units(Decimal(11) * index)),
            line,
            layer="LABEL",
            size=Decimal(10),
            fill=style.ink,
            family=style.sans,
            anchor="middle",
            advance=metrics.advance(line, Decimal(10)),
            owner_id=owner,
        )

    if element.caption:
        # §8m makes the Bottom Utility Row a statement about this facility's own
        # demand rather than a list of plant somebody expects to see, and the
        # caption is where it says so: how many rooms need this utility, and the
        # most stringent grade among them. A name alone would read as the same
        # fixed row it used to be.
        canvas.text(
            "SITE_CAPTION",
            Point(box.centre.x, first + Units(Decimal(11) * len(lines))),
            element.caption,
            layer="LABEL",
            size=_SITE_CAPTION_SIZE,
            fill=style.ink_soft,
            family=style.sans,
            anchor="middle",
            advance=metrics.advance(element.caption, _SITE_CAPTION_SIZE),
            owner_id=owner,
        )


def _landscaping(
    canvas: Canvas,
    slot: Rect,
    shift: Units,
    *,
    style: SheetStyle,
    icons: RecipeBook,
    config: ResolvedConfig,
) -> None:
    """One planting slot, in a gap the site parcels already left."""
    for part in icons.build(config.text("site.landscaping_pictogram"), _shifted(slot, shift)):
        emit(
            canvas,
            part,
            layer="SITE",
            role="LANDSCAPING",
            primary=style.site_stroke,
            palette={"paper": style.paper, "ink": style.ink},
        )


def _route(
    canvas: Canvas,
    route: VehicleRoute,
    shift: Units,
    *,
    style: SheetStyle,
    metrics: FontMetrics,
    clear: Sequence[Rect] = (),
) -> None:
    """One truck route: bold brown dotted, arrowhead at the shutter.

    Inbound and outbound share the colour deliberately, so vehicle movement
    reads as one convention; only the endpoint and the label distinguish them.
    """
    bounds = _shifted(route.polyline.bounds(), shift)
    canvas.path(
        "TRUCK_ROUTE",
        _polyline_d(route.polyline, shift),
        bounds,
        layer="ROUTE",
        stroke=style.route,
        stroke_width=_ROUTE_W,
        dash="9 7",
        fill="none",
        owner_id=route.endpoint_room_id,
        # Dashed, so without a casing the site fill shows through every gap and
        # the route reads as a row of marks rather than a path.
        halo=style.paper,
        halo_d=withhold(_polyline_d(route.polyline, shift), clear, casing_width(_ROUTE_W)),
    )
    end = route.polyline.end
    tip = Point(end.x, end.y + shift)
    previous = route.polyline.points[-2]
    direction = Decimal(-1) if previous.x.value > end.x.value else Decimal(1)
    head = Decimal(9)
    canvas.path(
        "ROUTE_ARROW",
        f"M{tip.x.value},{tip.y.value} "
        f"L{tip.x.value - direction * head},{tip.y.value - head / 2} "
        f"L{tip.x.value - direction * head},{tip.y.value + head / 2} Z",
        Rect(tip.x - Units(head), tip.y - Units(head), Units(head * 2), Units(head * 2)),
        layer="ROUTE",
        stroke=style.route,
        stroke_width=Decimal("0.8"),
        fill=style.route,
        owner_id=route.endpoint_room_id,
    )
    label_at = Point(route.polyline.points[1].x, route.polyline.points[1].y + shift)
    canvas.text(
        "ROUTE_LABEL",
        Point(label_at.x + Units(Decimal(8)), label_at.y - Units(Decimal(6))),
        route.label,
        layer="ROUTE",
        size=Decimal(9),
        fill=style.route,
        family=style.sans,
        weight="bold",
        advance=metrics.advance(route.label, Decimal(9), bold=True),
        owner_id=route.endpoint_room_id,
    )


def _shutter(canvas: Canvas, shutter: Shutter, shift: Units, *, style: SheetStyle) -> None:
    """A segmented roller shutter on the room's exterior wall.

    Built from several primitives rather than one bar: the spec's vector rule
    refuses a single unstyled rectangle as a glyph, and a segmented body is what
    makes it read as a roller door rather than a thick wall.
    """
    box = _shifted(shutter.glyph, shift)
    canvas.rect(
        "SHUTTER",
        box,
        layer="SHUTTER",
        fill=style.shutter_fill,
        stroke=style.ink,
        stroke_width=Decimal("1.2"),
        owner_id=shutter.room_id,
    )
    slats = 5
    step = box.height / slats
    for index in range(1, slats):
        y = (box.y + step * index).value
        canvas.path(
            "SHUTTER_SLAT",
            f"M{box.x.value},{y} L{box.right.value},{y}",
            Rect(box.x, Units(y), box.width, Units(Decimal(0))),
            layer="SHUTTER",
            stroke=style.ink,
            stroke_width=Decimal("0.6"),
            fill="none",
            owner_id=shutter.room_id,
        )
    for rail_y in (box.y, box.bottom):
        canvas.path(
            "SHUTTER_RAIL",
            f"M{box.x.value},{rail_y.value} L{box.right.value},{rail_y.value}",
            Rect(box.x, rail_y, box.width, Units(Decimal(0))),
            layer="SHUTTER",
            stroke=style.ink,
            stroke_width=Decimal("1.8"),
            fill="none",
            owner_id=shutter.room_id,
        )


#: What §16i names as the thing an overlay may not occlude: "the footprint, the
#: mark, the identifier or the annotation". Read off the ledger rather than
#: re-derived from the model, so the strip a casing is cleared of is the
#: rectangle the body was actually drawn in.
_INVIOLABLE: Final = ("EQUIPMENT_BODY", "EQUIPMENT_BODY_ID", "EQUIPMENT_BODY_DIM")


def _physical_obstacles(canvas: Canvas) -> tuple[Rect, ...]:
    """Every drawn object a route's casing is forbidden to paint over."""
    return tuple(e.rect for role in _INVIOLABLE for e in canvas.entries_with_role(role))


def _flow_leg(
    canvas: Canvas,
    leg: FlowLeg,
    shift: Units,
    *,
    style: SheetStyle,
    clear: Sequence[Rect] = (),
) -> None:
    """One room-to-room leg, with its own exit mark and its own arrowhead.

    Discrete rather than continuous, so a reader can tell which room each line
    leaves and which it enters. The exit is an open circle and the entry a solid
    head -- two different marks, because "visually distinct from each other on
    every leg" is the requirement, not merely "both present".

    Material is solid, personnel is dashed. The two traces follow the same
    reading-order path (§10/§11), so on a single-flow schematic and where the two
    run parallel on the floor plan, colour alone is too faint a difference to read
    at a glance -- a dashed line and a solid one are not. This is the reference's
    own distinction, and it is what makes File 3's two pages tell apart.
    """
    personnel = leg.kind is FlowKind.PERSONNEL
    colour = style.personnel_flow if personnel else style.material_flow
    owner = f"{leg.kind.value}-{leg.ordinal}"
    trace = "FLOW_PERSONNEL" if personnel else "FLOW_MATERIAL"
    canvas.path(
        "FLOW_LEG",
        _polyline_d(leg.polyline, shift),
        _shifted(leg.polyline.bounds(), shift),
        layer=trace,
        stroke=colour,
        stroke_width=_FLOW_W,
        dash=_PERSONNEL_FLOW_DASH if personnel else None,
        fill="none",
        owner_id=owner,
        # A leg crosses corridor bands, card fills and the watermarks inside
        # them, and it is at those crossings that a reader is trying hardest to
        # follow it. The casing is what keeps it followable there.
        halo=style.paper,
        halo_d=withhold(_polyline_d(leg.polyline, shift), clear, casing_width(_FLOW_W)),
    )

    start = Point(leg.exit_point.x, leg.exit_point.y + shift)
    radius = Decimal("3.4")
    canvas.path(
        "FLOW_EXIT",
        f"M{start.x.value - radius},{start.y.value} "
        f"a{radius},{radius} 0 1 0 {radius * 2},0 "
        f"a{radius},{radius} 0 1 0 {-radius * 2},0",
        Rect(
            start.x - Units(radius),
            start.y - Units(radius),
            Units(radius * 2),
            Units(radius * 2),
        ),
        layer=trace,
        stroke=colour,
        stroke_width=Decimal("1.4"),
        fill=style.paper,
        owner_id=owner,
    )

    tip = Point(leg.entry_point.x, leg.entry_point.y + shift)
    before = leg.polyline.points[-2]
    head = Decimal(8)
    # The final approach is always vertical into the door, so the head points
    # along it; a horizontal last leg would mean the door sits on a side wall,
    # which §7e never produces.
    facing = Decimal(1) if before.y.value < leg.entry_point.y.value else Decimal(-1)
    canvas.path(
        "FLOW_ARROW",
        f"M{tip.x.value},{tip.y.value} "
        f"L{tip.x.value - head / 2},{tip.y.value - facing * head} "
        f"L{tip.x.value + head / 2},{tip.y.value - facing * head} Z",
        Rect(tip.x - Units(head), tip.y - Units(head), Units(head * 2), Units(head * 2)),
        layer=trace,
        stroke=colour,
        stroke_width=Decimal("0.8"),
        fill=colour,
        owner_id=owner,
    )


def building_of(model: FacilityDataModel) -> Building:
    """The single building this scope draws. Multi-building arrives with §8a."""
    return model.buildings[0]
