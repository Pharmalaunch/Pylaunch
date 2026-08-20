"""Plant-level requirement identity for Step 2.

Step 2's output is a plant equipment register, not a drug register. That change
is carried entirely by the three things in this module: a per-row traceability
id, an option-independent requirement family, and a stable identity for that
family that does not move between Option tiers.

**Nothing here reads a column by position.** Every accessor takes the header
index the caller built, because §1 forbids fixed column letters and a matrix
with one extra column inserted would otherwise be silently misread.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Final

__all__ = [
    "ANCHOR_COLUMNS",
    "FAMILY_COLUMNS",
    "GMP_FIELDS",
    "FamilyKey",
    "GmpSignature",
    "Grouping",
    "Requirement",
    "assign_identity",
    "equipment_base",
    "family_index",
    "family_key",
    "gmp_signature",
    "group_families",
    "grouping_counts",
    "source_record_ids",
    "tier_bases",
]

#: The hard-GMP architecture §3 groups on, restricted to what is tier-invariant.
#:
#: Measured across every drug-operation triple in the tracked portfolio: these
#: ten are identical in all three Options, and `Validation Requirement`,
#: `Automation Level`, `PLC Required` and `SCADA Compatible` are not. The four
#: excluded ones are still carried into Tab 1 as columns -- they describe the
#: configuration, which is what Option means -- but a key containing any of them
#: could not keep ER-0007 stable across Options, which §4 requires.
GMP_FIELDS: Final = (
    "Contact Product? (Yes/No)",
    "Material of Construction",
    "CIP Required",
    "SIP Required",
    "Cleaning Method",
    "Cleanroom Grade",
    "Differential Pressure Requirement",
    "Environmental Monitoring Requirement",
    "Utility Requirements",
    "HVAC Classification",
)


def _text(cell: object) -> str:
    """A cell as trimmed text. `None` is empty, never the string 'None'."""
    return "" if cell is None else str(cell).strip()


def _fold(value: object) -> str:
    """§1's comparison normalisation: trim, collapse runs, case-fold."""
    return " ".join(_text(value).split()).casefold()


@dataclass(frozen=True, slots=True)
class GmpSignature:
    """The part of a requirement that decides whether two rows may share a machine."""

    contact_product: str
    material: str
    cip_required: str
    sip_required: str
    cleaning_method: str
    cleanroom_grade: str
    containment: str
    environmental_monitoring: str
    utilities: str
    hvac: str


def gmp_signature(
    row: tuple[object, ...],
    index: Mapping[str, int],
    *,
    sip: str | None = None,
) -> GmpSignature:
    """One row's tier-invariant GMP architecture, folded for comparison.

    ``sip`` overrides the source cell where §6.1's normalisation has decided the
    plant requirement differs from the product-level record. The key must group
    on the normalised value, or a corrected autoclave lands in a different
    family from an identical one that needed no correction.
    """
    read = [_fold(row[index[name]]) for name in GMP_FIELDS]
    if sip is not None:
        read[GMP_FIELDS.index("SIP Required")] = _fold(sip)
    return GmpSignature(*read)


def source_record_ids(rows: Sequence[tuple[object, ...]]) -> tuple[str, ...]:
    """§1's `SR-000001…`, one per row, in source order.

    Six digits rather than the minimum: an id that changes width partway down a
    portfolio sorts wrongly as text, and §0 puts the ceiling at 300+ products
    rather than at a number this can be fitted to.

    A counter is right here and wrong as durable identity -- inserting a row
    renumbers every row below it. :mod:`pharma_layout.model.lineid` is what
    survives an edit; this is what cites a position within one workbook.
    """
    return tuple(f"SR-{n:06d}" for n in range(1, len(rows) + 1))


def equipment_base(row: tuple[object, ...], index: Mapping[str, int]) -> str:
    """`Equipment Name` with the tier prefix removed, display text preserved.

    §3 asks for the "normalized base Equipment Name ... excluding purely
    commercial/automation tier wording". Measured, Step 1 writes
    ``"{Automation Level} {Category} for {Operation}"`` -- so the wording to
    exclude is the Automation Level cell, and removing it is exact rather than a
    guess at which adjectives are commercial.

    A name that does not start with the prefix is returned unchanged. A supplied
    matrix need not follow Step 1's convention, and stripping a prefix that is
    not there would take real words off the front of the name. The match is
    whole-word: a level that is only a prefix of the name's first word --
    "Manual" against "Manually Operated ..." -- is not the tier wording and
    must not be stripped, or real letters come off a real machine's name.
    """
    return _without_level(
        _text(row[index["Equipment Name"]]), _text(row[index["Automation Level"]])
    )


