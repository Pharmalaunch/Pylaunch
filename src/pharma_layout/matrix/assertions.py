"""Step 2 §10 -- the thirteen mandatory assertions, as a callable gate set.

§10's halt rule makes A1-A12 blocking: PASS is not released while one of them
fails. What this module holds is §10's table -- the thirteen ids, §10's own
titles, the order they are reported in -- and the halt rule itself. The twelve
data-tab checks are in :mod:`pharma_layout.matrix.checks`, one function each.

**A13 is here rather than there** because it is not a check on a tab. It judges
the *report*: whether the Summary states what §9 requires, and whether it dares
say PASS over a failing blocking assertion. That second half is the halt rule,
which is defined three lines below it.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Final

from pharma_layout.errors import MatrixError
from pharma_layout.matrix import checks
from pharma_layout.matrix.combine import SUMMARY_TAB
from pharma_layout.matrix.tabs import Read, fold, read, text
from pharma_layout.report.xlsx import Sheet

__all__ = ["BLOCKING", "Assertion", "check_all", "refuse_on_blocking"]

#: §10's halt rule: these block a PASS. A13 does not.
BLOCKING: Final = tuple(f"A{n}" for n in range(1, 13))


@dataclass(frozen=True, slots=True)
class Assertion:
    """One of §10's thirteen, and what it found."""

    aid: str
    title: str
    passed: bool
    detail: str


#: §10's table, in §10's order, with §10's titles. A13 is absent because it
#: alone needs the twelve above it to have run.
_CHECKS: Final[tuple[tuple[str, str, Callable[[Read], checks.Result]], ...]] = (
    ("A1", "SOURCE COVERAGE", checks.a1),
    ("A2", "DRIVER COVERAGE", checks.a2),
    ("A3", "PLANT VIEW", checks.a3),
    ("A4", "STABLE IDENTITY", checks.a4),
    ("A5", "SHAREABILITY", checks.a5),
    ("A6", "PROCESS COVERAGE", checks.a6),
    ("A7", "DEMAND", checks.a7),
    ("A8", "CAPACITY MATH", checks.a8),
    ("A9", "SIP", checks.a9),
    ("A10", "EM/HVAC", checks.a10),
    ("A11", "DETAIL FIDELITY", checks.a11),
    ("A12", "WORKBOOK/NONZERO", checks.a12),
)


#: A13 asks the Summary Tab for these two by name. Matched on the substrings
#: rather than on an exact label so the Summary keeps its own wording.
_RELEASE_COUNTS: Final = ("vendor sizing", "normalisation")


def _a13(read: Read, failed: Sequence[str]) -> checks.Result:
    """A13 SUMMARY/RELEASE -- the Summary reports unresolved vendor sizing and
    every plant-level GMP normalisation, and blocking failures prevent PASS.

    The only assertion that takes the others' results: §10's halt rule is a
    statement about the *report*, not about any one tab, and a Summary reading
    PASS over a failing A3 is the release the halt rule exists to stop.
    """
    if read.summary is None:
        return False, f"No '{SUMMARY_TAB}' sheet to check."
    stated = {fold(row[0]) if row else "" for row in read.summary.rows}
    missing = [
        wanted for wanted in _RELEASE_COUNTS if not any(wanted in item for item in stated)
    ]
    if missing:
        return False, (
            f"The Summary Tab reports no {' and no '.join(missing)} count; §9 and A13 "
            "require both."
        )
    verdict = next(
        (text(row[1]) for row in read.summary.rows if row and fold(row[0]) == "overall"), ""
    )
    if failed and verdict.casefold() == "pass":
        return False, (
            f"The Summary Tab reports PASS while {', '.join(failed)} "
            f"{'is' if len(failed) == 1 else 'are'} failing; §10's halt rule forbids it."
        )
    return True, ""


#: §10's table, in §10's order, with §10's titles.


def check_all(sheets: Sequence[Sheet]) -> tuple[Assertion, ...]:
    """§10's thirteen, in §10's order, over one workbook."""
    workbook = read(sheets)
    found = [Assertion(aid, title, *check(workbook)) for aid, title, check in _CHECKS]
    failed = [found.aid for found in found if found.aid in BLOCKING and not found.passed]
    found.append(Assertion("A13", "SUMMARY/RELEASE", *_a13(workbook, failed)))
    return tuple(found)


def refuse_on_blocking(found: Sequence[Assertion]) -> None:
    """§10's halt rule, as a refusal a caller cannot ignore.

    "A1-A12 are blocking. Do not release PASS until corrected." A returned list
    of results is a report; a report only stops a release if somebody reads it,
    and for as long as this module had no caller in `src/` nobody did -- thirteen
    assertions with a full test suite, and a chain that printed "every gate
    passed" having never asked them anything.

    A13 is deliberately not blocking. It judges the *report* rather than the
    data, and refusing a workbook whose every data assertion passed because its
    Summary is short a count would halt a run over something a reader can see
    and act on.

    Every failure is named, not just the first. A halt that reveals one problem
    per run turns a single review into as many runs as there are faults.
    """
    failed = [item for item in found if item.aid in BLOCKING and not item.passed]
    if not failed:
        return
    raise MatrixError(
        "E-MTX-026",
        "§10's blocking assertions failed: "
        + "; ".join(f"{item.aid} {item.title} -- {item.detail}" for item in failed),
        remediation="§10's halt rule forbids releasing a workbook while one of "
        "A1-A12 fails. Each message above names what the tab states and what §10 "
        "requires of it; correct the input or the rule it breaks and re-run.",
        context={"failed": ", ".join(item.aid for item in failed)},
    )
