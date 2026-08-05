"""Generic attribute derivation (Step 1 §5.4, Rules 1-8).

Every column of the matrix that is not read from the drugs list is produced
here, from an operation's *structural* properties -- its manufacturing stage,
whether product touches the equipment, whether the archetype is aseptic. Never
from the operation's name as a special case, and never from which drug it
belongs to.

That constraint is what makes the rules survive an unfamiliar input. An
operation this build has never seen still has a stage and a contact answer, so
Rules 1 to 8 still fire and still produce a defensible row. A table of
hand-authored attributes per named operation would return blanks instead, and at
two hundred drugs nobody would notice which rows went empty.

Rule 8's regulatory citation is one shared constant on every row, so the string
exists once rather than being re-typed per operation where a variant would
eventually creep in.
"""

from __future__ import annotations

import re
from typing import Final

from pharma_layout.matrix.operations import Archetype, Operation

__all__ = ["Attributes", "derive", "validation_requirement"]

#: Rule 1 -- stages whose equipment is in the product path.
#:
#: Sampling and Dispensing are here although Rule 1's own two lists name
#: neither: its Yes-list stops at Closure and its No-list jumps from Quarantine
#: to Inspection. The gap has to be filled one way or the other, and both
#: operations plainly handle open API -- dispensing weighs it out, sampling
#: opens the container to take it. Reading them as non-contact put them in a
#: Grade D corridor instead of an aseptic booth, which the reference workbook
#: caught.
_CONTACT_STAGES: Final = frozenset({
    "Preparation", "Filtration", "Intermediate Holding", "Transfer",
    "Primary Process Step", "Closure", "Sampling", "Dispensing",
})
#: Rule 1 -- stages that never contact product, whatever the archetype.
_NON_CONTACT_STAGES: Final = frozenset({
    "Raw Material Receipt", "Quarantine",
    "Inspection/Testing", "Primary Packaging", "Secondary Packaging",
    "Finished Goods Quarantine/Release/Storage",
})
#: Rule 1 -- component preparation touches the container, not the product.
_COMPONENT_STAGE: Final = "Primary Container Preparation"

#: Rule 2 -- archetypes whose contact operations run in an aseptic core.
_ASEPTIC: Final = frozenset({
    Archetype.POWDER_FILL, Archetype.LYOPHILISE, Archetype.OPHTHALMIC, Archetype.BIOLOGIC,
})
#: Rule 2 -- packaging and release run unclassified whatever the archetype.
#: Receipt and quarantine join them: they are warehouse operations on sealed
#: incoming material, and Rule 2 assigns a grade only to contact operations,
#: component preparation and packaging, so it is silent on these two.
_UNCLASSIFIED_STAGES: Final = frozenset({
    "Raw Material Receipt", "Quarantine",
    "Primary Packaging", "Secondary Packaging", "Finished Goods Quarantine/Release/Storage",
})
#: Grade wording, matched to the workbooks this build already reads so the
#: downstream grade resolver meets a string it has parsed before.
_UNCLASSIFIED: Final = "Unclassified / Controlled-Not-Classified (CNC)"
_UNCLASSIFIED_HVAC: Final = "CNC - Ventilated, no particulate classification"
_SUPPORT: Final = "Grade C/D (support area)"

#: Rule 3 -- equipment that is open to the room rather than a closed product
#: path. A booth or a weighing station handles product in free air, so it is
#: cleaned rather than steamed: Rule 3's "both Yes" applies to *closed*
#: contact equipment, and reading past that word put steam-in-place on a
#: balance.
_OPEN_EQUIPMENT: Final = ("booth", "station")

#: Rule 7 -- stages that carry critical process parameters, and so need process
#: validation on top of cleaning validation.
_CPP_STAGES: Final = frozenset({"Preparation", "Filtration", "Primary Process Step", "Closure"})

#: Rule 8 -- one citation string for every row in every run.
REGULATORY: Final = (
    "Sch M (2023) Part I Annex-1(Sterile) or Part I general sections (non-sterile); "
    "21 CFR 210/211; EU GMP Annex 1 (sterile) / Part I (non-sterile); "
    "WHO TRS 1044 Annex 2; PIC/S PE 009"
)

