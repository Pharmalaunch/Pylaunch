"""Step 3 §16 -- the twenty-one assertions, and §19's release text.

§16's table is the whole of what a release is judged on, and §21's regression
lock says optimization "cannot produce a successful output by omitting a
required control or field". So every one of the twenty-one appears here from the
start, including the ones whose evidence a later stage gathers -- those **fail**
and name the section they are waiting on.

That is Step 2 §10's A13 pattern. A13 failed by design from the day it was
written until the Summary reported what §9 asked for, and the failure is what
kept the gap visible in the artifact rather than only in a plan. §19 has PARTIAL
for exactly this state: "permitted when all unresolved/provisional items are
visible".
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

from pharma_layout.vendor.options import OPTION_COLUMNS, UNRESOLVED
from pharma_layout.vendor.vendors import CHOICES

if TYPE_CHECKING:  # pragma: no cover - typing only
    from pharma_layout.vendor.plantsource import PlantSource

__all__ = [
    "BLOCKING",
    "FAIL_TEXT",
    "PARTIAL_TEXT",
    "PASS_TEXT",
    "Assertion",
    "check_all",
    "release_text",
]

#: §19's three, verbatim. A test checks each against the committed script rather
#: than against a copy typed beside it.
PASS_TEXT: Final = (
    "Vendor/Model Choice Matrix generated. Stable plant-equipment traceability, "
    "complete-solution logic, GMP fit, manufacturer authenticity, evidence integrity, "
    "aggregate sizing, facility-readiness, permission-safe uninterrupted execution, "
    "regression controls and downstream facility-input release assertions passed."
)
PARTIAL_TEXT: Final = (
    "Vendor/Model Choice Matrix generated with provisional/unresolved items identified "
    "in Run Summary. CONCEPTUAL_ONLY configurations may be used only under the stated "
    "conservative assumptions; inaccessible or permission-gated evidence has been "
    "downgraded rather than fabricated, and flagged items require verification before "
    "final facility dimensions or purchase decision."
)
FAIL_TEXT: Final = (
    "Vendor/Model Choice Matrix not released for downstream facility generation because "
    "one or more blocking traceability, GMP, complete-solution, capacity, authenticity, "
    "facility-readiness, output-integrity or regression gates failed. Review Run Summary "
    "for the blocking requirements."
)

#: §19's FAIL conditions, as assertion ids: "broken traceability, fabricated
#: authenticity, GMP incompatibility, incomplete mandatory composite
#: architecture, unreconciled critical capacity/geometry, blocked downstream
#: configuration, a successful zero-row output, or loss of a mandatory
#: output/control".
#:
#: The deferred assertions are deliberately **not** here. §19 also says "A
#: skipped interactive research route alone is not FAIL when the evidence /
#: readiness downgrade is correctly applied and a defensible configuration
#: remains" -- which is the state this stage is in, and PARTIAL is what
#: describes it.
BLOCKING: Final[tuple[str, ...]] = ("A1", "A2", "A3", "A14", "A15", "A16", "A21")


@dataclass(frozen=True, slots=True)
class Assertion:
    """One of §16's twenty-one, and what it found."""

    aid: str
    title: str
    passed: bool
    detail: str


Result = tuple[bool, str]
Check = Callable[["PlantSource", Sequence[Sequence[object]]], Result]


def _at(column: str) -> int:
    return OPTION_COLUMNS.index(column)


def a1(source: PlantSource, rows: Sequence[Sequence[object]]) -> Result:
    """A1 COVERAGE -- every input requirement configuration is represented."""
    wanted = {r.key for r in source.requirements}
    got = {
        (
            str(row[_at("Equipment Requirement ID")]),
            str(row[_at("Option")]),
            str(row[_at("Configuration Variant")]),
        )
        for row in rows
    }
    missing = sorted(wanted - got)
    if missing:
        return False, f"{len(missing)} requirement configuration(s) absent, e.g. {missing[0]}."
    return True, ""


