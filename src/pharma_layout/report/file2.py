"""File 2 -- the Equipment Register.

One row per equipment item per room, in Room_ID-then-Source_Record_ID order --
the same order the drawing's schedule reads, from the same ``EQUIPMENT_ORDER``
key, so the register and the sheet cannot list the items differently.

The values are the drawing's own. Equipment and Equipment Model Name are the
two fields §14 lists, split here and joined on the card, where a detail block
has one line to spend; the two together reproduce the card's
``display_equipment`` exactly. The dimensions are ``DimFormatter``. And the
**Watermark** column -- an addition beyond the spec's six columns, carried in
``extra_columns`` so the line between the spec's set and ours stays in the pack
-- names the pictogram the card draws over each item, read from the same
``icons.category_rules`` the Legend keys its watermark section from. The drawing
shows the glyph; the register names it; both come from one table.

**Dimensions is the machine, not a rectangle of its area.** The later script
(§14 there) derives this cell instead as the category area times quantity,
re-expressed at the fixed elongation ratio, and its reference output shows every
one of 49 footprints at that single ratio. That reading was measured against
this build and not adopted, for three reasons worth recording so it is not
"fixed" later:

* It states something untrue of the object. A depyrogenation tunnel is
  6.0 x 1.8 m. Its area re-shaped at 1.35 is 3.82 x 2.83, which describes no
  machine anyone can buy.
* It would contradict the rest of the package. ``G32_EQUIPMENT_CONTAINMENT``
  grew that room to 6.0 m *because the tunnel is 6.0 m long*, and
  ``G31_DOOR_INGRESS`` sized its door from the 1.8 m face it presents. A
  register stating 3.82 x 2.83 disagrees with the room and the door printed
  beside it, in one workbook.
* It buys nothing measurable. The reference cannot be reproduced by changing the
  shape rule or the ratio: its category areas differ from this pack's -- 12.01
  m2 against 3.75 m2 for the same category -- so no elongation value lands on
  its numbers.

``Equipment Footprint (m)`` resolves as an alias for a pack that wants the later
name, but the *value* stays the machine.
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

    **The name and the model are two columns, because §14 lists two.** They were
    one, filled from ``display_equipment`` -- the *card's* reading, which joins
    them for a detail block with a single line to spend. In a register that
    produced one 150-character cell holding both, and no Equipment Model Name
    column at all: `ZT230 RFID/Barcode Receiving Station with WMS Integration
    Fully Automated Material Receipt & Verification System for Goods Receipt &
    Verification`. The model is carried through unchanged and left blank where
    the input row leaves it blank, which §14 requires in those words.

    The card keeps ``display_equipment``. Joining them there is right -- it has
    one line -- and this is a register, where a column is a field.

    ``Room (Room_ID)`` is §14's own header; ``Room`` is kept beside it so a pack
    pinned to the older name still resolves rather than failing
    :func:`check_builders`.
    """
    watermark = _watermark_labels(model, config)
    return {
        "Room (Room_ID)": lambda e: e.room_id,
        "Room": lambda e: e.room_id,
        "Source_Record_ID": lambda e: e.sid,
        "Equipment": lambda e: e.name,
        "Equipment Model Name": lambda e: e.model or "",
        "Category": lambda e: e.category,
        "Qty": lambda e: e.qty,
        "Dimensions": lambda e: formatter.render(e.dims),
        # §14 calls this column `Dimensions` and that is the shipped default.
        # The later script renames it `Equipment Footprint (m)`; resolving both
        # costs a line and lets a pack pick without a code change.
        "Equipment Footprint (m)": lambda e: formatter.render(e.dims),
        "Watermark": lambda e: watermark.get(e.sid, ""),
    }


def _watermark_labels(model: FacilityDataModel, config: ResolvedConfig) -> Mapping[str, str]:
    """Each equipment item's sid mapped to what its watermark pictogram is called.

    Two hops, both from tables the drawing already uses: the item's pictogram is
    the ``recipe_id`` the room assigned it, and that recipe's name is the
    ``label`` on the ``icons.category_rules`` entry that names it -- the very
    mapping the Legend keys its watermark section from. First rule wins where a
    recipe is reached by more than one, matching the Legend.

    ``label``, not ``note``. §13 asks this column for "a short descriptive
    icon-category label" and gives `Storage/Shelf` as one of its examples; the
    note is the sentence explaining the rule to a reviewer -- *Storage,
    quarantine or controlled storage* -- which is what the column carried, and
    is prose where a label was wanted. The note remains the fallback so a pack
    written before labels existed still fills the column rather than blanking
    it, which §13 forbids outright.
    """
    labels: dict[str, str] = {}
    for rule in config.seq("icons.category_rules"):
        value = rule.get("value")
        text = rule.get("label") or rule.get("note")
        if value and text:
            labels.setdefault(str(value), str(text))
    return {
        icon.sid: labels.get(icon.recipe_id, "")
        for room in model.rooms
        for icon in room.icons
    }
