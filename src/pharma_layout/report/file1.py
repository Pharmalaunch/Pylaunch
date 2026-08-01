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
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

from openpyxl import Workbook

from pharma_layout.config.resolved import ResolvedConfig
from pharma_layout.errors import ReportError
from pharma_layout.model.dim import DimFormatter
from pharma_layout.model.entities import ProvenanceNote, Room
from pharma_layout.model.fdm import FacilityDataModel
from pharma_layout.model.sortkeys import ROOM_ORDER
from pharma_layout.naming import artifact_name
from pharma_layout.report.registers import check_builders, columns_for, resolve_sort
from pharma_layout.report.xlsx import Sheet, workbook_of, write_workbook

__all__ = ["build_file1", "write_file1"]

#: The Room Register sort names the pack may use, each mapped to its ordering.
_ROOM_SORTS: Mapping[str, Callable[[Room], tuple[object, ...]]] = {
    "room_id_asc": ROOM_ORDER,
}


def build_file1(
    model: FacilityDataModel, config: ResolvedConfig, formatter: DimFormatter
) -> Workbook:
    """Assemble the File 1 workbook: the Room Register, then the disclosures."""
    return workbook_of(
        (
            _room_register(model, config, formatter),
            _assumptions(model),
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
    builders = _room_builders(config, formatter)
    check_builders("room", columns, builders)
    order = resolve_sort("room", config, _ROOM_SORTS)
    rooms = sorted(model.rooms, key=order)
    rows = [[builders[name](room) for name in columns] for room in rooms]
    return Sheet("Room Register", columns, rows)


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
    config: ResolvedConfig, formatter: DimFormatter
) -> Mapping[str, Callable[[Room], object]]:
    """One builder per Room Register column, keyed by the column's header.

    The pressure vocabulary is the card's own, read once here, so the regime a
    reviewer reads in the register is the string the drawing prints on the card.
    """
    abbr = {str(k): str(v) for k, v in config.mapping("vocab.pressure_abbr").items()}
    unstated = config.text("card.pressure_unstated_label")
    return {
        "Room_ID": lambda r: r.room_id,
        "Room Name": lambda r: r.name,
        "Zone": lambda r: r.zone,
        "Zone Class": lambda r: r.zone_class.label,
        "Room Dimensions": lambda r: formatter.render(r.dims),
        "Pressure Regime": lambda r: _pressure(r, abbr, unstated),
        "Shared (2+ drugs)": lambda r: "Yes" if _is_shared(r) else "No",
        "Source_Record_ID(s)": _sids,
        "Confidence": lambda r: r.confidence.value,
    }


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
