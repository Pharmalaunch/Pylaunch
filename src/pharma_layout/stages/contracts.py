"""What each group hands the next, stated once and checked at the door.

The three artifact groups communicate through files and nothing else. That is
what lets any of them run alone -- against a workbook a previous run wrote, one
somebody hand-edited, or one a different tool produced entirely. The cost is
that a file arriving from outside cannot be trusted the way a value passed in
memory can, so this module states what each file has to carry and checks it
before the stage does any work.

**Each contract is a union, not one reader's opinion.** Every file crossing a
group boundary has two independent readers, written years apart against
different libraries:

* ``Equipment_Matrix_2.xlsx`` is read by :func:`matrix.combine.combine` with
  openpyxl for group 2, and by :mod:`ingest.sources` with pandas for group 3 --
  the latter carrying its own copies of the tab names, prefix-matched.
* ``Vendor_List.xlsx`` is read by :mod:`ingest.vendorlist` for group 3 and by
  :mod:`tiers.vendorlist` for the tier model.

A replacement for either producing group must satisfy *both* of its consumers,
so the assertion is over the union of what both need. This module sits last in
the import order precisely so it can see both sides at once; nothing else in the
tree is allowed to.

**A contract states the join, not the whole sheet.** Both vendor readers are
tolerant by design -- they map whatever headers they recognise and ignore the
rest, so a missing column produces no error and no rows. That silence is the
failure this exists to convert into a sentence. What is required here is what
the join needs to match on and what the downstream actually consumes; extra
columns are always welcome.

**The join is a route, not a column list.** Neither reader matches a vendor row
to a matrix line any more: both hand what they read to
:func:`model.vendorjoin.build_vendor_index`, which matches by the ``Line ID``
both files carry where they carry it, and by row position cross-checked against
the fields §4.3 copies where they do not. So the columns named below are a floor
-- what a file needs before either route can begin -- and whether the two files
actually *are* of each other is a question only the two of them together can
answer. :func:`assert_vendor_list` asks it, by running that same join, whenever
it is handed the matrix as well.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING, Final
from zipfile import BadZipFile

from openpyxl import load_workbook

from pharma_layout.errors import StageContractError
from pharma_layout.ingest.sources import COMBINED_SHEET, MASTER_SHEET
from pharma_layout.matrix.combine import (
    COMBINED_TAB,
    FULL_TAB,
    KEY_COLUMNS,
    SEQUENCE_COLUMN,
    SUMMARY_TAB,
)
from pharma_layout.matrix.plantsource import read_plant
from pharma_layout.model.lineid import LINE_ID_HEADER
from pharma_layout.model.vendorjoin import (
    BY_REQUIREMENT,
    JOIN_KEY_COLUMNS,
    JoinAmbiguous,
    vendor_row,
)
from pharma_layout.model.vendorjoin import _header_key as _fold_header
from pharma_layout.text import norm
from pharma_layout.vendor.options import ONLY_ONE_VERIFIED_CHOICE
from pharma_layout.vendor.vendors import CHOICES

if TYPE_CHECKING:  # pragma: no cover - typing only
    from pharma_layout.model.dim import DimFormatter
    from pharma_layout.model.fdm import FacilityDataModel
    from pharma_layout.model.units import Scale
    from pharma_layout.vendor.filler import FillReport, Transport

__all__ = [
    "COMBINED_COLUMNS",
    "EM2_TABS",
    "MAKE_EM2",
    "MAKE_VENDOR_LIST",
    "MASTER_COLUMNS",
    "REMEDIATION_COMMANDS",
    "VENDOR_OPTIONS_COLUMNS",
    "VENDOR_PAYLOAD_COLUMNS",
    "FacilityInputs",
    "FacilityResult",
    "MatrixInputs",
    "MatrixResult",
    "VendorInputs",
    "VendorResult",
    "assert_em2",
    "assert_source_workbook",
    "assert_vendor_list",
]

#: The command that writes the Step 2 workbook, and the one that writes the
#: Vendor List. Named constants rather than a phrase inside each sentence,
#: because a command spelled in prose drifts away from the parser in silence and
#: nothing fails but the reader's afternoon: this module advised
#: ``vendors <matrix> --out <dir>`` for a while, which the parser answers with
#: "the following arguments are required: --cache", and promised it would write
#: back the file the reader named when ``--out DIR`` writes ``Vendor_List.xlsx``.
#: A refusal whose advice does not run costs more than one that gives none -- the
#: time to try it, and the confidence to trust the next one.
#:
#: ``tests/stages/test_contracts.py`` parses every one of these with the real
#: parser, and refuses a command spelled anywhere else in this module.
MAKE_EM2: Final = "pharmalayout run <input> --out <dir> --only matrix"
MAKE_VENDOR_LIST: Final = (
    "pharmalayout vendors <matrix> --cache <dir>/vendor_cache.json --out <dir>"
)

#: Every command a refusal from this module can print. The test parses this.
REMEDIATION_COMMANDS: Final[tuple[str, ...]] = (MAKE_EM2, MAKE_VENDOR_LIST)

#: The placeholder :data:`MAKE_VENDOR_LIST` leaves for the matrix, so a refusal
#: that knows the real path can put it in without spelling the command twice.
_MATRIX_PLACEHOLDER: Final = "<matrix>"

#: The three tabs a Step 2 workbook carries. Group 2 finds them by exact name
#: (:data:`matrix.combine.SOURCE_TABS`) and group 3 by lowercase prefix
#: (:data:`ingest.sources.MASTER_SHEET`), so a file satisfying only one of the
#: two reads as empty to the other rather than as broken.
EM2_TABS: Final[tuple[str, ...]] = (COMBINED_TAB, FULL_TAB, SUMMARY_TAB)

#: What Tab 1 has to carry for the chain to read it. §0 removed the five
#: product-identity columns this used to name, so what identifies a row now is
#: the requirement it is, the Option it is configured for, and the variant of
#: that configuration -- §18's join key minus the Choice, which only Step 3
#: assigns.
#:
#: The join's own columns are no longer among them and are no longer asked for
#: here. A line's identity is derived from §4's five grouping columns, which
#: Tab 1 either renames (`Manufacturing Stage(s)`) or deliberately rewrites
#: (§3 strips the automation tier out of the equipment name) -- so the join
#: reads them off Tab 2 instead, where §8 keeps them unedited. Requiring them
#: here would refuse every conformant Tab 1 for not carrying columns §7 does
#: not put on it.
COMBINED_COLUMNS: Final[tuple[str, ...]] = (
    "Sequence Number",
    "Equipment Requirement ID",
    "Option (1/2/3)",
    "Configuration Variant",
)

#: What Tab 2 has to carry for the join to read it. §4's five grouping columns
#: are what a line's identity is derived from -- without them no two records can
#: be judged the same machine, and no line can be named -- and
#: ``Process Sequence Number`` is the sixth, read by name on the route a file
#: carrying no ``Line ID`` takes. Group 1 could drop it and still group
#: correctly, which is exactly why the contract has to ask for it: the tab that
#: results reads as fine and then refuses every legacy Vendor List put beside it.
#:
#: This used to be asked of Tab 1, which held one row per line. §7 made Tab 1 the
#: plant register and took two of these names off it, so the join reads them
#: where §8 keeps them unedited -- and the contract follows the reader rather
#: than staying on the tab the columns used to be on.
MASTER_COLUMNS: Final[tuple[str, ...]] = (*KEY_COLUMNS, SEQUENCE_COLUMN)

#: What identifies a row now that §4.3 no longer puts a drug on it. A row here
#: is a machine, not a drug -- the same machine serving three products is one
#: row -- so nothing on the row itself says which demand it was sized against;
#: only the matrix line it was copied from does.
#:
#: These are the whole of the key the *fallback* route reads off a row, which is
#: what makes them the floor. :data:`~pharma_layout.model.lineid.LINE_ID_HEADER`
#: is what the join prefers and is the one column deliberately absent from this
#: list: requiring it would refuse every file written before it existed -- files
#: that match perfectly well by row position cross-checked against these. A file
#: carrying neither is matchable by no route at all, and both readers answer that
#: with no rows rather than with an error, which is the defect this contract
#: exists to name.
#:
#: The whole of it, and taken from the join rather than restated. This list stood
#: one column short of what the join reads for a while, which meant a Vendor List
#: with no ``Equipment Category`` was certified here and then refused by the join
#: -- a contract that certifies a file its own consumer cannot read is worse than
#: no contract. It was then four literals held in step by a test, while the
#: combined-tab half below is derived from ``matrix.combine``'s own constants and
#: cannot drift at all; deriving both from their reader's own names is what makes
#: the two halves the same kind of promise. Folded here because a header is
#: matched folded, and named there as §4.3 spells it.
VENDOR_OPTIONS_COLUMNS: Final[tuple[str, ...]] = tuple(
    name.strip().casefold() for name in JOIN_KEY_COLUMNS
)

#: What the downstream reads off a matched row. Absent, the facility is built
#: and the report written with every vendor field blank -- a package that looks
#: finished and states nothing.
#:
#: ``Number of Equipment Required`` is here for a worse reason than the others.
#: :func:`tiers.vendorlist.record` reads it as ``int(... or 1)``, and
#: :mod:`tiers.model` prefers any non-zero vendor quantity over the matrix's own
#: count -- so a file without the column does not produce a blank, it produces
#: *one machine per line*, and that number reaches a cost schedule with nothing
#: marking it as invented. A blank is visible; a plausible wrong figure is not.
#: The test beside this asks the reader what it makes up from an empty row rather
#: than trusting this list to have thought of it.
VENDOR_PAYLOAD_COLUMNS: Final[tuple[str, ...]] = (
    # §15's first column, and one the tier reader substitutes 0 for when it is
    # absent -- the same silent-invention hazard the quantity note below
    # describes, so the contract asks for it rather than letting a file omit it.
    "sequence number",
    "equipment model name",
    "equipment manufacturer",
    "indicative equipment cost inr / range",
    "choice",
    "number of equipment required",
)

#: Row 1 is the header, so the first row of data is the second row of the sheet.
#: Counted the way both vendor readers count it, so a refusal raised from here
#: names the same row a refusal raised from the run itself would.
_FIRST_DATA_ROW: Final = 2


# ------------------------------------------------------------------ records


@dataclass(frozen=True, slots=True)
class MatrixInputs:
    """Group 1's inputs. One path, and the operating day it expands against."""

    source: Path
    operating_hours: int = 24


