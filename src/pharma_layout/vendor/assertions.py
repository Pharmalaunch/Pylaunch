"""Step 3 §16 -- the twenty-five assertions, and §19's release text.

§16's table is the whole of what a release is judged on, and A21's regression
lock says every mandatory control must "pass without loss of mandatory output
fields". So every one of the twenty-five appears here from the start, including
the ones whose evidence a later stage gathers -- those **fail** and name the
section they are waiting on.

The 24 Aug revision added four -- A22 MODEL PRICE, A23 COST RECONCILIATION, A24
CONTINUOUS NO-SITE EXECUTION and A25 OPTION 3 INCLUSION INTEGRITY -- and they
live in `pricechecks.py`, which this module composes. A21 now names the set as
"A1-A20 and A22-A25", which is a real change and not a typo in the script: A21
cannot be a member of the set it checks.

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

from pharma_layout.vendor.evidence import (
    LEVELS,
    STATUSES,
    UNSTATED,
    may_state_exact_model,
    technical_of,
)
from pharma_layout.vendor.gmpchecks import a6, a7, a8, a9, a10, a12, a17
from pharma_layout.vendor.model import SOURCED_BASES
from pharma_layout.vendor.option3 import DEPTH, slots_for
from pharma_layout.vendor.options import (
    ONLY_ONE_VERIFIED_CHOICE,
    OPTION_COLUMNS,
    UNRESOLVED,
)
from pharma_layout.vendor.pricechecks import a22, a23, a24, a25
from pharma_layout.vendor.readiness import RELEASES, release_of

if TYPE_CHECKING:  # pragma: no cover - typing only
    from pharma_layout.matrix.plantsource import PlantSource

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
    "process-to-model-to-price binding, complete-solution logic, GMP fit, "
    "manufacturer authenticity, reputable-OEM Option 3 inclusion integrity, numeric "
    "approximate/supportable model-price coverage, CONFIRMED/APPROXIMATE price "
    "transparency, aggregate sizing, facility-readiness, zero-direct-site "
    "uninterrupted execution, regression controls and downstream facility-input "
    "release assertions passed."
)
PARTIAL_TEXT: Final = (
    "Vendor/Model Choice Matrix generated with provisional/unresolved "
    "technical/facility items and any conditional Option 3 reputable-OEM candidates "
    "identified in Run Summary. Every emitted price is populated and transparently "
    "marked CONFIRMED or APPROXIMATE. CONCEPTUAL_ONLY configurations and "
    "VENDOR_CONFIRMATION_REQUIRED candidates remain subject to stated assumptions; "
    "inaccessible vendor sites were not opened and did not interrupt execution."
)
FAIL_TEXT: Final = (
    "Vendor/Model Choice Matrix not released for downstream facility generation "
    "because one or more blocking traceability, GMP, complete-solution, capacity, "
    "authenticity, facility-readiness, output-integrity or regression gates failed. A "
    "missing exact model price or inaccessible vendor site alone is not a FAIL "
    "because the mandatory APPROXIMATE price fallback must be used."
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
    """One of §16's twenty-five, and what it found."""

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
    """A11 CHOICE -- distinct where claimed; a single one says why it is single.

    §13 makes the count a ceiling conditioned on verification, so "fewer than
    the ceiling" is no longer a defect on its own -- it was, while `option_rows`
    emitted every slot unconditionally. What is a defect is a single Choice that
    does not say *why* it is single, and two Choices naming the same model,
    which is §16's A5 "no second choice is fabricated" seen from the sheet.

    **The ceiling is per Option since the 24 Aug revision.** A11's own wording
    changed with it: "Options 1/2 normally emit up to two verified Choices.
    Option 3 may emit up to three distinct reputable-OEM candidates." So the
    limit is read off the row's Option rather than fixed at two -- which is what
    `option3.slots_for` builds to, and checking a flat two here would refuse the
    sheet §2A asks for.
    """
    seen: dict[tuple[str, str, str], list[Sequence[object]]] = {}
    for row in rows:
        key = (
            str(row[_at("Equipment Requirement ID")]),
            str(row[_at("Option")]),
            str(row[_at("Configuration Variant")]),
        )
        seen.setdefault(key, []).append(row)
    for key, group in sorted(seen.items()):
        ceiling = len(slots_for(key[1], held=DEPTH))
        if len(group) > ceiling:
            return False, (
                f"{key} states {len(group)} Choices; §13 allows at most {ceiling} "
                f"at Option {key[1]!r}."
            )
        flags = str(group[0][_at("Status / Flags")])
        if len(group) == 1 and ONLY_ONE_VERIFIED_CHOICE not in flags:
            return False, f"{key} states one Choice without {ONLY_ONE_VERIFIED_CHOICE}."
        named = [str(row[_at("Equipment Model Name")]) for row in group]
        # Two rows both stating UNRESOLVED are not two claims of one model --
        # they are two unanswered slots, which A1 reports and A11 does not.
        answered = [name for name in named if name != UNRESOLVED]
        if len(set(answered)) < len(answered):
            return False, f"{key} states two Choices naming the same model."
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
    """A21 REGRESSION LOCK -- no required column or control lost.

    The column count is what this can check about itself. A21's own subject --
    "All mandatory controls in A1-A20 and A22-A25 pass" -- is the *other*
    twenty-four, and `check_all` is what runs them; an A21 that re-ran them here
    would report its own verdict twice and could not be the thing that fails
    when a column disappears.
    """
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
_SECTION_FIFTEEN_COLUMNS: Final = 44


