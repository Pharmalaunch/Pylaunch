"""File 4 -- the Facility Area Programme, its registers and the plot derivation.

The deliverable a client costs a building from. Where the Room Register says
what the rooms are and the floor plan says where they sit, this says what the
facility *is* in area terms: an engineered programme of named categories, the
plot that holds them, and the registers a services engineer needs to size the
utilities and the air handling.

**Nothing here is computed.** :mod:`pharma_layout.programme` does the
arithmetic and a gate re-runs it against what was written; this module chooses
tables and words. That split is deliberate -- a document that computed its own
figures would be a second answer to every question the registers already
answer, and the one that lost would be the one a reader had in front of them.

**Two units on every figure.** §17a and §17c both ask for the matrix in metric
and imperial, so each table carries both and the conversion constants are
config, not literals in a format string.

**The registers are the model's, not this file's.** The Corridor & Other Details
and Exterior Access registers are the same builders File 1 uses, imported rather
than rewritten: two copies of a register is two registers that can disagree
about the building.
"""

from __future__ import annotations

import io
from collections.abc import Iterable, Sequence
from decimal import Decimal
from pathlib import Path

import docx
from docx.document import Document
from docx.enum.text import WD_BREAK
from docx.shared import Cm, Length, Pt
from docx.table import Table

from pharma_layout.config.resolved import ResolvedConfig
from pharma_layout.model.dim import DimFormatter
from pharma_layout.model.enums import RoomKind
from pharma_layout.model.fdm import FacilityDataModel
from pharma_layout.model.sortkeys import ROOM_ORDER, room_id_sort_value
from pharma_layout.model.units import Scale
from pharma_layout.naming import artifact_name
from pharma_layout.programme import Programme, build_programme
from pharma_layout.render.plotfit import render_plot_fit
from pharma_layout.report.file1 import corridor_details_sheet, exterior_access_sheet
from pharma_layout.report.file3 import Diagram, aspect_ratio, embed_svg, fit_to_page
from pharma_layout.report.ooxml import normalize_zip, page_setup, pin_properties
from pharma_layout.report.xlsx import Sheet

__all__ = ["build_file4", "write_file4"]

_2DP = Decimal("0.01")

#: Built with ``chr`` rather than as literals, following File 1's en dash: a
#: multiplication sign is indistinguishable from a lower-case x in source, and a
#: document that silently used the wrong one would read as a typo forever.
_TIMES: str = chr(0x00D7)
_DIVIDE: str = chr(0x00F7)
_ARROW: str = chr(0x2192)
_SQ: str = chr(0x00B2)
_TABLE_STYLE = "Table Grid"


#: A4 portrait. Wider margins than File 3's diagram pages: this file is running
#: text and ten tables, which a 1 cm margin sets uncomfortably close to the edge.
_PAGE_W, _PAGE_H = Cm(21.0), Cm(29.7)
_MARGIN = Cm(2.0)


def build_file4(
    model: FacilityDataModel, config: ResolvedConfig, formatter: DimFormatter, scale: Scale
) -> Document:
    """Assemble the area programme document."""
    programme = build_programme(model, config, scale)
    sqft = config.decimal("programme.sqft_per_sqm")
    feet = config.decimal("programme.feet_per_metre")

    doc = docx.Document()
    pin_properties(doc)
    available = page_setup(doc, width=_PAGE_W, height=_PAGE_H, margin=_MARGIN)
    doc.add_heading(config.text("project.name"), level=0)
    _note(
        doc,
        "Facility area programme, plot derivation and supporting registers. "
        "Every figure is computed from the Room Register, the Equipment Matrix "
        "and the packaged constants; none is authored for this project.",
    )

    _area_programme(doc, programme, sqft)
    _building_versus_site(doc, programme, sqft)
    _plot_derivation(doc, programme, feet)

    doc.add_paragraph().add_run().add_break(WD_BREAK.PAGE)
    doc.add_heading("Supporting facility registers", level=1)
    for sheet in _registers(model, config, formatter):
        _sheet_table(doc, sheet)

    _plot_fit(doc, model, config, formatter, programme, available=available)
    return doc


def _plot_fit(
    doc: Document,
    model: FacilityDataModel,
    config: ResolvedConfig,
    formatter: DimFormatter,
    programme: Programme,
    *,
    available: tuple[Length, Length],
) -> None:
    """§17e -- the simplified schematic, on its own page.

    Embedded as the SVG itself through File 3's machinery, so this file is a
    function of the model's bytes exactly as that one is. Not the coloured card
    diagram: §17e asks for plain boxes showing how the rooms fit the plot, and
    :mod:`pharma_layout.render.plotfit` draws only that.
    """
    svg = render_plot_fit(model, config, formatter, programme)
    diagram = Diagram(label="Plot-fit schematic", svg=svg, ratio=aspect_ratio(svg))
    doc.add_paragraph().add_run().add_break(WD_BREAK.PAGE)
    doc.add_heading("Plot-fit schematic", level=1)
    _note(
        doc,
        "The same rooms, rows and corridors as the floor plan, drawn plainly to "
        "show how they fit the plot. Each box carries its room number, its "
        "dimensions and its door dimension; the plot is dimensioned on the outer "
        "edges and matches the derivation above.",
    )
    width, height = fit_to_page(diagram.ratio, available)
    paragraph = doc.add_paragraph()
    paragraph.paragraph_format.space_before = Cm(0)
    embed_svg(doc, paragraph.add_run(), diagram, width=width, height=height)