@dataclass(frozen=True, slots=True)
class MatrixResult:
    """What group 1 wrote, and what grouping did.

    ``em1`` is ``None`` where the input already stood past Step 1 -- a run
    entered at an existing Equipment Matrix does not rewrite one, and naming a
    path it did not produce would send a reader looking for it.
    """

    em2: Path
    entry: str
    processed: int
    groups: int
    em1: Path | None = None
    #: Step 2 §12's release sentence, released "only after all blocking
    #: assertions pass". Carried rather than composed by a reporter, so a stage
    #: that was refused has no way to state it.
    release: str = ""
    #: §10's non-blocking failures, one line each -- A13 is the only assertion
    #: that can be here.
    release_warnings: tuple[str, ...] = ()

    @property
    def artifacts(self) -> tuple[Path, ...]:
        return (self.em1, self.em2) if self.em1 is not None else (self.em2,)


@dataclass(frozen=True, slots=True)
class VendorInputs:
    """Group 2's inputs.

    ``transport`` is the whole of the network surface: absent, the run is
    offline and reads whatever the cache already holds.
    """

    em2: Path
    cache: Path | None = None
    transport: Transport | None = None
    transport_name: str = "unfilled"
    refresh: bool = False
    with_options_report: bool = True
    oee: Decimal = Decimal("0.85")
    working_days: int = 300
    operating_hours: int = 24


