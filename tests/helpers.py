"""Builders shared across the derive tests.

One factory per entity, with defaults drawn from the real workbooks so a test
that does not care about grade text still exercises the two-zone rules rather
than bypassing them. Every field is overridable, so a test states only the thing
it is about.
"""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path
from typing import Any

from pharma_layout.model.dim import Dim
from pharma_layout.model.entities import PressureResolution, Room, RoomKey, SourceRecord
from pharma_layout.model.enums import Confidence, RoomKind, SizingMethod, Zone, ZoneClass
from pharma_layout.model.trace import RuleTrace
from pharma_layout.model.units import Metres

__all__ = ["assert_images_fit", "made", "record", "room", "script_text"]

_RECORD: dict[str, Any] = {
    "sid": "EM-0001",
    "row_index": 2,
    "drug": "Product A",
    "ingredient": None,
    "option": None,
    "stage": "Filling",
    "operation": "Aseptic Liquid Filling",
    "process_seq": 10,
    "equipment_category": "Liquid Filling Line",
    "equipment_name": "Filler",
    "equipment_model": None,
    "equipment_function": None,
    "qty": 1,
    "qty_confidence": Confidence.CONFIRMED,
    "utilities": (),
    "cleanroom_grade_raw": "Grade A/B",
    "hvac_classification_raw": "ISO 5 (Grade A)",
    "differential_pressure_raw": "Positive, cascading",
    "compatibility_raw": None,
}


def record(**over: Any) -> SourceRecord:
    """One normalised matrix row."""
    return SourceRecord(**{**_RECORD, **over})


def room(
    room_id: str,
    zone_class: ZoneClass,
    *,
    name: str | None = None,
    zone: Zone = "Core Aseptic Processing",
    kind: RoomKind = RoomKind.MATRIX,
    containment: bool = False,
    records: tuple[SourceRecord, ...] = (),
    lead_process_seq: int | None = 10,
    door: Dim | None = None,
    sizing_method: SizingMethod = SizingMethod.EQUIPMENT,
) -> Room:
    """A room with just enough shape for the sequence-walking engines."""
    label = name or f"Room {room_id}"
    return Room(
        room_id=room_id,
        key=RoomKey(label.casefold(), zone_class.name.casefold()),
        name=label,
        zone=zone,
        zone_class=zone_class,
        background_class=None,
        kind=kind,
        drugs=(),
        sharing=None,
        records=records,
        dims=Dim(Metres(Decimal("6.0")), Metres(Decimal("4.0"))),
        dims_confidence=Confidence.ASSUMED,
        sizing_method=sizing_method,
        pressure=PressureResolution(
            None, None, None, RuleTrace.of("test.pressure", "none", confidence=Confidence.ASSUMED)
        ),
        icons=(),
        confidence=Confidence.ASSUMED,
        traces=(),
        lead_process_seq=lead_process_seq,
        containment=containment,
        door=door,
    )


def made(path: Path) -> Path:
    """A directory the writers expect their caller to have created."""
    path.mkdir(parents=True, exist_ok=True)
    return path


def assert_images_fit(doc: Any) -> None:
    """Every picture sits inside the text area of the section holding it.

    A file that sizes an image against a page it did not set produces one that
    runs past the margin and pushes the rest onto following sheets -- which
    reads, to somebody opening it, as a document full of blank pages.
    """
    for section in doc.sections:
        usable_w = section.page_width - section.left_margin - section.right_margin
        usable_h = section.page_height - section.top_margin - section.bottom_margin
        for shape in doc.inline_shapes:
            assert shape.width <= usable_w, (
                f"{shape.width / 360000:.2f} cm wide in a {usable_w / 360000:.2f} cm column"
            )
            assert shape.height <= usable_h, (
                f"{shape.height / 360000:.2f} cm tall on a {usable_h / 360000:.2f} cm page"
            )


def script_text(stem: str) -> str:
    """One committed instruction script, as the Markdown that is read.

    The extractions live in the package rather than beside their `.docx`,
    because that is what ships in the wheel and what a fresh install falls back
    to when nothing has been bound. Five tests assert the code against a table
    in one of these documents; the path lives here so a future move is one edit.
    """
    from pharma_layout.instructions.registry import SLOTS  # noqa: PLC0415

    found = next((s for s in SLOTS if s.script_stem == stem), None)
    assert found is not None, f"{stem} is not a committed script"
    body = found.packaged()
    assert body is not None, f"{stem} has no committed extraction"
    return body


def master_ledger(result) -> tuple:
    """The ledger of §16n's "controlling geometric view", and only that.

    Panels are filtered copies of the master plan, so any test that *counts*
    drawn objects across `result.sheets` counts each card once per panel. That
    was invisible while panels published only on a facility large enough to
    split -- a fixture below the threshold had one sheet and the count was the
    truth. It stopped being invisible when §16n's trigger was corrected from a
    room count to the congestion test the clause actually states.

    Set-based assertions are unaffected and need not use this; counts do.
    """
    from pharma_layout.layout.sheets import KIND_FLOOR_PLAN, KIND_SINGLE  # noqa: PLC0415

    plan = next(
        p for p in result.model.sheets if p.kind in (KIND_FLOOR_PLAN, KIND_SINGLE)
    )
    return next(s for s in result.sheets if s.sheet_id == plan.sheet_id).ledger
