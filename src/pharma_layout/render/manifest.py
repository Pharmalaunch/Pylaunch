"""What the drawing owes, fixed before any of it is drawn.

§16b:

    Rendering is driven by a manifest, not audited after the fact. Before any
    drawing object is created, Module 2E constructs the Drawing Element Manifest
    from the approved package ... so that every required count was fixed before
    any drawing object existed and no count can be derived from what happened to
    be drawn.

**This is the expectation half, not the whole clause.** §16b also requires the
renderer to iterate the manifest and forbids any drawing object created by
another path -- an inversion of `render/sheet.py` rather than an addition to it.
What is here is the half that carries most of the safety: the required set is
built from the model, before rendering, and reconciled against the ledger after.
A gate that counts only what was drawn can never notice something that was
never drawn at all, and that is the failure the clause is written against.

**The three structural records are the reason this is worth building at all.**
§16b:

    A count-based gate alone cannot protect a lane whose content set is empty,
    because a required count of zero is trivially satisfied by rendering
    nothing; the structural record makes the lane itself the object being
    counted, so a mandatory lane can never disappear by arithmetic.

Measured before this landed: neither mandatory lane had a drawn object of its
own. The Top Site Context Row and the Bottom Utility Row existed only as their
children, so a facility resolving no utility elements would have drawn no
utility row, and nothing in twenty-nine gates could have said so -- while §16
holds that neither row "may be reduced, clipped or dropped because of canvas
pressure; the canvas grows instead". The lane backings are drawn now, and the
manifest counts the lane rather than its contents.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field

from pharma_layout.model.enums import SiteSlot
from pharma_layout.model.fdm import FacilityDataModel

__all__ = ["STRUCTURAL", "Manifest", "ManifestRecord", "manifest_for"]

#: The three records §16b calls "structural and unconditional": written on every
#: run "irrespective of how many children they resolve, and each is asserted
#: present at every reconciliation".
STRUCTURAL: tuple[str, ...] = ("site_context_lane", "utility_lane", "legend_container")


@dataclass(frozen=True, slots=True)
class ManifestRecord:
    """One category the drawing owes, with the identities it owes it for.

    ``identities`` rather than a bare count, because §16b asks for "explicit
    records with identities and required counts" and the two catch different
    things: a count catches an omission, an identity catches a substitution.
    Forty-nine bodies drawn for forty-nine units satisfies a count even when
    two of them are the same machine drawn twice and one is missing.
    """

    category: str
    role: str
    identities: tuple[str, ...]
    structural: bool = False

    @property
    def required(self) -> int:
        return 1 if self.structural else len(self.identities)


@dataclass(frozen=True, slots=True)
class Manifest:
    """Every record, built from the approved model before anything is drawn."""

    records: tuple[ManifestRecord, ...] = field(default_factory=tuple)

    def summary(self) -> dict[str, object]:
        """The manifest as an artifact, in the shape the run writes it."""
        return {
            "records": [
                {
                    "category": r.category,
                    "role": r.role,
                    "required": r.required,
                    "structural": r.structural,
                    "identities": list(r.identities),
                }
                for r in self.records
            ]
        }


def _ids(values: Iterable[str]) -> tuple[str, ...]:
    """Identities in a stable order, and never silently de-duplicated.

    Two rooms with one id is a defect in numbering, not something a manifest
    should absorb by counting the set instead of the list.
    """
    return tuple(sorted(values))


def manifest_for(model: FacilityDataModel) -> Manifest:
    """The Drawing Element Manifest for one approved model.

    Only the categories whose subjects exist. §16b enumerates transition
    two-door sets, material transfer interface graphics and retained
    residual-space polygons as well, and this build resolves none of those --
    a record demanding zero of something the model cannot express is a record
    that passes by construction and reads as coverage.
    """
    rooms = model.rooms
    records: list[ManifestRecord] = [
        ManifestRecord("room_card", "CARD_FILL", _ids(r.room_id for r in rooms)),
        ManifestRecord("room_dimension", "ROOM_DIM", _ids(r.room_id for r in rooms)),
        ManifestRecord(
            "corridor",
            "CORRIDOR_BAND",
            _ids(f"C{c.number}" for b in model.buildings for c in b.corridors),
        ),
        ManifestRecord(
            "room_door",
            "DOOR_OPENING",
            _ids(p.room_id for b in model.buildings for p in b.placements if p.door is not None),
        ),
        ManifestRecord(
            "equipment_footprint",
            "EQUIPMENT_BODY",
            _ids(f"{u.sid}#{u.ordinal}" for u in model.units),
        ),
        ManifestRecord(
            "equipment_identifier",
            "EQUIPMENT_BODY_ID",
            _ids(f"{u.sid}#{u.ordinal}" for u in model.units),
        ),
        ManifestRecord(
            "exterior_shutter",
            "SHUTTER",
            _ids(p.room_id for b in model.buildings for p in b.placements if p.shutter is not None),
        ),
        ManifestRecord(
            "site_context_element",
            "SITE_BOX",
            _ids(
                f"{e.slot}-{e.index}"
                for e in model.site
                if e.slot is SiteSlot.CONTEXT_STRIP
            ),
        ),
        ManifestRecord(
            "utility_element",
            "SITE_BOX",
            _ids(f"{e.slot}-{e.index}" for e in model.site if e.slot is SiteSlot.UTILITY_ROW),
        ),
    ]
    records.extend(_structural())
    return Manifest(tuple(records))


def _structural() -> Sequence[ManifestRecord]:
    """§16b's three unconditional records, in the order §16c composes them."""
    return (
        ManifestRecord("site_context_lane", "SITE_LANE", ("CONTEXT_STRIP",), structural=True),
        ManifestRecord("utility_lane", "SITE_LANE", ("UTILITY_ROW",), structural=True),
        ManifestRecord("legend_container", "LEGEND_BOX", ("legend",), structural=True),
    )