@dataclass(frozen=True, slots=True)
class VendorResult:
    """What group 2 wrote, and how much of it the cache could answer."""

    vendor_list: Path
    cache: Path
    rows: int
    answered: int
    enriched: tuple[Path, ...] = ()
    options_report: Path | None = None
    fill: FillReport | None = None
    unanswered: tuple[str, ...] = ()

    @property
    def artifacts(self) -> tuple[Path, ...]:
        written: tuple[Path, ...] = (self.vendor_list,)
        if self.cache.is_file():
            written = (*written, self.cache)
        if self.options_report is not None:
            written = (*written, self.options_report)
        return (*written, *self.enriched)


@dataclass(frozen=True, slots=True)
class FacilityInputs:
    """Group 3's inputs.

    ``vendor_list`` absent is ordinary rather than exceptional: the two matrix
    tabs are enough to build a facility, and group 2 has not necessarily run.
    """

    em2: Path
    vendor_list: Path | None = None
    option: str | None = None
    vendor_choice: str = "1"
    sheet: str | None = None
    strict: bool = False
    allow_fail: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class FacilityResult:
    """What group 3 wrote, and the model the deferred planning group reads.

    ``scale`` and ``formatter`` travel with the model rather than being derived
    again by whoever consumes it. Both are pure functions of the config, so a
    second derivation would agree -- until one caller passed a different config,
    at which point the planning documents would describe a building measured
    differently from the one that was drawn.
    """

    artifacts: tuple[Path, ...]
    model: FacilityDataModel
    scale: Scale
    formatter: DimFormatter
    rooms: int
    corridors: int
    blocking: tuple[str, ...] = field(default_factory=tuple)
    #: Which route matched the Vendor List to the matrix -- the stated identity
    #: or, for a file carrying none, row position cross-checked against
    #: content. A reader deciding whether to trust a price should not have to
    #: infer how the row reached it. Empty where the run had no Vendor List, and
    #: so matched nothing.
    join_route: str = ""