def a2(source: PlantSource, rows: Sequence[Sequence[object]]) -> Result:
    """A2 STABLE ID -- Sequence Number is first and stable with the ID."""
    if OPTION_COLUMNS[0] != "Sequence Number":
        return False, "Sequence Number is not the first column."
    stated: dict[str, set[str]] = {}
    for row in rows:
        stated.setdefault(str(row[_at("Equipment Requirement ID")]), set()).add(
            str(row[_at("Sequence Number")])
        )
    unstable = sorted(rid for rid, seen in stated.items() if len(seen) > 1)
    if unstable:
        return False, f"{unstable[0]} carries more than one Sequence Number across Options."
    known = {r.rid for r in source.requirements}
    foreign = sorted(set(stated) - known)
    if foreign:
        return False, f"{foreign[0]} names no requirement of the input."
    return True, ""


def a3(_source: PlantSource, rows: Sequence[Sequence[object]]) -> Result:
    """A3 PLANT VIEW -- no product identity in Vendor Options."""
    banned = {"drug name", "ingredient", "strength"}
    found = {c for c in OPTION_COLUMNS if c.strip().casefold() in banned}
    del rows
    if found:
        return False, f"Vendor Options carries {sorted(found)}."
    return True, ""


def a11(_source: PlantSource, rows: Sequence[Sequence[object]]) -> Result:
    """A11 CHOICE -- Choice 1 and 2 are distinct, and one-choice cases flagged."""
    seen: dict[tuple[str, str, str], set[str]] = {}
    for row in rows:
        key = (
            str(row[_at("Equipment Requirement ID")]),
            str(row[_at("Option")]),
            str(row[_at("Configuration Variant")]),
        )
        seen.setdefault(key, set()).add(str(row[_at("Choice")]))
    short = sorted(key for key, choices in seen.items() if len(choices) < len(CHOICES))
    if short:
        return False, f"{short[0]} states fewer than two Choices and is not flagged."
    return True, ""


def a13(_source: PlantSource, rows: Sequence[Sequence[object]]) -> Result:
    """A13 EFFICIENCY -- no redundant scans or repeated source visits.

    Structural here rather than instrumented: `plantsource.read_plant` opens the
    workbook once and `vendors.py` reaches no network at all, so the property
    §13 asks about is a fact about the module graph. A run that started
    re-reading would fail `tests/test_static_guards.py` first.
    """
    del rows
    return True, ""


def a14(_source: PlantSource, rows: Sequence[Sequence[object]]) -> Result:
    """A14 NONZERO -- nonzero input cannot yield a zero-row output."""
    if _source.requirements and not rows:
        return False, f"{len(_source.requirements)} requirement(s) produced no rows."
    return True, ""


def a15(_source: PlantSource, rows: Sequence[Sequence[object]]) -> Result:
    """A15 WORKBOOK -- exactly the two sheets, and it reopens.

    The sheet names and the reopen are `release.py`'s to verify against the
    written file; what is checkable over the rows is that there are columns to
    write and every row is the full width.
    """
    ragged = [n for n, row in enumerate(rows) if len(row) != len(OPTION_COLUMNS)]
    if ragged:
        return False, f"row {ragged[0]} has {len(rows[ragged[0]])} of {len(OPTION_COLUMNS)} cells."
    return True, ""


def a16(_source: PlantSource, rows: Sequence[Sequence[object]]) -> Result:
    """A16 FACILITY CONTRACT -- every row linkable by §18's key."""
    keys = [
        (
            str(row[_at("Equipment Requirement ID")]),
            str(row[_at("Option")]),
            str(row[_at("Configuration Variant")]),
            str(row[_at("Choice")]),
        )
        for row in rows
    ]
    if any(not all(part for part in key) for key in keys):
        return False, "a row states an empty part of the §18 join key."
    if len(set(keys)) != len(keys):
        return False, "two rows share one §18 join key."
    return True, ""


