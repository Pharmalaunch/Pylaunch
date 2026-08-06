"""Module 5 -- the Material, Personnel & Waste Flow Diagrams (Step 6 §13).

Three drawings on one reconstructed plan skeleton: how materials move, how
people move, and how waste leaves. One flow per page, because the whole reason
they are three drawings and not one is that a reader can follow a single
movement without another crossing it.

**The geometry is reconstructed, not re-derived.** §13 is explicit: the placements
the Room Register persists are re-used, and the plant is never recomputed from
the Equipment Matrix. Every rectangle here is the rectangle the floor plan drew.

**Waste is derived; the other two are read.** The model traces material and
personnel already. Waste is the third convention §13 asks for and no stage
before this one produced it, so each equipment-bearing room's egress to the
effluent element of the utility row is derived here -- and where the utility row
names no such element, no leg is drawn and the gap is recorded rather than a
destination invented.
"""

from __future__ import annotations

from pathlib import Path

from docx.document import Document
from docx.shared import Length

from pharma_layout.naming import artifact_name
from pharma_layout.plan.diagrams import MATERIAL, PERSONNEL, WASTE, flow_svg
from pharma_layout.plan.model import GAP, Note, PlanningModel
from pharma_layout.plan.writers import (
    diagram_of,
    gaps_section,
    heading,
    new_document,
    note,
    place_diagram,
    row,
    table,
    write_document,
)

__all__ = ["build"]

TITLE = "Material, Personnel & Waste Flow Diagrams"
_SUBTITLE = (
    "The three movement conventions drawn separately over the concept layout, each "
    "corridor-routed and offset where they would otherwise coincide."
)

_CAPTIONS = {
    MATERIAL: (
        "Receipt to dispensing to processing to filling and packing to dispatch. Legs are "
        "corridor-routed and never cross a room card."
    ),
    PERSONNEL: (
        "Entry through gowning, into classified areas, out through de-gowning. The change "
        "rooms are walked in sequence, ascending on entry and descending on exit."
    ),
    WASTE: (
        "Room egress routed to the effluent-treatment element of the utility row, kept "
        "segregated from both the material and the personnel routes."
    ),
}


def build(plan: PlanningModel, out_dir: Path) -> Path:
    enriched = plan.with_notes(_waste_notes(plan))
    doc, available = new_document(enriched, TITLE, _SUBTITLE)
    _legend(doc)

    for kind in (MATERIAL, PERSONNEL, WASTE):
        _flow(enriched, doc, kind, available=available)

    gaps_section(doc, enriched)
    return write_document(
        doc, plan.config, out_dir / artifact_name(plan.config, "plan05", ".docx")
    )


def _legend(doc: Document) -> None:
    heading(doc, "Legend", level=1)
    note(
        doc,
        "Room boxes are coloured by cleanroom grade and labelled with the Room_ID the Room "
        "Register uses. Corridors are the pale bands between the room rows; the dashed boxes "
        "along the top and bottom are the site context strip and the utility row. Routing is "
        "orthogonal, and where two conventions would run along one corridor centre they are "
        "drawn half a metre apart.",
    )
    built = table(doc, ("Flow", "What it shows"))
    for kind in (MATERIAL, PERSONNEL, WASTE):
        row(built, (kind, _CAPTIONS[kind]))


def _flow(
    plan: PlanningModel, doc: Document, kind: str, *, available: tuple[Length, Length]
) -> None:
    diagram = diagram_of(f"{kind} flow", flow_svg(plan, kind))
    place_diagram(
        doc,
        plan,
        f"{kind} flow",
        diagram,
        available=available,
        caption=_CAPTIONS[kind],
    )


def _waste_notes(plan: PlanningModel) -> tuple[Note, ...]:
    """§23 -- the waste route is derived, and says so; or it is absent, and says that.

    Recorded against the facility rather than a room, because it is a statement
    about the layout as a whole: either the utility row carries a treatment
    element every room can reach, or it carries none and no room can.
    """
    treatment = [
        element.name
        for element in plan.facility.site
        if any(word in element.name.casefold() for word in ("waste", "etp", "effluent"))
    ]
    if treatment:
        return (
            Note(
                GAP,
                "Waste flow",
                f"No input to this package states a waste route. Each equipment-bearing room's "
                f"egress is derived to {treatment[0]} in the utility row, as the shortest "
                f"orthogonal path out of the room and across to that element.",
            ),
        )
    return (
        Note(
            GAP,
            "Waste flow",
            "The utility row names no effluent-treatment or waste element, so no waste route "
            "is drawn. A destination is not invented; the design team must site one.",
        ),
    )