# --------------------------------------------------------------- validators


def assert_source_workbook(path: Path) -> None:
    """Group 1's input opens as a workbook with at least one sheet.

    Deliberately the loosest of the three: the entry point accepts a drugs
    list, an Equipment Matrix or a Step 2 workbook, and which one it is gets
    decided by reading the sheet names rather than asserted here.
    """
    _names(path, "the drugs list or Equipment Matrix")


def assert_em2(path: Path) -> None:
    """The Step 2 workbook carries what both of its readers look for.

    Group 2 resolves the tab by exact name and group 3 by lowercase prefix, so
    both spellings are checked. The grouping columns are checked on the
    combined tab because that is the tab group 2 reads and the one whose
    columns define what a machine is.
    """
    names = _names(path, "the Step 2 workbook")
    folded = {name.strip().casefold() for name in names}

    missing_tabs = [tab for tab in EM2_TABS if tab.strip().casefold() not in folded]
    if missing_tabs:
        raise StageContractError(
            "E-STG-001",
            f"{path.name} is not a Step 2 workbook: it has no "
            f"{', '.join(repr(tab) for tab in missing_tabs)} tab.",
            remediation=f"Group 2 and group 3 both read this file. Produce it with "
            f"`{MAKE_EM2}`, or supply a workbook carrying "
            f"all three of {', '.join(repr(tab) for tab in EM2_TABS)}.",
            context={"path": str(path), "tabs_present": ", ".join(sorted(names))},
        )

    # Group 3 matches by prefix rather than by the exact spelling, so a tab
    # named for group 2 alone reads as absent there rather than as wrong.
    for prefix in (MASTER_SHEET, COMBINED_SHEET):
        if not any(name.startswith(prefix) for name in folded):
            raise StageContractError(
                "E-STG-002",
                f"{path.name} has no sheet whose name starts with {prefix!r}.",
                remediation="Group 3 finds its sheets by lowercase prefix, not by exact "
                "name. Renaming a tab breaks that reader while leaving group 2's working.",
                context={"path": str(path), "tabs_present": ", ".join(sorted(names))},
            )

    _assert_columns(
        path,
        sheet=next(n for n in names if n.strip().casefold() == COMBINED_TAB.casefold()),
        required=COMBINED_COLUMNS,
        code="E-STG-003",
        why="Tab 1 is the plant equipment register (§7): a row is a requirement at "
        "an Option, and these four are what name it. Without them nothing downstream "
        "can say which requirement a row is, and Step 3's join key has no left-hand "
        "side.",
    )
    _assert_columns(
        path,
        sheet=next(n for n in names if n.strip().casefold().startswith(MASTER_SHEET)),
        required=MASTER_COLUMNS,
        code="E-STG-011",
        why="The Vendor List is matched to this tab. Grouping is defined by the five "
        f"key columns -- without them no two records can be judged the same machine "
        f"-- and {SEQUENCE_COLUMN!r} is what a Vendor List carrying no 'Line ID' is "
        "matched against.",
    )


