"""File 1 -- the Room Register workbook, the governing document.

Every value the drawing shows is derived from the model that populates this
book, and the drawing states File 1 is authoritative for all of them. It is a
spreadsheet, not the legacy Word document the first spec asked for under §6: the
schematic-diagram spec makes the registers the governing artefact and gives the
Word format to the schematic diagrams (File 3) instead. ``output.file1_format``
records that choice, and this writer refuses anything but ``xlsx`` rather than
producing a file that disagrees with its own extension.

**One source per value.** File 1 and the drawing may not disagree on a value,
and the cheapest way to guarantee that is to have one formatter behind each:
``DimFormatter`` renders every dimension, ``ZoneClass.label`` names every class,
and the pressure regime is spelt with the card's own ``vocab.pressure_abbr``
vocabulary. A register that formatted a value its own way would be a second path
that could drift, which is the failure the shared model exists to prevent.

**The columns are the pack's.** Each register reads its column set and its sort
from ``registers.*``, so a project reorders or renames a column by editing
configuration. A column the configuration names but this module has no builder
for is a loud error, not a blank column: the two are kept in lock-step so a
register cannot silently omit what the pack asked it to carry.

**The supporting registers travel with it.** Beyond the Room Register, File 1
carries the §8d Corridor and Other Details register, the §8e Exterior Access &
Shutter register, the disclosures (Appendix A/B), and the §22 Source
Traceability register (Appendix E) -- each a worksheet, each read off the same
canonical model, so they cannot disagree with the drawing or with one another.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from openpyxl import Workbook

from pharma_layout.config.resolved import ResolvedConfig
from pharma_layout.errors import ReportError
from pharma_layout.model.dim import DimFormatter
from pharma_layout.model.entities import ProvenanceNote, Room, Shutter, SiteElement
from pharma_layout.model.enums import SiteSlot
from pharma_layout.model.fdm import FacilityDataModel
from pharma_layout.model.sortkeys import ROOM_ORDER, room_id_sort_value
from pharma_layout.naming import artifact_name
from pharma_layout.report.registers import (
    check_builders,
    columns_for,
    require_sort,
    resolve_sort,
)
from pharma_layout.report.xlsx import Sheet, workbook_of, write_workbook

__all__ = [
    "build_file1",
    "corridor_details_sheet",
    "exterior_access_sheet",
    "write_file1",
]

#: The Room Register sort names the pack may use, each mapped to its ordering.
_ROOM_SORTS: Mapping[str, Callable[[Room], tuple[object, ...]]] = {
    "room_id_asc": ROOM_ORDER,
}

#: Appendix E is one row per Room_ID (§22), so its ``room_id_then_sid`` sort has
#: no second key to break -- Room_ID is unique -- and reduces to ``ROOM_ORDER``.
_TRACE_SORTS: Mapping[str, Callable[[Room], tuple[object, ...]]] = {
    "room_id_then_sid": ROOM_ORDER,
}

#: The Exterior Access register is sorted by the shutter's room id.
_EXTERIOR_SORTS: Mapping[str, Callable[[Shutter], tuple[object, ...]]] = {
    "room_id_asc": lambda shutter: room_id_sort_value(shutter.room_id),
}

#: §8d fixes the Corridor and Other Details register at two columns; unlike the
#: other registers it is composed section by section rather than driven by the
#: pack's column list, so the columns are asserted rather than read as free text.
_CORRIDOR_COLUMNS: tuple[str, ...] = ("Position", "Box Name")

#: The en dash §8d writes its Position labels with -- "Top row {dash} Box 1".
#: Built with ``chr`` rather than as a literal so the spec's exact character
#: reaches the register without an en dash sitting in the source, where it is
#: indistinguishable from a hyphen.
_BOX_DASH: str = chr(0x2013)


def build_file1(
    model: FacilityDataModel, config: ResolvedConfig, formatter: DimFormatter
) -> Workbook:
    """Assemble the File 1 workbook: the Room Register, then its supporting registers."""
    return workbook_of(
        (
            _room_register(model, config, formatter),
            corridor_details_sheet(model, config),
            exterior_access_sheet(model, config),
            _assumptions(model),
            _traceability(model, config),
        )
    )


def write_file1(
    model: FacilityDataModel,
    config: ResolvedConfig,
    formatter: DimFormatter,
    out_dir: Path,
) -> Path:
    """Write File 1 to ``out_dir`` and return its path."""
    fmt = config.text("output.file1_format")
    if fmt != "xlsx":
        raise ReportError(
            "E-RPT-003",
            f"`output.file1_format` is {fmt!r}; this build writes File 1 as an xlsx workbook.",
            remediation="Set `output.file1_format` to `xlsx`. The schematic diagrams (File 3) "
            "carry the .docx format; File 1 is the register spreadsheet.",
            context={"output.file1_format": fmt},
        )
    path = out_dir / artifact_name(config, "file1", ".xlsx")
    write_workbook(build_file1(model, config, formatter), path)
    return path


# ----------------------------------------------------------------- registers


def _room_register(
    model: FacilityDataModel, config: ResolvedConfig, formatter: DimFormatter
) -> Sheet:
    """The Room Register: one row per room, in Room_ID order."""
    columns = columns_for("room", config)
    builders = _room_builders(model, config, formatter)
    check_builders("room", columns, builders)
    order = resolve_sort("room", config, _ROOM_SORTS)
    rooms = sorted(model.rooms, key=order)
    rows = [[builders[name](room) for name in columns] for room in rooms]
    return Sheet("Room Register", columns, rows)


def _traceability(model: FacilityDataModel, config: ResolvedConfig) -> Sheet:
    """Appendix E -- the Source Traceability register: one row per Room_ID (§22).

    What makes every gate auditable after the fact: which source records a room
    carries, the products they originate, and the room's confidence tag. A
    generated room carries none, so its record and product cells are blank and
    its ASSUMED tag says why -- which is the traceability picture, not a gap in it.
    """
    columns = columns_for("appendix_e", config)
    builders: Mapping[str, Callable[[Room], object]] = {
        "Room_ID": lambda r: r.room_id,
        "Room Name": lambda r: r.name,
        "Source_Record_ID(s)": _sids,
        "Originating product(s)": lambda r: ", ".join(r.drugs),
        "Confidence": lambda r: r.confidence.value,
    }
    check_builders("appendix_e", columns, builders)
    order = resolve_sort("appendix_e", config, _TRACE_SORTS)
    rooms = sorted(model.rooms, key=order)
    rows = [[builders[name](room) for name in columns] for room in rooms]
    return Sheet("Traceability", columns, rows)


def exterior_access_sheet(model: FacilityDataModel, config: ResolvedConfig) -> Sheet:
    """§8e -- the Exterior Access & Shutter register.

    One row per exterior shutter, which the §7h rule attaches to the Material
    Reception and Internal Dispatch roles. Read straight off the placed shutters,
    so the wall elevation and purpose here are the ones the drawing renders. An
    undetected role has no shutter and so no row -- the gap is Appendix B's, not
    a line invented here.
    """
    columns = columns_for("exterior_access", config)
    role_of = _role_labels(model)
    builders: Mapping[str, Callable[[Shutter], object]] = {
        "Room_ID": lambda s: s.room_id,
        "Room Name": lambda s: model.room(s.room_id).name,
        "Role": lambda s: role_of.get(s.room_id, ""),
        "Exterior Wall Elevation": lambda s: s.elevation.value.title(),
        "Shutter Purpose": lambda s: s.purpose,
    }
    check_builders("exterior_access", columns, builders)
    order = resolve_sort("exterior_access", config, _EXTERIOR_SORTS)
    shutters = sorted(
        (p.shutter for b in model.buildings for p in b.placements if p.shutter is not None),
        key=order,
    )
    rows = [[builders[name](shutter) for name in columns] for shutter in shutters]
    return Sheet("Exterior Access", columns, rows)


def corridor_details_sheet(model: FacilityDataModel, config: ResolvedConfig) -> Sheet:
    """§8d -- the Corridor and Other Details register, in Position / Box Name form.

    Three sections in a fixed order: the top-row site strip, the corridors in
    ascending number, and the bottom utility row. The corridor's Box Name is its
    descriptive role where the model differentiates one, and blank where the band
    carries mixed, undifferentiated flow -- which is what the default role model
    produces, so the blank is the honest reading and not an omission. The rows
    are composed in Position order rather than sorted from a key, but the sort
    name is still read and refused if it is anything but ``position_asc``.
    """
    columns = columns_for("corridor_details", config)
    if tuple(columns) != _CORRIDOR_COLUMNS:
        raise ReportError(
            "E-RPT-006",
            f"`registers.corridor_details` columns are {columns}, not {list(_CORRIDOR_COLUMNS)}.",
            remediation="The Corridor and Other Details register is a fixed two-column matrix "
            "(§8d); its columns are not configurable. Restore Position and Box Name.",
            context={"columns": columns},
        )
    require_sort("corridor_details", config, frozenset({"position_asc"}))

    mixed = config.text("corridors.name_template_mixed")
    rows: list[Sequence[object]] = []
    for index, element in enumerate(_site_strip(model, SiteSlot.CONTEXT_STRIP), start=1):
        rows.append((f"Top row {_BOX_DASH} Box {index}", element.name))
    for corridor in sorted(model.buildings[0].corridors, key=lambda c: c.number):
        box_name = "" if corridor.role == mixed else corridor.role
        rows.append((f"Corridor {corridor.number}", box_name))
    for index, element in enumerate(_site_strip(model, SiteSlot.UTILITY_ROW), start=1):
        rows.append((f"Bottom row {_BOX_DASH} Box {index}", element.name))
    return Sheet("Corridor Details", _CORRIDOR_COLUMNS, rows)


def _assumptions(model: FacilityDataModel) -> Sheet:
    """Every disclosure this run raised, assumptions then the reviewer work list.

    The two provenance lists the model already carries, rendered as they are
    sorted -- one appendix a reviewer reads top to bottom, the ``Kind`` column
    keeping the assumed values (nobody need act on) apart from the open items
    (someone must). Nothing is recomputed here; the notes are the model's.
    """
    columns = ("Kind", "Tag", "Spec §", "Item", "Applies to")
    rows: list[Sequence[object]] = []
    rows.extend(_note_row("Assumption", note) for note in model.assumptions)
    rows.extend(_note_row("Open item", note) for note in model.open_items)
    return Sheet("Assumptions & Open Items", columns, rows)


def _note_row(kind: str, note: ProvenanceNote) -> tuple[object, ...]:
    return (kind, note.tag.value, f"§{note.spec_ref}", note.text, ", ".join(note.subjects))


# ------------------------------------------------------------ value builders


def _room_builders(
    model: FacilityDataModel, config: ResolvedConfig, formatter: DimFormatter
) -> Mapping[str, Callable[[Room], object]]:
    """One builder per Room Register column, keyed by the column's header.

    The pressure vocabulary is the card's own, read once here, so the regime a
    reviewer reads in the register is the string the drawing prints on the card.

    **The layout-reconstruction fields.** Row Number and Corridor Number are
    §15's own last two columns and were simply missing; Fill Direction, Door
    Edge, Role Tag and Exterior Shutter Side complete the set a later module
    would need to rebuild the geometry from this workbook alone, without going
    back to the Equipment Matrix. Every one is read off the placed layout rather
    than recomputed -- the register states where the drawing actually put the
    room, which is the only version of it worth writing down.

    Two headers carry their old spelling alongside the spec's, so a pack pinned
    to the previous names still resolves rather than failing
    :func:`check_builders`.
    """
    abbr = {str(k): str(v) for k, v in config.mapping("vocab.pressure_abbr").items()}
    unstated = config.text("card.pressure_unstated_label")
    placed = _layout_fields(model)
    role_of = _role_labels(model)

    def at(room: Room, field: str) -> str:
        return str(getattr(placed.get(room.room_id, _NOWHERE), field))

    return {
        "Room_ID": lambda r: r.room_id,
        "Room Name": lambda r: r.name,
        "Zone": lambda r: r.zone,
        "Zone Class": lambda r: r.zone_class.label,
        "Dimensions (m)": lambda r: formatter.render(r.dims),
        "Room Dimensions": lambda r: formatter.render(r.dims),
        "Room Door Dimension (m)": lambda r: formatter.render(r.door) if r.door else "",
        "Door Dimension": lambda r: formatter.render(r.door) if r.door else "",
        "Pressure Regime": lambda r: _pressure(r, abbr, unstated),
        "Shared (2+ drugs)": lambda r: "Yes" if _is_shared(r) else "No",
        "Source_Record_ID(s)": _sids,
        "Confidence": lambda r: r.confidence.value,
        "Row Number": lambda r: at(r, "row"),
        "Corridor Number": lambda r: at(r, "corridor"),
        "Fill Direction": lambda r: at(r, "fill"),
        "Door Edge": lambda r: at(r, "door_edge"),
        "Role Tag": lambda r: role_of.get(r.room_id, ""),
        "Exterior Shutter Side": lambda r: at(r, "shutter"),
    }


@dataclass(frozen=True, slots=True)
class _Placed:
    """Where the layout actually put one room, as the register states it."""

    row: str = ""
    corridor: str = ""
    fill: str = ""
    door_edge: str = ""
    shutter: str = ""


#: For a room the layout never placed. Blank cells rather than a guessed row --
#: a register that invents a coordinate is worse than one that admits a gap.
_NOWHERE: Final = _Placed()


def _layout_fields(model: FacilityDataModel) -> Mapping[str, _Placed]:
    """Each room's row, corridor, fill direction, door edge and shutter side.

    Fill direction is measured, not assumed. The rows serpentine by default, so
    it could be derived from the row number's parity -- but only while that
    setting is on, and a register that reported a direction the placement did
    not take would be worse than one that omitted it. Comparing the first and
    last placed x in the row reads the direction off the drawing itself, and is
    right under any packing rule.
    """
    out: dict[str, _Placed] = {}
    for building in model.buildings:
        at = {p.room_id: p for p in building.placements}
        for row in building.rows:
            placed = [at[rid] for rid in row.room_ids if rid in at]
            if not placed:
                continue
            fill = "L->R" if placed[-1].rect.x.value >= placed[0].rect.x.value else "R->L"
            for placement in placed:
                out[placement.room_id] = _Placed(
                    row=str(row.number),
                    corridor=str(row.corridor),
                    fill=fill,
                    door_edge=placement.door.edge.value.title() if placement.door else "",
                    shutter=(
                        placement.shutter.elevation.value.title() if placement.shutter else ""
                    ),
                )
    return out


def _pressure(room: Room, abbr: Mapping[str, str], unstated: str) -> str:
    regime = room.pressure.regime
    return abbr[regime.value] if regime is not None else unstated


def _is_shared(room: Room) -> bool:
    return bool(room.sharing and room.sharing.shared)


def _sids(room: Room) -> str:
    """The room's source-record ids, sorted, comma-joined; blank when generated.

    A change or support room links to no matrix row, so its cell is empty rather
    than carrying a placeholder that would read as a real id.
    """
    return ", ".join(sorted(record.sid for record in room.records))


def _role_labels(model: FacilityDataModel) -> Mapping[str, str]:
    """Room id to the exterior-access role it plays, for the rooms that play one."""
    pairs = (
        (model.roles.material_reception, "Material Reception"),
        (model.roles.internal_dispatch, "Internal Dispatch"),
    )
    return {room_id: label for room_id, label in pairs if room_id is not None}


def _site_strip(model: FacilityDataModel, slot: SiteSlot) -> list[SiteElement]:
    """The site elements in one row, left to right by their resolved index."""
    return sorted(
        (element for element in model.site if element.slot is slot),
        key=lambda element: element.index,
    )
