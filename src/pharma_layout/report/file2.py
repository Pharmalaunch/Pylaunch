"""File 2 -- the Equipment Register.

One row per equipment item per room, in Room_ID-then-Source_Record_ID order --
the same order the drawing's schedule reads, from the same ``EQUIPMENT_ORDER``
key, so the register and the sheet cannot list the items differently.

The values are the drawing's own. The equipment name is ``display_equipment``,
the model-and-name run the card and the schedule both print, so a machine that
reads three characters differently in File 2 than on the sheet is impossible by
construction. The dimensions are ``DimFormatter``. And the **Watermark** column
-- an addition beyond the spec's six columns, carried in ``extra_columns`` so the
line between the spec's set and ours stays in the pack -- spells out in words the
pictogram the card draws over each item, read from the same ``icons.category_rules``
notes the Legend keys its watermark section from. The drawing shows the glyph;
the register names it; both come from one table.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from pathlib import Path

from openpyxl import Workbook

from pharma_layout.config.resolved import ResolvedConfig
from pharma_layout.model.dim import DimFormatter
from pharma_layout.model.entities import Equipment
from pharma_layout.model.fdm import FacilityDataModel
from pharma_layout.model.sortkeys import EQUIPMENT_ORDER
from pharma_layout.naming import artifact_name
from pharma_layout.report.registers import check_builders, columns_for, resolve_sort
from pharma_layout.report.xlsx import Sheet, workbook_of, write_workbook

__all__ = ["build_file2", "write_file2"]

#: The Equipment Register sort names the pack may use, each mapped to its ordering.
_EQUIPMENT_SORTS: Mapping[str, Callable[[Equipment], tuple[object, ...]]] = {
    "room_id_then_sid": EQUIPMENT_ORDER,
}


def build_file2(
    model: FacilityDataModel, config: ResolvedConfig, formatter: DimFormatter
) -> Workbook:
    """Assemble the File 2 workbook: the Equipment Register."""
    return workbook_of((_equipment_register(model, config, formatter),))


def write_file2(
    model: FacilityDataModel,
    config: ResolvedConfig,
    formatter: DimFormatter,
    out_dir: Path,
) -> Path:
    """Write File 2 to ``out_dir`` and return its path."""
    path = out_dir / artifact_name(config, "equipment", ".xlsx")
    write_workbook(build_file2(model, config, formatter), path)
    return path


# ----------------------------------------------------------------- register


def _equipment_register(
    model: FacilityDataModel, config: ResolvedConfig, formatter: DimFormatter
) -> Sheet:
    """One row per equipment item, in Room_ID-then-Source_Record_ID order."""
    columns = columns_for("equipment", config)
    builders = _equipment_builders(model, config, formatter)
    check_builders("equipment", columns, builders)
    order = resolve_sort("equipment", config, _EQUIPMENT_SORTS)
    items = sorted(model.equipment, key=order)
    rows = [[builders[name](item) for name in columns] for item in items]
    return Sheet("Equipment Register", columns, rows)


def _equipment_builders(
    model: FacilityDataModel, config: ResolvedConfig, formatter: DimFormatter
) -> Mapping[str, Callable[[Equipment], object]]:
    """One builder per Equipment Register column, keyed by the column's header.

    The name and the watermark are looked up through the model once here: the
    display name from the source record the item came from, the watermark from
    the pictogram the room assigned that item, so both trace to the same source
    the drawing uses rather than being recomputed.
    """
    display = {record.sid: record.display_equipment for record in model.records}
    watermark = _watermark_labels(model, config)
    return {
        "Room": lambda e: e.room_id,
        "Source_Record_ID": lambda e: e.sid,
        "Equipment": lambda e: display.get(e.sid, e.name),
        "Category": lambda e: e.category,
        "Qty": lambda e: e.qty,
        "Dimensions": lambda e: formatter.render(e.dims),
        "Watermark": lambda e: watermark.get(e.sid, ""),
    }


def _watermark_labels(model: FacilityDataModel, config: ResolvedConfig) -> Mapping[str, str]:
    """Each equipment item's sid mapped to the words its watermark pictogram means.

    Two hops, both from tables the drawing already uses: the item's pictogram is
    the ``recipe_id`` the room assigned it, and that recipe's words are the
    ``note`` on the ``icons.category_rules`` entry that names it -- the very
    mapping the Legend keys its watermark section from. First note wins where a
    recipe is reached by more than one rule, matching the Legend.
    """
    notes: dict[str, str] = {}
    for rule in config.seq("icons.category_rules"):
        value, note = rule.get("value"), rule.get("note")
        if value and note:
            notes.setdefault(str(value), str(note))
    return {
        icon.sid: notes.get(icon.recipe_id, "")
        for room in model.rooms
        for icon in room.icons
    }