def assert_vendor_list(path: Path, *, em2: Path | None = None) -> str:
    """The Vendor List carries the join keys, the payload, and joins.

    Both readers are tolerant -- an unrecognised header is skipped, and a
    missing one yields no rows rather than an error. So a vendor list without
    ``Sequence Number`` produces a facility with no vendor data and no
    complaint, which is the outcome this turns into a sentence.

    ``em2`` is optional because a caller may legitimately have only this file
    -- but where both are to hand the join is checked here rather than
    discovered three stages later as a facility with every vendor field blank.

    Answers which route matched the two files, ``"line id"`` or ``"position"``,
    so a caller can report it. Empty where no matrix was given: nothing was
    matched, and naming a route would state a fact this run does not have.
    """
    header = _header(path, "the Vendor List")
    folded = {cell.strip().casefold() for cell in header}

    for group, code, why in (
        (VENDOR_OPTIONS_COLUMNS, "E-STG-004", "§18 joins a vendor row to the matrix "
         "on these four; without them nothing downstream can say which requirement a "
         "row prices, and both readers report that as a file holding no rows."),
        (VENDOR_PAYLOAD_COLUMNS, "E-STG-005", "These are what the facility and the "
         "options report read off a matched row, and one of them the tier model "
         "silently replaces with 1 rather than leaving blank."),
    ):
        missing = [name for name in group if name not in folded]
        if missing:
            raise StageContractError(
                code,
                f"{path.name} has no {', '.join(repr(name) for name in missing)} column.",
                remediation=f"{why} Step 3 produces this file: re-running it with "
                f"`{MAKE_VENDOR_LIST}` writes a Vendor_List.xlsx in the current format. "
                "Or add the column.",
                context={"path": str(path), "headers": ", ".join(header)},
            )

    return "" if em2 is None else _assert_joins(path, em2)


def _assert_joins(path: Path, em2: Path) -> str:
    """Match the two files the way the run will, and answer the route that did.

    The matrix goes through its own contract first, because this reads the
    combined tab off it: a workbook that is not a Step 2 output should say so as
    itself rather than arrive here as a join with no columns to read.

    Every way the two files can fail to match raises, and each one is a refusal
    rather than a warning. There is no such thing as a partial answer here -- a
    Vendor List that cannot be matched is not a matrix of unpriced machines, and
    downgrading one to the other is exactly the silence this module exists to
    end.
    """
    assert_em2(em2)
    plant = read_plant(em2)
    wanted = {requirement.key for requirement in plant.requirements}
    rows = _vendor_rows(path)
    stated = {
        tuple(_fold_header(str(row.get(column, ""))) for column in JOIN_KEY_COLUMNS)
        for row in rows
    }
    # The whole of §18's key, Choice included. A file short one Choice states
    # every requirement and still leaves a lookup answering `None`, which the
    # facility reads as a machine nobody priced.
    #
    # **Except where §13 says one is the answer.** "If only one complete
    # compliant solution is verified, output one and flag
    # ONLY_ONE_VERIFIED_CHOICE" -- so a requirement whose sole row carries that
    # flag is complete, and demanding its Choice 2 would refuse the very output
    # §13 asks for. The distinction is between a row that is *absent* and a row
    # that *says why it is the only one*; an unflagged gap is still a refusal.
    # `JOIN_KEY_COLUMNS` is §18's key and ends in Choice; dropping it leaves the
    # requirement configuration a flag is a property of.
    identity = JOIN_KEY_COLUMNS[:-1]
    flagged = {
        tuple(_fold_header(str(row.get(column, ""))) for column in identity)
        for row in rows
        if ONLY_ONE_VERIFIED_CHOICE in str(row.get("Status / Flags", ""))
    }
    folded: set[tuple[str, ...]] = set()
    for key in wanted:
        folded_key = tuple(_fold_header(part) for part in key)
        if folded_key in flagged:
            continue
        folded.update((*folded_key, _fold_header(str(choice))) for choice in CHOICES)
    missing = sorted(folded - stated)
    if missing:
        raise _cannot_join(
            path,
            em2,
            JoinAmbiguous(
                "E-JOIN-013",
                f"{len(missing)} requirement configuration(s) of the matrix have no "
                f"Vendor Options row at the stated Choice, the first being "
                f"{missing[0]}.",
                remediation="§16's A1 requires every Equipment Requirement ID + Option "
                "+ Variant to be represented by a complete solution, an explicit "
                "unresolved, or a blocked row, at each Choice §13 ranks. A row that is "
                "simply absent is none of the three, and the lookup that misses it "
                "reads downstream as a machine nobody priced. Re-run the vendor stage "
                "against this matrix.",
                context={"missing": len(missing)},
            ),
        )
    return BY_REQUIREMENT