def write_file4(
    model: FacilityDataModel,
    config: ResolvedConfig,
    formatter: DimFormatter,
    scale: Scale,
    out_dir: Path,
) -> Path:
    """Write File 4 to ``out_dir`` and return its path."""
    raw = io.BytesIO()
    build_file4(model, config, formatter, scale).save(raw)
    data = raw.getvalue()
    if config.flag("output.docx_normalize_zip_timestamps"):
        data = normalize_zip(data)
    path = out_dir / artifact_name(config, "file4", ".docx")
    path.write_bytes(data)
    return path


# ------------------------------------------------------------------- §17a-c


def _area_programme(doc: Document, programme: Programme, sqft: Decimal) -> None:
    doc.add_heading("Facility area programme", level=1)
    _note(
        doc,
        "Built bottom-up from named categories, never as a bounding-box "
        "remainder. The five line items sum to the Building Gross Area.",
    )
    table = _table(doc, ("Line item", f"m{_SQ}", f"ft{_SQ}", "How it was computed"))
    for line in programme.lines:
        _row(table, (line.name, _n(line.area.value), _n(line.area.value * sqft),
                     line.arithmetic))
    _row(
        table,
        ("BUILDING GROSS AREA", _n(programme.building_gross.value),
         _n(programme.building_gross.value * sqft), "sum of the five line items above"),
        bold=True,
    )
    _note(
        doc,
        f"Net-to-gross efficiency: {programme.net_to_gross} "
        f"(net room area {_DIVIDE} Building Gross Area), for checking against "
        f"pharmaceutical sterile-facility norms.",
    )


def _building_versus_site(doc: Document, programme: Programme, sqft: Decimal) -> None:
    doc.add_heading("Building gross area versus site parcel", level=1)
    _note(
        doc,
        "Three separate metrics. The building gross area is the enclosed, "
        "conditioned manufacturing building; the site development area is the "
        "ground around it. They are never summed into one figure -- the only "
        "sum defined between them is the total site parcel.",
    )
    table = _table(doc, ("Metric", f"m{_SQ}", f"ft{_SQ}", "What it covers"))
    for name, area, what in (
        ("Building gross area (programmed)", programme.building_gross,
         "the five programmed categories above"),
        ("Building block footprint (as drawn)", programme.building_footprint,
         "the envelope the rooms and corridors occupy on the plan"),
        ("Site development area", programme.site_development,
         "the plot less the building block: courts, gate, utility yard, roads and setbacks"),
        ("Total site parcel", programme.total_parcel,
         "building block footprint plus site development area"),
    ):
        _row(table, (name, _n(area.value), _n(area.value * sqft), what),
             bold=name.startswith("Total"))


def _plot_derivation(doc: Document, programme: Programme, feet: Decimal) -> None:
    doc.add_heading("Plot-dimension derivation", level=1)
    _note(
        doc,
        "Each dimension built component by component with a running total, so "
        "the reader can trace how it was formed. The running total accumulates "
        "the figures as printed.",
    )
    for title, spans, total in (
        ("Breadth (across the plot)", programme.breadth, programme.plot_breadth),
        ("Length (down the plot)", programme.length, programme.plot_length),
    ):
        doc.add_heading(title, level=2)
        table = _table(doc, ("Component", "m", "ft", "Running m", "Running ft"))
        for span in spans:
            _row(table, (span.name, _n(span.length.value), _n(span.length.value * feet),
                         _n(span.running.value), _n(span.running.value * feet)))
        _row(table, ("TOTAL", "", "", _n(total.value), _n(total.value * feet)), bold=True)
    _note(
        doc,
        f"Plot {_n(programme.plot_breadth.value)} m {_TIMES} "
        f"{_n(programme.plot_length.value)} m, reconciling with the total site "
        f"parcel of {_n(programme.total_parcel.value)} m{_SQ}.",
    )


# -------------------------------------------------------------------- §17d


def _registers(
    model: FacilityDataModel, config: ResolvedConfig, formatter: DimFormatter
) -> tuple[Sheet, ...]:
    """The six §17d registers, four built here and two taken from File 1."""
    return (
        _utility_register(model),
        _hvac_register(model, config),
        _personnel_transition_register(model, formatter),
        _site_and_circulation_register(model),
        corridor_details_sheet(model, config),
        exterior_access_sheet(model, config),
    )


