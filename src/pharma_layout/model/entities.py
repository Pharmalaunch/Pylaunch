"""The canonical Facility Data Model's entities.

Every type here is a frozen, slotted dataclass holding only scalars and tuples.
That is not stylistic. The determinism contract requires identical output from
identical input, and the commonest way to break it is an unordered collection
whose iteration order leaks into a register or a coordinate. A model that
*cannot hold* a ``dict`` or ``set`` closes that hole structurally rather than by
review, and ``tests/test_static_guards.py`` walks the field annotations to prove
it stayed closed.

Frozen dataclasses over pydantic: ingest has already validated and normalised
everything by the time a model object exists, so runtime coercion would be dead
weight and one more place representations could shift between library versions.
``dataclasses.replace`` is also exactly the idiom the derive stages need, since
each returns a new model rather than mutating one.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Final

from pharma_layout.model.dim import Dim
from pharma_layout.model.engineering import EMPTY_DETAIL, EngineeringDetail
from pharma_layout.model.enums import (
    Confidence,
    Edge,
    FlowKind,
    PressureRegime,
    RoomKind,
    RouteKind,
    SiteSlot,
    SizingMethod,
    Zone,
    ZoneClass,
)
from pharma_layout.model.geometry import Point, Polyline, Rect
from pharma_layout.model.trace import RuleTrace
from pharma_layout.model.units import Metres

__all__ = [
    "DEDICATION_SEPARATOR",
    "Building",
    "Corridor",
    "Door",
    "Equipment",
    "EquipmentPlacement",
    "FlowLeg",
    "Placement",
    "ProvenanceNote",
    "Room",
    "RoomKey",
    "RoomRow",
    "SharingDecision",
    "SheetPlan",
    "Shutter",
    "SiteElement",
    "SourceRecord",
    "VehicleRoute",
    "ZoneRun",
]


#: A vertical figure not yet resolved. Frozen dataclasses may not build their
#: own defaults, and a module constant is the right home anyway: zero is not a
#: height any room has, so a card printing it would be visibly wrong rather than
#: plausibly wrong, which is the failure mode worth engineering against.
_UNSET_HEIGHT: Final = Metres(Decimal("0"))


@dataclass(frozen=True, slots=True)
class SourceRecord:
    """One normalised row of the Equipment Matrix.

    ``sid`` is assigned at ingest in workbook row order and is stable for
    unchanged input content. Every downstream value traces back to one or more
    of these, which is what makes Appendix E auditable.
    """

    sid: str
    row_index: int
    drug: str
    ingredient: str | None
    option: str | None
    stage: str
    operation: str
    process_seq: int
    equipment_category: str
    equipment_name: str
    equipment_model: str | None
    equipment_function: str | None
    qty: int
    qty_confidence: Confidence
    utilities: tuple[str, ...]
    cleanroom_grade_raw: str | None
    hvac_classification_raw: str | None
    differential_pressure_raw: str | None
    compatibility_raw: str | None = None
    #: The footprint as the sheet states it, unparsed -- ``"2.0 x 1.5 m"``.
    #: Optional because no supplied matrix carried it: the table of footprints
    #: by category exists only because this column did not. Where a row does
    #: state one, it is the authority, and the room stops being sized from an
    #: engineering estimate of a machine nobody measured.
    equipment_footprint_raw: str | None = None
    #: The rest of the matrix row -- the columns Step 6 reads and the facility
    #: stage never needed. ``None`` on a record built before this block existed, which
    #: :attr:`detail` turns into an all-absent block so no caller branches on it.
    engineering: EngineeringDetail | None = None

    @property
    def detail(self) -> EngineeringDetail:
        """The engineering columns, absent ones included."""
        return self.engineering if self.engineering is not None else EMPTY_DETAIL

    @property
    def display_equipment(self) -> str:
        """Model and name joined, as the card's detail block shows them.

        Where the model is genuinely absent the name stands alone -- never an
        invented model value.
        """
        model = (self.equipment_model or "").strip()
        return f"{model} {self.equipment_name}".strip() if model else self.equipment_name


#: What joins the products a dedicated room serves inside its key. Derive
#: composes the key and the card reads it back to count the group, so the two
#: have to agree -- and derive may not import from layout, the stage order
#: being forward-only. It is therefore stated once here, beside the key itself,
#: which is the earliest module both already depend on.
DEDICATION_SEPARATOR: Final = "+"


@dataclass(frozen=True, slots=True, order=True)
class RoomKey:
    """The room derivation key: normalised *function* plus grade.

    It held the normalised operation until §8b was read properly. §8b makes
    function the criterion for whether two operations share a room -- "their
    operation and equipment function, Room Background Classification,
    containment and segregation requirements ... allow sharing" -- and keying on
    the operation *sentence* made four rooms out of four ways of spelling
    stopper washing. See `derive/rooms.py` for where the function comes from.

    ``dedication_token`` is empty for a shared room and carries the product name
    when the sharing policy splits one room per product. Including it in the
    key -- and in the sort order -- is what lands the two dedicated copies of a
    function in adjacent positions rather than scattered across the sheet.
    """

    function: str
    grade: str
    dedication_token: str = ""

    def render(self) -> str:
        base = f"{self.function}|{self.grade}"
        return f"{base}|{self.dedication_token}" if self.dedication_token else base


@dataclass(frozen=True, slots=True)
class CriterionResult:
    """One sharing criterion evaluated for one pair of products."""

    criterion_id: str
    drug_a: str
    drug_b: str
    shared: bool
    source: str
    rule_id: str
    rationale: str


@dataclass(frozen=True, slots=True)
class SharingDecision:
    """Whether a multi-product room is shared, and which criterion decided.

    Carrying the criteria rather than just the verdict is what turns "why 51
    rooms and not 39?" from a mystery into a register row.

    ``results`` holds **one representative per criterion**, not one per pair --
    the failing pair where a criterion failed, otherwise any pair, since they
    all agree. Every pair is still evaluated to reach the verdict;
    ``pairs_evaluated`` records how many. Two hundred products make 19,900
    pairs and 119,400 per-pair records, which no reviewer can read and which
    turn any walk over the register into a quadratic scan.
    """

    shared: bool
    confidence: Confidence
    results: tuple[CriterionResult, ...]
    rationale: str
    pairs_evaluated: int = 1

    @property
    def deciding_criterion(self) -> str | None:
        """The first criterion that forced dedication, if any."""
        return next((r.criterion_id for r in self.results if not r.shared), None)


@dataclass(frozen=True, slots=True)
class PressureResolution:
    """A room's pressure regime and where it came from.

    ``regime is None`` means no sourced value -- distinct from ``AMBIENT_NA``,
    which is a positive statement that none applies. The completeness gate acts
    on the first and not the second, which is the difference between flagging a
    genuine gap and flagging a third of the rows in a well-formed workbook.
    """

    regime: PressureRegime | None
    source_sid: str | None
    raw: str | None
    trace: RuleTrace

    @property
    def is_sourced(self) -> bool:
        return self.regime is not None


@dataclass(frozen=True, slots=True)
class IconAssignment:
    """One watermark pictogram, one per equipment item."""

    sid: str
    category: str
    recipe_id: str
    colour: str
    trace: RuleTrace


@dataclass(frozen=True, slots=True)
class Equipment:
    """An Equipment Register row: one item in one room."""

    sid: str
    room_id: str
    name: str
    model: str | None
    category: str
    qty: int
    qty_confidence: Confidence
    dims: Dim
    dims_confidence: Confidence
    footprint_rule_id: str
    drug: str
    #: Every source row this machine answers, lead row first in `sid`. §8b
    #: installs one machine where several rows describe the same requirement,
    #: and a machine answering four rows while naming one would break the link
    #: the register exists to carry.
    sids: tuple[str, ...] = ()
    #: Every product this machine serves, lead product first in `drug`. A
    #: reconciled machine answers rows from more than one, and `machine.drugs`
    #: is built from these rather than from the single lead value.
    drugs: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class EquipmentPlacement:
    """Where one physical unit stands inside its room, in metres.

    §16a's second invariant is the position identity -- "the drawn origin of
    every equipment group equals its approved plan coordinates carried through
    the same transform" -- and `Equipment` carried a footprint and no
    coordinates, so there was nothing for a drawn origin to equal.

    **These coordinates are derived and not approved.** No input to this
    pipeline states an equipment layout: §8e produces one as a by-product of its
    contraction search, and that engine is not built here. What produced these
    is a deterministic packing rule over true bodies, which is why `confidence`
    is ASSUMED on every one of them and why they reach the Assumptions Appendix.
    The identity is still worth checking against them -- it catches a renderer
    that disagrees with the model, which is the failure it was written for -- but
    it must not be read as agreement with an engineer.

    ``origin_length`` and ``origin_width`` are measured from the room's own
    origin along the room's own axes, so they survive the room being moved,
    re-rowed or drawn on another sheet.

    **There is deliberately no size here.** The footprint is `Equipment.dims`
    and nowhere else, so no packer can quietly reduce a machine to make it fit.
    §16a: a body that does not fit its room is an engineering sizing defect and
    "is never resolved by scaling, cropping, moving or omitting".

    ``rotated`` is the ninety-degree case §16a names: the equipment axes
    exchanged, the room axes unchanged.
    """

    sid: str
    room_id: str
    ordinal: int
    origin_length: Metres
    origin_width: Metres
    rotated: bool
    confidence: Confidence = Confidence.ASSUMED


@dataclass(frozen=True, slots=True)
class ProvenanceNote:
    """An assumption, derivation or open item raised during a run.

    ``subjects`` names the rooms or records it applies to, so an appendix entry
    points at something rather than describing a category of problem.
    """

    tag: Confidence
    spec_ref: str
    text: str
    subjects: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class Room:
    """A derived room: the central entity of the model."""

    room_id: str
    key: RoomKey
    name: str
    zone: Zone
    zone_class: ZoneClass
    background_class: ZoneClass | None
    kind: RoomKind
    drugs: tuple[str, ...]
    sharing: SharingDecision | None
    records: tuple[SourceRecord, ...]
    dims: Dim
    dims_confidence: Confidence
    #: How `dims` was arrived at. §16e(e) puts a marker on the card wherever
    #: this is not EQUIPMENT, because the methods are not equally trustworthy
    #: and the number alone does not say which one produced it.
    sizing_method: SizingMethod
    pressure: PressureResolution
    icons: tuple[IconAssignment, ...]
    confidence: Confidence
    traces: tuple[RuleTrace, ...]
    lead_process_seq: int | None = None
    containment: bool = False
    boundary: tuple[ZoneClass, ZoneClass] | None = None
    serves: tuple[str, ...] = ()
    provenance: tuple[ProvenanceNote, ...] = ()
    #: Whether this room holds a machine that cannot reach it along the corridor
    #: serving it. Sizing the door correctly does not put the machine in the
    #: room: a narrowest face wider than the corridor cannot travel there
    #: however wide the door is, and the answer is an exterior access opening
    #: rather than a bigger door.
    delivery_blocked: bool = False
    #: §16e(f)'s vertical data. Clear floor-to-ceiling height, and the plenum
    #: and distribution depth above it. Both stated by §18 and resolved in
    #: `derive/heights.py`; slab-to-slab is those two plus the structural zone,
    #: which stays in config rather than here because it is one constant for the
    #: whole building and not a property of any room.
    clear_height: Metres = _UNSET_HEIGHT
    technical_zone: Metres = _UNSET_HEIGHT
    #: The corridor-facing door, width x height, sized from the room's equipment
    #: ingress by :class:`~pharma_layout.derive.doors.DoorSizer`. ``None`` until
    #: the derive step attaches it, and on a model built before doors existed.
    door: Dim | None = None

    @property
    def has_equipment(self) -> bool:
        return bool(self.records)

    @property
    def is_quarantined(self) -> bool:
        """A CONFLICT room is withheld from the flow overlay and flagged.

        Per the spec, a conflict halts release of the affected room only -- not
        the package -- and is never resolved by silently preferring one source.
        """
        return self.confidence is Confidence.CONFLICT


@dataclass(frozen=True, slots=True)
class Door:
    """One opening between a room and the corridor serving its row."""

    room_id: str
    corridor: int | None
    peer_room_id: str | None
    edge: Edge
    hinge: Point
    leaf_end: Point
    arc_radius: Decimal


@dataclass(frozen=True, slots=True)
class Shutter:
    """An exterior roller shutter where a truck route meets a wall."""

    room_id: str
    elevation: Edge
    purpose: str
    glyph: Rect


@dataclass(frozen=True, slots=True)
class Placement:
    """Where one room sits on the sheet, physically and on the page.

    ``rect`` is the room: its approved dimensions through the one global
    transform of §16a, and nothing else. ``band`` is the device-space footprint
    reserved for it in the row, which is at least ``rect`` and is larger wherever
    the card's annotation needs more room than the room has.

    They share the edge the door opens onto, so a card that is shallower than its
    row leaves its slack at the back wall rather than between itself and the
    corridor serving it.
    """

    room_id: str
    rect: Rect
    row: int
    col: int
    door: Door | None
    shutter: Shutter | None = None
    band: Rect | None = None

    @property
    def card(self) -> Rect:
        """The footprint a card may draw into. ``rect`` unless a band was set."""
        return self.band if self.band is not None else self.rect


@dataclass(frozen=True, slots=True)
class Corridor:
    """One circulation band, and what the rooms doring onto it make of it.

    ``serves`` holds the zone ordinals of those rooms in the order a reader
    walking the band from left to right meets them -- physical order, not
    process order, because the two differ exactly where a change room sits
    between two stages, and where the airlock falls is the thing worth seeing.

    ``flows_right`` says whether process sequence increases along that walk. It
    is ``None`` when the served rooms do not say -- a band serving one room, or
    rooms whose sequence numbers were never sourced -- and a band that does not
    know draws no arrow rather than a default one.
    """

    number: int
    role: str
    band: Rect
    serves: tuple[int, ...] = ()
    flows_right: bool | None = None


@dataclass(frozen=True, slots=True)
class RoomRow:
    number: int
    room_ids: tuple[str, ...]
    corridor: int
    door_edge: Edge


@dataclass(frozen=True, slots=True)
class SiteElement:
    slot: SiteSlot
    index: int
    name: str
    pictogram_id: str
    confidence: Confidence
    rect: Rect
    #: The second line under the element. Empty for a context element, which
    #: names itself; a Bottom Utility Row element carries how many rooms it
    #: serves and the most stringent grade among them, because §8m makes the
    #: row a statement about the facility's own demand rather than a list of
    #: plant somebody expects to see.
    caption: str = ""


@dataclass(frozen=True, slots=True)
class VehicleRoute:
    kind: RouteKind
    polyline: Polyline
    label: str
    endpoint_room_id: str


@dataclass(frozen=True, slots=True)
class FlowLeg:
    """One leg of the material or personnel trace.

    Discrete legs rather than a single polyline: the spec requires each to carry
    its own arrowhead and its own visible exit and entry points, so a reviewer
    can identify a leg's endpoints without tracing the whole route.
    """

    kind: FlowKind
    ordinal: int
    from_room_id: str
    to_room_id: str
    polyline: Polyline
    exit_point: Point
    entry_point: Point


@dataclass(frozen=True, slots=True)
class ZoneRun:
    """A stretch of same-zone rooms sitting side by side in one Room Row.

    The zone used to be printed on every card, which on this matrix put ``CORE
    ASEPTIC`` four times across one row -- four identical labels answering a
    question the reader asked once. A run states it once, over the cards it
    covers, and the span itself shows how far the zone reaches.

    ``ordinal`` is the zone's place in ``zones.sequence``, which is the declared
    process order. It is carried here rather than looked up at draw time because
    it is what the spine's colour is chosen from: the ramp advances with the
    process, so the one thing the sheet's colour did not encode -- where a room
    sits in the sequence -- becomes the thing a reader sees first. Zone Class
    colour still carries cleanliness grade; the two are deliberately different
    channels.

    Runs do not cross rows. A row is a horizontal band with its own corridor and
    its own door edge, and a header spanning two of them would bridge a corridor.
    """

    row: int
    zone: str
    ordinal: int
    room_ids: tuple[str, ...]
    band: Rect
    #: Whether this is the leftmost run in its row, and therefore the one that
    #: carries the row number. The tab lives on a run header rather than in a
    #: margin spine because the left gutter is not free: the inbound truck
    #: route has to cross it to reach Material Reception's shutter, so a
    #: full-height spine would run through the route on the rows where the two
    #: meet, and skipping those rows silently is worse than not having it.
    leads_row: bool = False


@dataclass(frozen=True, slots=True)
class Building:
    building_id: str
    seq: int
    envelope: Rect
    rows: tuple[RoomRow, ...]
    corridors: tuple[Corridor, ...]
    placements: tuple[Placement, ...]
    zone_runs: tuple[ZoneRun, ...] = ()


@dataclass(frozen=True, slots=True)
class SheetPlan:
    sheet_id: str
    index: int
    kind: str
    building_id: str | None
    room_ids: tuple[str, ...]
    #: Which §16n reviewability view this sheet is, on a panel sheet. Empty on
    #: every other kind.
    panel_code: str = ""


@dataclass(frozen=True, slots=True)
class RoleTags:
    """Rooms the vehicle routes connect to.

    Detected from operation text every run. The spec forbids ever hardcoding a
    room id as a route endpoint, and ``None`` here means no route is drawn and a
    gap is recorded -- never a guessed room.
    """

    material_reception: str | None = None
    terminus: str | None = None
    internal_dispatch: str | None = None