#: Rule 4 -- qualifiers stripped before the core noun is read. They describe how
#: an operation is run, not what machine runs it, so they never reach a category.
#: `partial` is deliberately absent: a partial stoppering unit is a different
#: machine from a full one, not the same machine run differently.
_QUALIFIERS: Final = re.compile(
    r"\b(?:aseptic|sterile|full|single-stage|non-aseptic|clean or aseptic|"
    r"wet or dry|as applicable(?: to formulation)?|if applicable|post-release|"
    r"pre-sterilization)\b",
    re.IGNORECASE,
)

#: Rule 4, first pass -- activities whose category is already a whole name. The
#: operation's remaining words qualify how it is done, not what runs it, so
#: prefixing them would invent a machine ("Raw Material Sampling Booth").
_WHOLE: Final[tuple[tuple[str, str], ...]] = (
    ("goods receipt", "Material Receipt & Verification System"),
    ("finished goods quarantine", "FG Quarantine Storage System"),
    ("quarantine storage", "Quarantine Storage System"),
    ("controlled storage", "Controlled Storage (Cold Room / Warehouse)"),
    ("qc release", "QC Release Documentation System"),
    ("quality/defect inspection", "Container Closure Integrity Tester"),
    ("container closure integrity testing", "CCIT System"),
    ("verification weighing", "Verification Weighing Station"),
    ("sampling", "Sampling Booth"),
    ("dispensing", "Dispensing Booth"),
    ("depyrogenation", "Depyrogenation Tunnel"),
    ("lyophilization", "Lyophilizer"),
    ("palletization", "Palletizer"),
    ("case packing", "Case Packer"),
    ("cartoning", "Cartoning Machine"),
    ("blistering", "Blistering Machine"),
    ("bottling", "Bottling Line"),
    ("labeling", "Labeling Line"),
    ("bulk hold", "Bulk Hold Vessel"),
    ("bulk transfer", "Bulk Transfer System"),
    ("compounding", "Compounding Vessel"),
    ("prefiltration", "Prefiltration Skid"),
    ("homogenization", "Homogenizer"),
    ("capping", "Capping / Crimping Machine"),
    ("crimping", "Capping / Crimping Machine"),
    ("granulation", "Granulator"),
    ("compression", "Compression Machine"),
    ("milling", "Mill / Micronizer"),
    ("sterilization", "Autoclave"),
    ("leak", "Leak & Dose Uniformity Tester"),
)

#: Rule 4, second pass -- activities that name a *kind* of machine, which the
#: operation's own head word then qualifies: powder filling, vial washing.
_KIND: Final[tuple[tuple[str, str], ...]] = (
    ("filtration", "Filtration Skid"),
    ("washing", "Washing Machine"),
    ("stoppering", "Stoppering Unit"),
    ("filling", "Filling Line"),
    ("transfer", "Transfer System"),
    ("blending", "Blending / Sizing Unit"),
    ("drying", "Dryer"),
    ("sealing", "Sealing Machine"),
)


class Attributes(dict[str, str]):
    """The derived columns for one operation, keyed by matrix column name."""


def _category(operation: Operation) -> tuple[str, str]:
    """Rule 4 -- the equipment category, and any note about how it was reached.

    The activity keyword decides the kind of machine; the qualifier-stripped
    head of the operation name qualifies it. An operation matching nothing gets
    a generic system and says so, rather than a blank column.
    """
    # A parenthetical sometimes qualifies the operation and sometimes names the
    # machine: "Partial Stoppering (Pre-Lyophilization)" is a stoppering unit,
    # but "Primary Pack (Cartoning)" is a cartoner. Reading the head first
    # settles both -- the bracket is only consulted when the head names nothing.
    stripped = _QUALIFIERS.sub("", operation.name).lower()
    head_only = re.sub(r"\s*\(.*?\)", "", stripped)
    for plain in (head_only, stripped):
        for activity, whole in _WHOLE:
            if activity in plain:
                return whole, ""
        for activity, kind in _KIND:
            if activity in plain:
                head = re.sub(r"[^a-z ]", " ", plain.split(activity)[0]).strip()
                return (f"{head.title()} {kind}" if head else kind), ""
    core = re.sub(r"\s*\(.*?\)", "", operation.name).strip()
    note = (
        f"Equipment Category: no activity keyword in '{operation.name}' matched the "
        "§5.4 Rule 4 table, so the operation's core noun was used with a generic "
        "'System' suffix. Rule 4 fell short here."
    )
    return f"{core} System", note