def _cannot_join(path: Path, em2: Path, refusal: JoinAmbiguous) -> StageContractError:
    """The join's refusal, restated as the stage's, naming both files.

    The join is handed rows and knows no filenames, so the two paths are added
    here -- a user running several vendor files against one matrix learns which
    of them is at fault only if somebody who knows the paths says so. Its own
    message and remediation are carried through rather than replaced: the row at
    fault and the fix for that particular fault are the join's to state, and a
    wrapper that dropped them would name a file and nothing in it.

    What this adds is the sentence the join cannot say, because it does not know
    where a Vendor List comes from: Step 3 writes one, and re-running Step 3
    against this matrix writes one in the current format. The command is
    :data:`MAKE_VENDOR_LIST` with the matrix this refusal is about substituted
    for its placeholder -- spelling it a second time here is how it came to name
    a flag the parser does not have.
    """
    advice = refusal.remediation
    rewrite = (
        f"Step 3 produces the Vendor List: re-running it with "
        f"`{MAKE_VENDOR_LIST.replace(_MATRIX_PLACEHOLDER, str(em2))}` writes a "
        f"Vendor_List.xlsx in the current format, carrying the {LINE_ID_HEADER!r} that "
        f"matches a row to its matrix line without depending on row order."
    )
    return StageContractError(
        "E-STG-010",
        f"{path.name} cannot be matched to {em2.name}: {refusal.message}",
        remediation=rewrite if advice is None else f"{rewrite} {advice}",
        context={
            **refusal.context,
            "vendor list": str(path),
            "matrix": str(em2),
            "join refusal": refusal.code,
        },
    )


# ---------------------------------------------------------------- internals


def _names(path: Path, what: str) -> tuple[str, ...]:
    """Sheet names, or a contract error naming the file rather than the reader."""
    if not path.is_file():
        raise StageContractError(
            "E-STG-006",
            f"No such file: {path}",
            remediation=f"Check the path to {what}.",
            context={"path": str(path)},
        )
    try:
        workbook = load_workbook(path, read_only=True)
        names = tuple(str(name) for name in workbook.sheetnames)
        workbook.close()
    except (OSError, ValueError, BadZipFile) as exc:
        raise StageContractError(
            "E-STG-007",
            f"{path.name} could not be opened as a workbook.",
            remediation="Supply an .xlsx or .xlsm file saved by Excel or by this tool.",
            context={"path": str(path), "reason": str(exc)[:120]},
        ) from exc
    if not names:
        raise StageContractError(
            "E-STG-008",
            f"{path.name} holds no worksheets.",
            remediation=f"Supply {what} with at least one sheet.",
            context={"path": str(path)},
        )
    return names


def _header(path: Path, what: str) -> tuple[str, ...]:
    """The first row of the first sheet, as text."""
    _names(path, what)
    workbook = load_workbook(path, data_only=True, read_only=True)
    sheet = workbook.worksheets[0]
    first = next(sheet.iter_rows(values_only=True), None)
    workbook.close()
    if first is None:
        raise StageContractError(
            "E-STG-009",
            f"{path.name} is empty: no header row.",
            remediation=f"{what} needs a header row and at least one data row.",
            context={"path": str(path)},
        )
    return tuple("" if cell is None else str(cell) for cell in first)