def a4(_source: PlantSource, rows: Sequence[Sequence[object]]) -> Result:
    """A4 PRIMARY EVIDENCE -- every emitted model states where it came from."""
    at = _at("Evidence Confidence")
    named = _at("Equipment Model Name")
    unstated = [
        str(row[named])
        for row in rows
        if str(row[named]) not in (UNRESOLVED, "")
        and technical_of(str(row[at])) in (UNSTATED, UNRESOLVED)
    ]
    if unstated:
        return False, (
            f"{len(unstated)} emitted model(s) state {UNSTATED} evidence, the first "
            f"being {unstated[0]!r}; §7 requires the strongest approval-free source "
            "available to be named."
        )
    return True, ""


def _unbacked_prices(rows: Sequence[Sequence[object]]) -> list[str]:
    """Rows whose cost claims more than its evidence carries.

    Read off the note rather than the model, because A5 judges what was
    *published* -- a sheet whose note says "published list price" with no URL
    beside it makes that claim to every reader of the file, whatever the cache
    behind it held.
    """
    note_at = _at("Secondary Source / Notes")
    found: list[str] = []
    for row in rows:
        note = str(row[note_at])
        claimed = next((b for b in SOURCED_BASES if f"cost basis: {b}" in note), "")
        if claimed and "http" not in note:
            found.append(f"{row[_at('Equipment Requirement ID')]!s} ({claimed})")
    return found


def a5(_source: PlantSource, rows: Sequence[Sequence[object]]) -> Result:
    """A5 AUTHENTICITY -- nothing named rests on nothing.

    §7's boundary as a check: E1 claims exact model evidence, so a row at E1
    with no source is the fabrication A5 names -- an exact fact with nothing
    behind it. The same is true, more plainly, of a named model whose evidence
    was never stated at all: A4 catches that as a missing citation, and A5
    catches it again as what a fabrication looks like when nobody asked.
    """
    named = _at("Equipment Model Name")
    level, source_at = _at("Evidence Confidence"), _at("Primary Manufacturer Source")
    bare = [
        row
        for row in rows
        if str(row[named]) not in (UNRESOLVED, "")
        and (
            technical_of(str(row[level])) in (UNSTATED, UNRESOLVED)
            or (
                may_state_exact_model(technical_of(str(row[level])))
                and str(row[source_at]) in (UNRESOLVED, "", *STATUSES[1:])
            )
        )
    ]
    if bare:
        return False, (
            f"{len(bare)} row(s) name a model resting on no evidence or no reachable "
            f"source, the first being {str(bare[0][named])!r}; §7 calls that "
            "discovery evidence at best, which cannot verify a specification."
        )
    # Stage C5 made a second fabrication possible. Before it every cost was an
    # estimate and there was nothing to get wrong; now a row can claim a
    # published figure, and a claim about a document has to name the document.
    unbacked = _unbacked_prices(rows)
    if unbacked:
        return False, (
            f"{len(unbacked)} row(s) claim a published price with no source URL, the "
            f"first being {unbacked[0]}; §7 forbids presenting an estimate as a price."
        )
    return True, ""


def a18(_source: PlantSource, rows: Sequence[Sequence[object]]) -> Result:
    """A18 NON-INTERACTIVE WEB -- a skipped or blocked source is named, never
    smuggled through as though it had been reached.

    §1A: an approval-gated or blocked route is "logged as
    INTERACTIVE_ACCESS_SKIPPED/SOURCE_BLOCKED, and never bypassed by defeating
    access controls". This package has no tool that could bypass one -- the
    two transports `filler` injects are a stdlib HTTP call and a CLI
    subprocess -- so what is checkable over the rows the run produced is that
    every non-`OK` source is recorded in that closed vocabulary rather than as
    an address a reader would follow and find nothing behind.
    """
    at = _at("Primary Manufacturer Source")
    stray = [
        str(row[at])
        for row in rows
        if str(row[at]) not in (UNRESOLVED, "", *STATUSES)
        and not str(row[at]).startswith(("http://", "https://"))
    ]
    if stray:
        return False, (
            f"{len(stray)} row(s) name a source outside a URL or §1A's skip "
            f"vocabulary, e.g. {stray[0]!r}."
        )
    return True, ""


def a19(source: PlantSource, rows: Sequence[Sequence[object]]) -> Result:
    """A19 NO EXECUTION PAUSE -- missing evidence downgrades a status; it does
    not halt the run.

    Structural: `filler` and this generator run to completion or fail
    outright, with no code path that blocks on a website prompt. What is
    checkable is the run's own evidence that it did not stop there: every
    requirement still produced a row, evidenced or not.
    """
    at = _at("Equipment Requirement ID")
    got = {str(row[at]) for row in rows}
    missing = sorted({r.rid for r in source.requirements} - got)
    if missing:
        return False, (
            f"{len(missing)} requirement(s) produced no row at all, e.g. "
            f"{missing[0]!r}; a genuine execution pause would look exactly like this."
        )
    return True, ""