def _without_level(name: str, level: str) -> str:
    """``name`` with ``level`` removed from its front, on a word boundary.

    Split out of :func:`equipment_base` so :func:`tier_bases` can apply the same
    rule to a name it derived rather than read. The two must not disagree: a
    derived base and a convention-stripped one that differ by a tier prefix are
    two families where there is one requirement.
    """
    name = " ".join(name.split())
    level = " ".join(level.split())
    if level and name.casefold().startswith(level.casefold()):
        rest = name[len(level):]
        if not rest or rest[0].isspace():
            name = rest
    return " ".join(name.split())


#: What a tier cannot change. Step 1 emits one row per tier for each of these
#: triples, so rows sharing one differ *only* by Option -- which is what makes
#: whatever varies inside it the tier wording, and whatever is common the base.
ANCHOR_COLUMNS: Final = ("Drug Name", "Manufacturing Operation", "Process Sequence Number")

#: Two names are the fewest that can show what varies between them. One name has
#: no Option axis to compare along and keeps its wording whole.
_COMPARABLE: Final = 2


def _shared_words(names: Sequence[str]) -> str:
    """The longer of the two runs of words every tier's name shares.

    Whole words, never characters. A character-level comparison of three names
    ending "executive", "execution" and "executed" keeps "execut", and a
    requirement family named "Racking - execut" is not a name anybody can check
    against a quotation.

    **The head and the tail are both measured, and only the longer is kept.**
    Keeping both splices two disjoint fragments into a name the document never
    contained: three tiers of "Vial filling line with isolator - {high-throughput
    automatic, mid-throughput automatic, compact lower-throughput} execution"
    share six words at the front and "execution" at the back, and joining those
    gives "Vial filling line with isolator - execution", which reads as a machine
    and is not one. The tier clause runs to the end of the name, so the front is
    the requirement. Taking the longer run keeps the front here and the back
    where Step 1 §5.4 Rule 4 puts the tier first -- one rule for both
    conventions rather than two meeting at a seam.

    What survives is stripped of a separator the removed clause hung from:
    "Cartoner, tamper-evident -" reads as unfinished.
    """
    if not names:
        return ""
    if len(names) < _COMPARABLE:
        return " ".join(names[0].split())
    spellings = [name.split() for name in (" ".join(n.split()) for n in names)]
    shortest = min(len(words) for words in spellings)
    head = 0
    while head < shortest and len({words[head].casefold() for words in spellings}) == 1:
        head += 1
    tail = 0
    while tail < shortest - head and len({words[-1 - tail].casefold() for words in spellings}) == 1:
        tail += 1
    first = spellings[0]
    kept = first[:head] if head >= tail else first[len(first) - tail :]
    return " ".join(kept).strip(" -,;:").strip()


def tier_bases(
    rows: Sequence[tuple[object, ...]], index: Mapping[str, int]
) -> dict[int, str]:
    """Every row's `Equipment Name` with its Option-tier wording removed.

    Keyed by row position, so the caller keeps holding the rows -- the same
    reason :func:`group_families` returns positions.

    **Derived, not looked up.** §3 asks for the base name "excluding purely
    commercial/automation tier wording", and :func:`equipment_base` finds that
    wording where Step 1 §5.4 Rule 4 puts it: as the Automation Level, spelled
    as a prefix. A *supplied* matrix need not follow that convention, and the
    tracked reference EM1 does not -- it puts the tier in a trailing clause
    ("... - high-throughput automatic execution") while its Automation Level
    cell reads something else entirely. Measured on that file, the prefix rule
    leaves 195 rows in 186 families, not one of which survives its Option tier;
    §4's stable identity does not hold at all, and every downstream join on
    `Equipment Requirement ID` is joining on a number that moves.

    So the wording is identified by what it does rather than by how it is
    spelled. Rows sharing :data:`ANCHOR_COLUMNS` describe one drug's one
    operation under the three tiers, so the tier is the only axis along which
    they may differ: what they all share is the requirement, what varies is the
    tier. An anchor holding a single row has no such axis and keeps its name
    whole -- a one-tier matrix must not be silently renamed.
    """
    anchored: dict[tuple[str, ...], list[int]] = {}
    for position, row in enumerate(rows):
        key = tuple(_fold(row[index[name]]) for name in ANCHOR_COLUMNS)
        anchored.setdefault(key, []).append(position)
    derived: dict[int, str] = {}
    for members in anchored.values():
        names = [_text(rows[p][index["Equipment Name"]]) for p in members]
        # Both rules, in order, rather than one or the other. The Option axis is
        # the better evidence and runs first; Step 1 §5.4 Rule 4's prefix is then
        # stripped from whatever survives.
        #
        # Composing them is not tidiness. Choosing between them made the base
        # depend on how many rows an anchor happened to hold: an anchor of one,
        # or one whose names already agree, kept a tier prefix that a
        # three-tier anchor had removed -- so two rows with the *same*
        # equipment name landed in different families. Applying the convention
        # to the derived name costs nothing where it does not match, which is
        # every supplied matrix that spells its tier some other way.
        base = _without_level(
            _shared_words(names), _text(rows[members[0]][index["Automation Level"]])
        )
        for position in members:
            derived[position] = base
    return derived