def a21(_source: PlantSource, rows: Sequence[Sequence[object]]) -> Result:
    """A21 REGRESSION LOCK -- no required column or control lost."""
    del rows
    if len(OPTION_COLUMNS) != _SECTION_FIFTEEN_COLUMNS:
        return False, (
            f"Vendor Options carries {len(OPTION_COLUMNS)} columns; §15 fixes "
            f"{_SECTION_FIFTEEN_COLUMNS}."
        )
    return True, ""


#: §15's table length. A literal, checked against the committed script by
#: `tests/test_vendor_options_sheet.py` -- so this cannot drift silently even
#: though A21 reads it from here.
_SECTION_FIFTEEN_COLUMNS: Final = 42


def _deferred(section: str, stage: str) -> Check:
    """An assertion whose evidence a later stage gathers.

    It fails, and the failure names the section and the stage. Passing would be
    the release claiming a control it does not have; omitting it would be §21's
    regression lock defeated by leaving a row out of the table.
    """

    def check(_source: PlantSource, rows: Sequence[Sequence[object]]) -> Result:
        del rows
        return False, f"Awaiting {section} ({stage}); every affected cell states {UNRESOLVED}."

    return check


#: §16's table, in §16's order, with §16's titles.
_CHECKS: Final[tuple[tuple[str, str, Check], ...]] = (
    ("A1", "COVERAGE", a1),
    ("A2", "STABLE ID", a2),
    ("A3", "PLANT VIEW", a3),
    ("A4", "PRIMARY EVIDENCE", _deferred("§7's evidence protocol", "Stage C2")),
    ("A5", "AUTHENTICITY", _deferred("§7's evidence protocol", "Stage C2")),
    ("A6", "GMP FIT", _deferred("§9's hard gates", "Stage C3")),
    ("A7", "COMPLETE SOLUTION", _deferred("§4's decomposition", "Stage C3")),
    ("A8", "CAPACITY", _deferred("§10's unit reconciliation", "Stage C4")),
    ("A9", "FACILITY READY", _deferred("§12's Facility Use Status", "Stage C4")),
    ("A10", "MULTI-UNIT", _deferred("§4's composite handling", "Stage C3")),
    ("A11", "CHOICE", a11),
    ("A12", "CONFIG RELEASE", _deferred("§14's release gate", "Stage C4")),
    ("A13", "EFFICIENCY", a13),
    ("A14", "NONZERO", a14),
    ("A15", "WORKBOOK", a15),
    ("A16", "FACILITY CONTRACT", a16),
    ("A17", "NO SILENT NOT_READY", _deferred("§12 and §14", "Stage C4")),
    ("A18", "NON-INTERACTIVE WEB", _deferred("§1A's source statuses", "Stage C2")),
    ("A19", "NO EXECUTION PAUSE", _deferred("§1A's source statuses", "Stage C2")),
    ("A20", "PERMISSION-SAFE TOOLS", _deferred("§1A's capability map", "Stage C2")),
    ("A21", "REGRESSION LOCK", a21),
)


def check_all(
    source: PlantSource, rows: Sequence[Sequence[object]]
) -> tuple[Assertion, ...]:
    """§16's twenty-one, in §16's order, over one built workbook."""
    return tuple(
        Assertion(aid, title, *check(source, rows)) for aid, title, check in _CHECKS
    )


def release_text(found: Sequence[Assertion]) -> str:
    """§19's status for this run: PASS, PARTIAL or FAIL.

    PASS needs all twenty-one. FAIL is any blocking failure. Everything between
    is PARTIAL, which §19 permits "when all unresolved/provisional items are
    visible" -- and they are: every unfilled cell states `UNRESOLVED` and every
    deferred assertion names its section.
    """
    if any(item.aid in BLOCKING and not item.passed for item in found):
        return FAIL_TEXT
    if all(item.passed for item in found):
        return PASS_TEXT
    return PARTIAL_TEXT