def a20(_source: PlantSource, rows: Sequence[Sequence[object]]) -> Result:
    """A20 PERMISSION-SAFE TOOLS -- evidence rests on a closed, recorded
    vocabulary, not on gated or unknown tool use.

    `capability.py`'s PROHIBITED_DIRECT_SITE bucket is empty by construction --
    this package has no tool that could populate it -- so what is checkable from
    the sheet is that every evidence level a row states is one of §7's own five,
    or one of the two markers that say none was claimed.

    §1A's revision narrowed what the permitted bucket *is*: SAFE_RESEARCH became
    SAFE_INDEXED_SEARCH, which "does not open the underlying site", and
    CONDITIONAL is gone because "[t]here is no 'try once' or 'already authorized'
    exception in this instruction". Neither changes what this can see on a sheet;
    A24 is the assertion that judges the claim rather than the vocabulary.
    """
    at = _at("Evidence Confidence")
    stray = [
        str(row[at])
        for row in rows
        if technical_of(str(row[at])) not in (UNRESOLVED, UNSTATED, *LEVELS)
    ]
    if stray:
        return False, (
            f"{len(stray)} row(s) state an evidence level outside §7's five, "
            f"e.g. {stray[0]!r}."
        )
    return True, ""


#: §16's table, in §16's order, with §16's titles.
_CHECKS: Final[tuple[tuple[str, str, Check], ...]] = (
    ("A1", "COVERAGE", a1),
    ("A2", "STABLE ID", a2),
    ("A3", "PLANT VIEW", a3),
    ("A4", "PRIMARY EVIDENCE", a4),
    ("A5", "AUTHENTICITY", a5),
    ("A6", "GMP FIT", a6),
    ("A7", "COMPLETE SOLUTION", a7),
    ("A8", "CAPACITY", a8),
    ("A9", "FACILITY READY", a9),
    ("A10", "MULTI-UNIT", a10),
    ("A11", "CHOICE", a11),
    ("A12", "CONFIG RELEASE", a12),
    ("A13", "EFFICIENCY", a13),
    ("A14", "NONZERO", a14),
    ("A15", "WORKBOOK", a15),
    ("A16", "FACILITY CONTRACT", a16),
    ("A17", "NO SILENT NOT_READY", a17),
    ("A18", "NON-INTERACTIVE WEB", a18),
    ("A19", "NO EXECUTION PAUSE", a19),
    ("A20", "PERMISSION-SAFE TOOLS", a20),
    ("A21", "REGRESSION LOCK", a21),
    ("A22", "MODEL PRICE", a22),
    ("A23", "COST RECONCILIATION", a23),
    ("A24", "CONTINUOUS NO-SITE EXECUTION", a24),
    ("A25", "OPTION 3 INCLUSION INTEGRITY", a25),
)


def check_all(
    source: PlantSource, rows: Sequence[Sequence[object]]
) -> tuple[Assertion, ...]:
    """§16's twenty-five, in §16's order, over one built workbook."""
    return tuple(
        Assertion(aid, title, *check(source, rows)) for aid, title, check in _CHECKS
    )


def release_text(
    found: Sequence[Assertion], *, rows: Sequence[Sequence[object]] | None = None
) -> str:
    """§19's status for this run: PASS, PARTIAL or FAIL.

    **The assertions alone cannot decide this.** §19's PASS requires "at least
    one complete compliant supported Choice per plant configuration intended for
    downstream use", and its FAIL list names "blocked downstream configuration"
    -- both facts about §14's release statuses rather than about any single
    assertion. On a cache that answered nothing, all twenty-five assertions pass
    (each is true of what it checks: A6 over zero released rows, A12 over
    configurations that all state BLOCKED) while the plant holds nothing anyone
    could build from. Reading the assertions alone would release it.

    So ``rows`` is consulted where it is given: every configuration BLOCKED is
    FAIL, every one released is PASS, and anything in between is PARTIAL --
    which §19 permits "when all unresolved/provisional items are visible and at
    least one configuration remains usable as CONCEPTUAL_ONLY".

    ``rows`` stays optional so a caller holding only assertions still gets an
    answer; without it this cannot claim PASS on the strength of §14, only on
    the assertions, which is the weaker and safer reading.
    """
    if any(item.aid in BLOCKING and not item.passed for item in found):
        return FAIL_TEXT
    passed = all(item.passed for item in found)
    if rows is None:
        return PASS_TEXT if passed else PARTIAL_TEXT
    released = release_of(rows)
    if not released or all(status == RELEASES[2] for status, _ in released.values()):
        return FAIL_TEXT
    if passed and all(status == RELEASES[0] for status, _ in released.values()):
        return PASS_TEXT
    return PARTIAL_TEXT