@dataclass(frozen=True, slots=True)
class FamilyKey:
    """What makes two source rows one plant equipment requirement.

    **There is no technology term.** §3 asks for "intended process technology",
    but EM1 has no such column and both candidates fail: `Dosage Form` is product
    identity, which the same section forbids as a grouping key, and
    `Detailed Process Description` is prose that varies with wording. Measured,
    a key carrying Dosage Form produced 49 families with none shared between the
    two drugs -- the exact outcome the plant view exists to avoid. Category, base
    name, function and the GMP signature already express the equipment's
    technology, and are what §3's shareability rules actually test.
    """

    category: str
    equipment_base: str
    function: str
    gmp: GmpSignature


def family_key(
    row: tuple[object, ...],
    index: Mapping[str, int],
    *,
    sip: str | None = None,
    base: str | None = None,
) -> FamilyKey:
    """The option-independent family this row belongs to.

    ``base`` overrides the name :func:`equipment_base` would read, where
    :func:`tier_bases` has derived the tier-invariant part from the data
    instead of from Step 1's naming convention. The key must group on the
    derived value, or a matrix spelling its tier in a trailing clause gets one
    family per Option -- which is no identity at all.
    """
    return FamilyKey(
        category=_fold(row[index["Equipment Category"]]),
        equipment_base=_fold(equipment_base(row, index) if base is None else base),
        function=_fold(row[index["Equipment Function"]]),
        gmp=gmp_signature(row, index, sip=sip),
    )


def group_families(
    rows: Sequence[tuple[object, ...]],
    index: Mapping[str, int],
    *,
    sip_by_position: Mapping[int, str] | None = None,
    base_by_position: Mapping[int, str] | None = None,
) -> dict[FamilyKey, list[int]]:
    """Row positions by family, each list in source order.

    Positions rather than rows: the caller holds the rows already, and handing
    back copies would make it possible for two readers to disagree about which
    object a Source Record ID names.

    ``sip_by_position`` carries §6.1's plant-level SIP normalisation in, keyed
    by row position: an autoclave runs a sterilisation cycle but is not
    sterilised-in-place, so §6.1 corrects it after the row is read. The family
    key must group on that normalised value, or a corrected autoclave lands in
    a different family from an identical one whose source cell needed no
    correction. The rules that decide the correction belong to a later task
    that owns the plant-level view, so the mapping arrives from outside rather
    than being computed here. A position missing from the mapping, or a `None`
    mapping, leaves the source cell standing.
    """
    families: dict[FamilyKey, list[int]] = {}
    for position, row in enumerate(rows):
        sip = None if sip_by_position is None else sip_by_position.get(position)
        base = None if base_by_position is None else base_by_position.get(position)
        families.setdefault(family_key(row, index, sip=sip, base=base), []).append(position)
    return families


@dataclass(frozen=True, slots=True)
class Requirement:
    """One plant equipment requirement, with the identity §4 keeps stable."""

    sequence: int
    rid: str
    key: FamilyKey
    positions: tuple[int, ...]


def _sequence_of(row: tuple[object, ...], index: Mapping[str, int]) -> int:
    """The row's process step, or 0 where it does not state one."""
    text = _text(row[index["Process Sequence Number"]])
    return int(text) if text.isdigit() else 0