def _vendor_rows(path: Path) -> tuple[dict[str, str], ...]:
    """Every data row of the Vendor List, by header text, as the join reads them.

    Headers are kept as the file spelled them, unstripped: a file carrying both
    ``Option`` and ``Option `` carries one column spelled twice, and
    :func:`~pharma_layout.model.vendorjoin.vendor_row` is what decides whether
    the two agree rather than letting column order decide it. A blank row is
    dropped and the survivors are numbered by their position among the rows that
    survived -- what both readers do, so a refusal from here names the row a
    refusal from the run would name.

    Closed in a ``finally`` because the refusal is the likely exit, not the
    unlikely one: :func:`vendor_row` raises on two columns of one name that
    disagree, and the whole point of this function is to reach that. A read-only
    workbook holds a zip handle, and leaving it open on the path this module
    exists to take would lock the file on Windows.
    """
    workbook = load_workbook(path, data_only=True, read_only=True)
    try:
        stream = workbook.worksheets[0].iter_rows(values_only=True)
        first = next(stream, None)
        named = {
            position: str(cell)
            for position, cell in enumerate(() if first is None else first)
            if norm(cell)
        }

        rows: list[dict[str, str]] = []
        for line in stream:
            cells = [
                (name, norm(line[position]))
                for position, name in named.items()
                if position < len(line)
            ]
            if any(text for _, text in cells):
                rows.append(vendor_row(cells, number=len(rows) + _FIRST_DATA_ROW))
    finally:
        workbook.close()
    return tuple(rows)


def _combined_lines(path: Path) -> tuple[dict[str, int], tuple[tuple[str, ...], ...]]:
    """The tab the join derives its line list from, as cells, with header positions.

    **Tab 2**, since Tab 1 became the plant equipment register. The join reads
    five columns by header text and computes each line's identity from them;
    §7's Tab 1 renames two and rewrites a third, so identities computed there
    would name no line the Vendor List was priced against and every row would be
    refused as foreign. §8 keeps all five on Tab 2, unedited, once per product
    record -- and the join collapses that to one row per distinct identity, by
    the same rule and in the same order the lines were built with.

    Read here exactly as the run reads it, for the same reason: this is the
    contract that promises the run will join, so it must not join a different
    pair of files than the run does.

    Not as this module's fields: the join resolves its columns by header text
    (§3.3) and reads ones no field map has a name for, so reading through a map
    would drop them silently.

    Short rows are padded out to the header. The run reads this tab through
    pandas, whose frame is rectangular by construction, so a file that joins
    there must join here -- refusing one because two spreadsheet libraries
    disagree about trailing blanks would be a refusal about nothing. The tab is
    found by lowercase prefix, which is how group 3 finds it, and it is known to
    exist because :func:`assert_em2` has already said so.
    """
    workbook = load_workbook(path, data_only=True, read_only=True)
    try:
        title = next(
            name
            for name in workbook.sheetnames
            if name.strip().casefold().startswith(MASTER_SHEET)
        )
        stream = workbook[title].iter_rows(values_only=True)
        first = next(stream, None)
        header = () if first is None else tuple(norm(cell) for cell in first)
        at = {text: position for position, text in enumerate(header) if text}

        lines: list[tuple[str, ...]] = []
        for row in stream:
            line = tuple(norm(cell) for cell in row)
            if not any(line):
                continue
            lines.append(line + ("",) * (len(header) - len(line)))
    finally:
        workbook.close()
    return at, tuple(lines)


def _assert_columns(
    path: Path, *, sheet: str, required: tuple[str, ...], code: str, why: str
) -> None:
    """One sheet of the Step 2 workbook carries the columns named.

    The remediation names :data:`MAKE_EM2` because this is only ever asked about
    a tab of that workbook. It used to name the Step 1 command, which writes the
    flat Equipment Matrix and no tabs at all -- a reader who ran it got a file
    that fails this same check.
    """
    workbook = load_workbook(path, data_only=True, read_only=True)
    first = next(workbook[sheet].iter_rows(values_only=True), None)
    workbook.close()
    header = () if first is None else tuple("" if c is None else str(c) for c in first)
    folded = {cell.strip().casefold() for cell in header}
    missing = [name for name in required if name.strip().casefold() not in folded]
    if missing:
        raise StageContractError(
            code,
            f"{path.name} sheet {sheet!r} has no "
            f"{', '.join(repr(name) for name in missing)} column.",
            remediation=f"{why} Produce the file with `{MAKE_EM2}`, or add the column.",
            context={"path": str(path), "sheet": sheet, "headers": ", ".join(header)},
        )