def _utility_register(model: FacilityDataModel) -> Sheet:
    """Every distinct utility the input names, and the rooms it serves.

    Resolved by joining each room's linked source records to their Utility
    Requirements text, which is the only place the input states it.
    """
    serves: dict[str, set[str]] = {}
    for room in model.rooms:
        for record in room.records:
            for utility in record.utilities:
                serves.setdefault(str(utility), set()).add(room.room_id)
    rows = [
        [name, str(len(rooms)), ", ".join(sorted(rooms, key=room_id_sort_value))]
        for name, rooms in sorted(serves.items())
    ]
    return Sheet("Utility Register", ("Utility", "Rooms", "Room_IDs served"), rows)


def _hvac_register(model: FacilityDataModel, config: ResolvedConfig) -> Sheet:
    """Per room: what the input classified it as, and what it became.

    The HVAC Classification is the input's own text, carried through unread by
    anything here -- it is the column the grade resolution cross-checks against,
    and a services engineer reads it beside the resolved class to see the two
    agree.
    """
    abbr = {str(k): str(v) for k, v in config.mapping("vocab.pressure_abbr").items()}
    unstated = config.text("card.pressure_unstated_label")
    rows = []
    for room in sorted(model.rooms, key=ROOM_ORDER):
        # Filtered, never `str(x or "")`: that idiom renders a pandas NaN as the
        # literal "nan", which is the defect that silently ate a third of the
        # differential-pressure column once already. The field is `str | None`
        # by the time it reaches here, so falsy means genuinely absent.
        stated = sorted(
            {r.hvac_classification_raw for r in room.records if r.hvac_classification_raw}
        )
        regime = room.pressure.regime
        rows.append(
            [
                room.room_id,
                room.name,
                " / ".join(stated),
                room.zone_class.label,
                abbr[regime.value] if regime is not None else unstated,
            ]
        )
    return Sheet(
        "HVAC / AHU Register",
        ("Room_ID", "Room Name", "HVAC Classification (input)", "Zone Class", "Pressure Regime"),
        rows,
    )


def _personnel_transition_register(
    model: FacilityDataModel, formatter: DimFormatter
) -> Sheet:
    """Each change room, the grade boundary it bridges and its size."""
    rows = []
    for room in sorted(model.rooms, key=ROOM_ORDER):
        if room.kind is not RoomKind.CHANGE:
            continue
        # `is not None`, never truthiness: `ZoneClass.UNCLASSIFIED_CNC` is 0, so
        # `if lower and upper` silently blanked the boundary on every change
        # room that starts from unclassified -- two of the four here.
        lower, upper = room.boundary if room.boundary is not None else (None, None)
        bridged = (
            f"{lower.label} {_ARROW} {upper.label}"
            if lower is not None and upper is not None
            else ""
        )
        rows.append(
            [
                room.room_id,
                room.name,
                bridged,
                formatter.render(room.dims),
                formatter.render(room.door) if room.door else "",
            ]
        )
    return Sheet(
        "Personnel Transition Register",
        ("Room_ID", "Room Name", "Grade boundary bridged", "Dimensions (m)", "Door (m)"),
        rows,
    )


def _site_and_circulation_register(model: FacilityDataModel) -> Sheet:
    """The three structural rows of the layout, and what is in each."""
    top = [e.name for e in model.site if e.slot.name == "CONTEXT_STRIP"]
    bottom = [e.name for e in model.site if e.slot.name != "CONTEXT_STRIP"]
    corridors = [
        f"Corridor {band.number}"
        for building in model.buildings
        for band in building.corridors
    ]
    rows = [
        ["Top: Site Context Strip", str(len(top)), ", ".join(top)],
        ["Middle: Circulation Corridors", str(len(corridors)), ", ".join(corridors)],
        ["Bottom: Utility Row", str(len(bottom)), ", ".join(bottom)],
    ]
    return Sheet("Site & Circulation Register", ("Structural row", "Items", "Elements"), rows)


# -------------------------------------------------------------------- docx


def _table(doc: Document, headers: Sequence[str]) -> Table:
    table: Table = doc.add_table(rows=1, cols=len(headers))
    table.style = _TABLE_STYLE
    for cell, text in zip(table.rows[0].cells, headers, strict=True):
        cell.text = text
        for paragraph in cell.paragraphs:
            for run in paragraph.runs:
                run.bold = True
    return table


def _row(table: Table, values: Iterable[object], *, bold: bool = False) -> None:
    cells = table.add_row().cells  # type: ignore[no-untyped-call]
    for cell, value in zip(cells, values, strict=True):
        cell.text = str(value)
        if bold:
            for paragraph in cell.paragraphs:
                for run in paragraph.runs:
                    run.bold = True


def _sheet_table(doc: Document, sheet: Sheet) -> None:
    doc.add_heading(sheet.title, level=2)
    table = _table(doc, sheet.columns)
    for row in sheet.rows:
        _row(table, ["" if v is None else v for v in row])


def _note(doc: Document, text: str) -> None:
    paragraph = doc.add_paragraph(text)
    for run in paragraph.runs:
        run.font.size = Pt(9)


def _n(value: Decimal) -> str:
    return str(value.quantize(_2DP))