def assign_identity(
    rows: Sequence[tuple[object, ...]],
    index: Mapping[str, int],
    *,
    sip_by_position: Mapping[int, str] | None = None,
    base_by_position: Mapping[int, str] | None = None,
) -> tuple[Requirement, ...]:
    """§4's Sequence Number and `ER-NNNN`, assigned after families are settled.

    The order is §4's -- minimum source process sequence, then stage, process,
    category, function -- with the family key appended.

    **The appended key is not decoration.** §4's five fields are not a total
    order: two families can tie on all of them and differ only in, say, material
    of construction. Ties broken by dictionary order would renumber between runs,
    and an Equipment Requirement ID that moves is worse than no identity at all,
    because everything downstream joins on it and nothing would report the swap.

    ``sip_by_position`` is forwarded to :func:`group_families` untouched. §6.1's
    plant-level SIP normalisation must reach the family key, and the caller that
    holds those rules is a later task that owns the plant-level view -- so the
    normalised value arrives from outside rather than being computed here.
    """
    families = group_families(
        rows, index, sip_by_position=sip_by_position, base_by_position=base_by_position
    )

    def order(item: tuple[FamilyKey, list[int]]) -> tuple[object, ...]:
        key, positions = item
        head = rows[positions[0]]
        return (
            min(_sequence_of(rows[p], index) for p in positions),
            _fold(head[index["Manufacturing Stage"]]),
            _fold(head[index["Manufacturing Operation"]]),
            key.category,
            key.function,
            repr(key),
        )

    return tuple(
        Requirement(sequence=n, rid=f"ER-{n:04d}", key=key, positions=tuple(positions))
        for n, (key, positions) in enumerate(sorted(families.items(), key=order), 1)
    )


#: Every header the family key and its ordering read, and therefore everything
#: a caller must be able to resolve before it can group at all.
#:
#: :func:`~pharma_layout.matrix.combine.combine` does not require all of these
#: -- a supplied matrix carrying §4's five key columns but no
#: `Equipment Function` collapses its rows perfectly well -- so a caller that
#: wants families has to check rather than assume.
FAMILY_COLUMNS: Final = (
    "Option (1/2/3)",
    "Manufacturing Stage",
    "Manufacturing Operation",
    "Process Sequence Number",
    "Equipment Category",
    "Equipment Name",
    "Equipment Function",
    "Automation Level",
    *GMP_FIELDS,
)


def family_index(columns: Sequence[str]) -> dict[str, int] | None:
    """Positions for :data:`FAMILY_COLUMNS`, or `None` if one is missing.

    `None` rather than a partial mapping: a caller handed fifteen of the
    sixteen cannot group, and the only thing worse than saying so is a
    `KeyError` from three frames down.

    Matching drops trailing punctuation for the reason
    :func:`~pharma_layout.matrix.combine._header_key` documents at length -- a
    real supplied matrix carries ``Equipment Model Name,`` -- since a column
    that is normalisation-equal is the column, and refusing it here would
    report a portfolio ungroupable over a comma.
    """
    resolved: dict[str, int] = {}
    for name in FAMILY_COLUMNS:
        wanted = _header(name)
        at = next((p for p, header in enumerate(columns) if _header(header) == wanted), None)
        if at is None:
            return None
        resolved[name] = at
    return resolved


def _header(text: str) -> str:
    """A header reduced to what identifies it: trailing punctuation off, folded."""
    return str(text).strip().rstrip(",;:.").strip().casefold()


@dataclass(frozen=True, slots=True)
class Grouping:
    """§9's four grouping counts, as one answer.

    **`shared` counts sharing within an Option, not across Options.** Every
    family spans all three tiers -- that is what §4's stable identity means --
    so a count reading "more than one source row" as shared would report every
    requirement shared and none dedicated, on the very portfolio where
    :mod:`pharma_layout.matrix.plant` writes "Dedicated." over two thirds of
    the rows. One machine serving several source records *under one Option* is
    what sharing costs and saves, and it is what a purchase decision is made
    under.

    ``configurations`` is §9's "per-Option configurations": one per requirement
    per Option it appears under, which is precisely the row
    :func:`~pharma_layout.matrix.plant.plant_rows` emits. Counting it here
    rather than off Tab 1 keeps it a fact about the grouping, true of the
    workbook whatever Tab 1 currently shows.
    """

    source_rows: int
    families: int
    configurations: int
    shared: int
    dedicated: int


def grouping_counts(
    rows: Sequence[tuple[object, ...]],
    index: Mapping[str, int],
    *,
    sip_by_position: Mapping[int, str] | None = None,
) -> Grouping:
    """§9 -- what the grouping did, counted off the grouping itself.

    Off :func:`assign_identity` rather than off a second rule spelled here, so
    the Summary Tab cannot disagree with the register it describes.
    """
    requirements = assign_identity(rows, index, sip_by_position=sip_by_position)
    option_at = index["Option (1/2/3)"]
    configurations = 0
    shared = 0
    for requirement in requirements:
        per_option: dict[str, int] = {}
        for position in requirement.positions:
            option = _fold(rows[position][option_at])
            per_option[option] = per_option.get(option, 0) + 1
        configurations += len(per_option)
        if any(members > 1 for members in per_option.values()):
            shared += 1
    return Grouping(
        source_rows=len(rows),
        families=len(requirements),
        configurations=configurations,
        shared=shared,
        dedicated=len(requirements) - shared,
    )