def _contact(operation: Operation) -> bool:
    """Rule 1 -- does product touch this equipment?"""
    if operation.stage in _NON_CONTACT_STAGES:
        return False
    if operation.stage == _COMPONENT_STAGE:
        return False
    return operation.stage in _CONTACT_STAGES


def _grade(operation: Operation, archetype: str, contact: bool) -> tuple[str, str]:
    """Rule 2 -- cleanroom grade and its HVAC classification."""
    if operation.stage in _UNCLASSIFIED_STAGES:
        return _UNCLASSIFIED, _UNCLASSIFIED_HVAC
    if operation.stage == _COMPONENT_STAGE and archetype in _ASEPTIC:
        return (
            "Grade C/D (infeed) cascading to Grade A (discharge)",
            "ISO 8/7 (infeed) cascading to ISO 5 (discharge)",
        )
    if contact and archetype in _ASEPTIC:
        return (
            "Grade A (local zone) with Grade B background",
            "ISO 5 (Grade A) within ISO 7 (Grade B) background",
        )
    if contact:
        return "Grade C", "ISO 8 (Grade C) at rest"
    return _SUPPORT, "ISO 8 (Grade D) support area"


def derive(operation: Operation, archetype: str, *, sterile: bool) -> tuple[Attributes, list[str]]:
    """Every §5.4-derived column for one operation, and any rule that fell short."""
    notes: list[str] = []
    category, category_note = _category(operation)
    if category_note:
        notes.append(category_note)

    contact = _contact(operation)
    grade, hvac = _grade(operation, archetype, contact)
    classified = not grade.startswith("Unclassified")

    closed = not category.lower().endswith(_OPEN_EQUIPMENT)
    cip = "Yes" if contact else "No"
    sip = "Yes" if contact and sterile and closed else "No"

    attributes = Attributes({
        "Equipment Category": category,
        "Contact Product? (Yes/No)": "Yes" if contact else "No",
        "CIP Required": cip,
        "SIP Required": sip,
        "Cleanroom Grade": grade,
        "HVAC Classification": hvac,
        "Differential Pressure Requirement": (
            "Positive, cascading from the highest-grade zone outward"
            if classified
            else "Not applicable (unclassified area)"
        ),
        "Environmental Monitoring Requirement": (
            "Viable + non-viable particle monitoring per EU GMP Annex 1 / USP <1116>"
            if classified
            else "Not required (unclassified area)"
        ),
        "Material of Construction": (
            "SS316L (product-contact surfaces)"
            if contact
            else "SS304 / GMP-coated MS (non-contact)"
        ),
        "IQ/OQ/PQ Required": "Required",
        "Cleaning Method": (
            "CIP followed by SIP (steam-in-place) per validated cycle"
            if sip == "Yes"
            else "CIP per validated cycle"
            if contact
            else "Manual/COP wipe-down per SOP (no product contact)"
        ),
        "Regulatory References": REGULATORY,
    })
    return attributes, notes


def validation_requirement(operation: Operation, *, contact: bool, plc: bool) -> str:
    """Rule 7 -- what has to be validated, for one operation at one tier.

    Three clauses, each additive: cleaning validation wherever product touches
    the equipment, process validation on top of that where the stage carries
    critical process parameters, and computer-system validation wherever the
    *tier* runs a PLC or SCADA. That last one is why this is not part of
    :func:`derive`: the same operation validates differently depending on which
    of §7's three tiers is fitted, so it can only be answered per row.
    """
    clauses: list[str] = []
    if contact:
        clauses.append("Cleaning Validation")
        if operation.stage in _CPP_STAGES:
            clauses.append("Process Validation (PPQ)")
    if plc:
        clauses.append("Computer System Validation (GAMP 5)")
    if not clauses:
        return "Qualification only (no product/process validation applicable)"
    return "; ".join(clauses)
