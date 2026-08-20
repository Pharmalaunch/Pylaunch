"""Step 2 -- the three-tab combined workbook.

One Equipment Matrix in, one workbook out with exactly three tabs: the matrix
with shareable equipment collapsed onto single rows, a faithful full copy, and
three counts that have to add up.

**The combining rule is narrow on purpose.** Two records merge only when all
five of Option, Manufacturing Stage, Manufacturing Operation, Equipment Category
and Equipment Name are identical -- the question being asked is "is this the
same physical machine", and anything looser would merge two drugs onto a machine
that only sounds shared. Because the group is defined by those five columns
alone, ten drugs sharing a step collapse as readily as two; nothing in here
counts drugs.

**Descriptors are joined positionally, and that alignment is load-bearing.**
Drug Name, Ingredient, Strength and Dosage Form are written one entry per member
in the same member order, so entry *i* of each names the same drug. Step 3
splits these cells back apart to work out whose volumes a shared machine must
carry; a join that reordered one column would silently size a machine against
the wrong drug's demand.

Every cell is written as a static value. §3.3 requires it, and it is also what
lets the next stage read the file without a spreadsheet application to evaluate
formulas for it.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

from openpyxl import load_workbook

from pharma_layout.errors import MatrixError
from pharma_layout.matrix.identity import source_record_ids
from pharma_layout.matrix.plant import PLANT_COLUMNS, plant_register
from pharma_layout.matrix.summary import summary_rows
from pharma_layout.model.lineid import LINE_ID_HEADER, canonical, line_id
from pharma_layout.report.xlsx import Sheet, serialize_workbook, workbook_of

__all__ = [
    "COMBINED_TAB",
    "FULL_TAB",
    "MODULE_ONE_COLUMNS",
    "SOURCE_TABS",
    "SUMMARY_TAB",
    "Combined",
    "combine",
    "write_sheets",
]

#: The three tab names, exact. Excel refuses a workbook whose sheet name runs
#: past 31 characters, so the second is the shortened form of "Equipment matrix
#: -- all options and processes"; §3.2 fixes these spellings and the reader in
#: Step 3 locates its sheets by them.
COMBINED_TAB: Final = "Equipment and process combined"
FULL_TAB: Final = "Matrix all options & processes"
SUMMARY_TAB: Final = "Summary Tab"
_MAX_SHEET_NAME: Final = 31

#: §4 -- equality across these five, and only these, defines one machine.
KEY_COLUMNS: Final = (
    "Option (1/2/3)",
    "Manufacturing Stage",
    "Manufacturing Operation",
    "Equipment Category",
    "Equipment Name",
)
#: §6.3 -- the four drug-identifying columns, always joined per member so their
#: entries stay aligned with one another.
DESCRIPTOR_COLUMNS: Final = ("Drug Name", "Ingredient", "Strength", "Dosage Form")

#: §6.1 -- Module 1 carries the first sixteen input columns and no others.
MODULE_ONE_COLUMNS: Final = 16

#: §8 -- the id :func:`sheets` prepends to :data:`FULL_TAB`. Named here, not
#: only there, because :func:`_read` has to recognise and strip it again: it
#: is this module's own metadata, not part of the Equipment Matrix schema
#: Module 1 is sixteen columns *of*, and :data:`SOURCE_TABS` deliberately lets
#: a Step 2 workbook be re-combined as if it were the flat matrix. Left in
#: place, the id would count as column one of Module 1 and push the true
#: sixteenth column out of it on every second pass.
SOURCE_RECORD_ID_HEADER: Final = "Source Record ID"

#: §6.1 -- the combined tab leads with this rather than leaving it where the
#: input put it. §6.3 makes it the one carried column that is never joined: a
#: group takes its first member's sequence value alone, agreeing or not,
#: because a sequence is a position in a process and "10 ; 40" is not one.
SEQUENCE_COLUMN: Final = "Process Sequence Number"

#: §6.4 -- the derived flag in the combined tab's last column, and the three
#: tokens it may take. Spelled exactly: upper case, and the hyphenated form
#: with no spaces around the hyphen.
TYPE_COLUMN: Final = "type"
TYPE_SHARED: Final = "C"
TYPE_SINGLE: Final = "S"
TYPE_MERGED: Final = "S-M"

#: §9 -- the one configurable constant, in one place.
DELIMITER: Final = " ; "



@dataclass(frozen=True, slots=True)
class Combined:
    """What Step 2 produced, and the three counts §8 has to print.

    Two column lists, because the two tabs no longer carry the same one.
    ``columns`` is the combined tab's -- sequence first, then the other
    fifteen, then ``type``, then the hidden ``Line ID`` -- and
    ``source_columns`` is the input's own, which the full copy reproduces
    unchanged. Keeping one for both was possible while the combined tab was a
    prefix of the input; it stopped being true the moment a column moved and two
    derived ones were added.
    """

    columns: tuple[str, ...]
    combined_rows: tuple[tuple[object, ...], ...]
    all_rows: tuple[tuple[object, ...], ...]
    processed: int
    combined: int
    not_combined: int
    #: The input's headers, in the input's order. Defaulted so a caller that
    #: built one of these by hand before the split still works.
    source_columns: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not self.source_columns:
            object.__setattr__(self, "source_columns", self.columns)

    @property
    def groups(self) -> int:
        return len(self.combined_rows)


#: The sheets that hold a flat Equipment Matrix, in the order they are tried.
#: Step 1 writes ``Equipment Matrix``; this module's own output carries the same
#: records on :data:`FULL_TAB`, so combining a Step 2 workbook reproduces the
#: result rather than refusing -- Step 3 is handed one of the two shapes
#: depending on where in the chain it is called, and must not care which.
SOURCE_TABS: Final = ("equipment matrix", FULL_TAB.casefold())


def _read(path: Path) -> tuple[tuple[str, ...], list[tuple[object, ...]]]:
    """§5 -- open the input once, find its sheet, read every non-blank row."""
    if not path.is_file():
        raise MatrixError(
            "E-MTX-025",
            f"No such input file: {path}",
            remediation="Check the path to the Equipment Matrix workbook.",
            context={"path": str(path)},
        )
    workbook = load_workbook(path, data_only=True, read_only=True)
    by_name = {name.strip().casefold(): name for name in workbook.sheetnames}
    wanted = next((by_name[tab] for tab in SOURCE_TABS if tab in by_name), None)
    if wanted is None:
        workbook.close()
        raise MatrixError(
            "E-MTX-020",
            f"{path.name} has no 'Equipment Matrix' sheet.",
            remediation="Step 2 reads a sheet named 'Equipment Matrix' or "
            f"'{FULL_TAB}'; the file holds {', '.join(workbook.sheetnames)}.",
            context={"path": str(path)},
        )
    sheet = workbook[wanted]
    rows = list(sheet.iter_rows(values_only=True))
    workbook.close()
    if not rows:
        raise MatrixError(
            "E-MTX-021",
            f"{path.name} sheet '{wanted}' is empty.",
            remediation="The sheet needs a header row and at least one data row.",
        )
    columns = tuple(str(cell).strip() if cell is not None else "" for cell in rows[0])
    data_rows = rows[1:]
    # A Step 2 workbook read back in (`SOURCE_TABS` allows it) carries §8's own
    # Source Record ID ahead of column one of Module 1. Strip it here, before
    # the blank-row filter runs and before anything downstream counts to
    # sixteen -- but only for the sheet that can actually carry it.
    #
    # Gated on `wanted`, not merely on the header text: a supplied matrix
    # need not follow Step 1's convention (this module already says so of
    # other columns), so an ``Equipment Matrix`` sheet whose own first column
    # happens to fold to the same key is real data, not this module's id, and
    # stripping it would misalign Module 1 the other way -- pulling column
    # seventeen in instead of pushing column sixteen out.
    #
    # Run before the blank-row filter, not after: every row on a re-ingested
    # `FULL_TAB` carries a non-blank id in column one, so filtering first
    # would keep a row blank in every *original* column -- one the first
    # pass, reading the same records without the id, would have dropped.
    is_full_tab = wanted.strip().casefold() == FULL_TAB.casefold()
    if (
        is_full_tab
        and columns
        and _header_key(columns[0]) == _header_key(SOURCE_RECORD_ID_HEADER)
    ):
        columns = columns[1:]
        data_rows = [row[1:] if row else row for row in data_rows]
    body: list[tuple[object, ...]] = [
        tuple(row) for row in data_rows if row and any(_text(cell) for cell in row)
    ]
    return columns, body


def _text(cell: object) -> str:
    """A cell as trimmed text. `None` is empty, never the string 'None'."""
    return "" if cell is None else str(cell).strip()


def _header_key(text: str) -> str:
    """A header reduced to what identifies it, for matching.

    §3.3 resolves a column by its header text and never by position, which
    makes the text load-bearing -- and a real supplied matrix carries
    ``Equipment Model Name,`` with a trailing comma. The spec has no comma, so
    honouring the typo literally would mean the tool reads that file and not
    the one the spec describes. Trailing punctuation is dropped rather than
    the comma being special-cased: the next file will have a different stray
    mark, and any of them mean the same column.
    """
    return text.strip().rstrip(",;:.").strip().casefold()


def _index(columns: tuple[str, ...], role: str, path: Path) -> int:
    """§5 -- resolve a column by header text, never by position."""
    wanted = _header_key(role)
    for position, header in enumerate(columns):
        if _header_key(header) == wanted:
            return position
    raise MatrixError(
        "E-MTX-022",
        f"{path.name} has no '{role}' column.",
        remediation="Step 2 resolves every column by header text; add the column or "
        "correct its spelling.",
        context={"headers": ", ".join(h for h in columns if h)},
    )


def combine(path: Path) -> Combined:
    """§4 to §8 -- group the matrix, and count what grouping did."""
    columns, rows = _read(path)
    key_at = tuple(_index(columns, role, path) for role in KEY_COLUMNS)
    module_one = columns[:MODULE_ONE_COLUMNS]
    descriptor_at = {
        _index(columns, role, path) for role in DESCRIPTOR_COLUMNS if role in module_one
    }

    sequence_at = _index(columns, SEQUENCE_COLUMN, path)
    drug_at = _index(columns, "Drug Name", path)
    ingredient_at = _index(columns, "Ingredient", path)

    # §4's key is spelled by `canonical`, the same function `line_id` digests,
    # so grouping and identity cannot disagree. Spelling it any other way here
    # would let two rows share a group and carry different ids, or sit in two
    # groups under one id -- either way naming a group that does not exist.
    groups: dict[tuple[str, ...], list[tuple[object, ...]]] = {}
    for row in rows:
        key = tuple(canonical(row[position]) if position < len(row) else "" for position in key_at)
        groups.setdefault(key, []).append(row)

    combined_rows = tuple(
        _merge(
            members,
            module_one,
            descriptor_at,
            sequence_at=sequence_at,
            drug_at=drug_at,
            ingredient_at=ingredient_at,
            key_at=key_at,
        )
        for members in groups.values()
    )
    in_groups = sum(len(members) for members in groups.values() if len(members) > 1)
    singles = sum(1 for members in groups.values() if len(members) == 1)

    result = Combined(
        columns=_combined_columns(columns),
        combined_rows=combined_rows,
        all_rows=tuple(rows),
        processed=len(rows),
        combined=in_groups,
        not_combined=singles,
        source_columns=columns,
    )
    _check(result)
    return result


def _combined_columns(columns: tuple[str, ...]) -> tuple[str, ...]:
    """§6.1 -- sequence first, the other fifteen in input order, then ``type``.

    Then :data:`~pharma_layout.model.lineid.LINE_ID_HEADER`, which §6.1 does not
    name: it is this package's own, written last and hidden in the file, and it
    is what a Vendor List row is matched back to this line by.

    Built from the input's own header text rather than from a list here, so a
    matrix that spells a column differently keeps its spelling in the output --
    which §3.3 requires, and which is why the reader matches on meaning rather
    than on the exact bytes.
    """
    module_one = columns[:MODULE_ONE_COLUMNS]
    wanted = _header_key(SEQUENCE_COLUMN)
    sequence = next((h for h in module_one if _header_key(h) == wanted), SEQUENCE_COLUMN)
    rest = tuple(h for h in module_one if _header_key(h) != wanted)
    return (sequence, *rest, TYPE_COLUMN, LINE_ID_HEADER)


def _merge(
    members: list[tuple[object, ...]],
    module_one: tuple[str, ...],
    descriptor_at: set[int],
    *,
    sequence_at: int,
    drug_at: int,
    ingredient_at: int,
    key_at: tuple[int, ...],
) -> tuple[object, ...]:
    """§6.2 / §6.3 / §6.4 -- one output row for one group.

    A group of one is copied through untouched. A larger group writes the shared
    value where every member agrees, and joins per member where they do not --
    except the descriptor columns, which always join, so their entries stay
    positionally aligned with each other even when two members happen to share
    a strength.

    Three sets of columns stand outside that. The sequence takes the first
    member's value alone whether or not the others agree, and ``type`` is
    derived rather than carried. The five key columns take the first member's
    too: they are what the group is *defined* by, so every member spells them
    alike -- alike to :func:`canonical`, which is not always byte for byte, and
    joining ``"Filling  Line ; Filling Line"`` into the cell the id is
    recomputed from would put the line beyond its own stamp. The line id, last,
    is derived from the group's own key, in the order :data:`KEY_COLUMNS` and
    `line_id` share.
    """
    key_positions = frozenset(key_at)
    merged: list[object] = []
    for position in range(len(module_one)):
        if position == sequence_at:
            continue
        if len(members) == 1 or position in key_positions:
            merged.append(_cell(members[0], position))
            continue
        values = [_text(_cell(member, position)) for member in members]
        if position in descriptor_at or len(set(values)) > 1:
            merged.append(DELIMITER.join(values))
        else:
            merged.append(_cell(members[0], position))

    first = members[0]
    return (
        _cell(first, sequence_at),
        *merged,
        _row_type(members, drug_at=drug_at, ingredient_at=ingredient_at),
        line_id(*(_text(_cell(first, position)) for position in key_at)),
    )


def _row_type(
    members: list[tuple[object, ...]], *, drug_at: int, ingredient_at: int
) -> str:
    """§6.4 -- what a combined line covers, in one token.

    ``C`` where the line spans more than one drug or more than one ingredient:
    a machine several products share, and therefore the row a cleaning-
    validation reviewer has to look at. ``S`` for a standalone record, ``S-M``
    where several records merged but all belong to one drug and one ingredient
    -- the same machine used at several steps of one product, which shares
    nothing with anybody.

    Scoped to one option and one equipment selection, because §4's key
    includes both: the same operation can be shared under one tier and
    standalone under another, and the flag has to say so per tier.
    """
    drugs = {_text(_cell(member, drug_at)) for member in members}
    ingredients = {_text(_cell(member, ingredient_at)) for member in members}
    if len(drugs) > 1 or len(ingredients) > 1:
        return TYPE_SHARED
    return TYPE_SINGLE if len(members) == 1 else TYPE_MERGED


def _cell(row: tuple[object, ...], position: int) -> object:
    return row[position] if position < len(row) else ""


def _check(result: Combined) -> None:
    """§8 -- the two counts must partition every record read."""
    if result.combined + result.not_combined != result.processed:
        raise MatrixError(
            "E-MTX-023",
            f"{result.combined} combined + {result.not_combined} not combined "
            f"does not equal {result.processed} processed.",
            remediation="Every record belongs to exactly one group; a record counted "
            "twice or not at all means the grouping key was built inconsistently.",
        )


def sheets(result: Combined, *, rules: Mapping[str, Any] | None = None) -> tuple[Sheet, ...]:
    """The three tabs, in §3.2's order.

    §8 -- :data:`FULL_TAB` leads with a Source Record ID, one per row and
    unique, ahead of every original column in original order. Tab 1 cites a
    requirement's source rows by this id instead of by drug name, so the
    column has to exist before anything can point at it.

    **Tab 1 is the plant equipment register (§7), not the drug-level combined
    tab.** ``result.combined_rows`` is still computed and still read -- Step 3
    sizes machines from it and §8's two counts are derived from the same
    grouping -- but it is no longer *emitted*. What ships is one row per
    requirement per Option, carrying no product identity at all (A3).

    So :data:`MODULE_ONE_COLUMNS`, :data:`DESCRIPTOR_COLUMNS` and the per-member
    joining in :func:`combine` are all still live, and none of them describes any
    tab of this workbook any more. They build the drug-level rows Step 3 reads
    from the returned :class:`Combined`, and they retire with Step 3's drug-level
    path, not here. Reading them as Tab 1's layout is the mistake this paragraph
    exists to stop.

    The line identity goes with them. Tab 1 used to carry a hidden ``Line ID``
    for Step 3 to copy; §7 fixes 32 columns and none of them is one, and §8
    forbids adding one to Tab 2 -- so the identity is *derived* on both sides now
    rather than stored on either, from §4's five columns under ``canonical``.
    :func:`model.vendorjoin._distinct_lines` is the other side of that equality.

    ``rules`` is §6's normalisation pack. It defaults to none because most
    callers of this function are tests and readers that do not resolve a
    configuration, and a required argument would have every one of them invent
    an empty pack anyway. A caller that ships a workbook must pass the real one:
    without it §6.1 leaves an uncorrected SIP requirement standing, which is a
    file that looks finished and states the wrong GMP requirement.
    """
    for title in (COMBINED_TAB, FULL_TAB, SUMMARY_TAB):
        if len(title) > _MAX_SHEET_NAME:
            raise MatrixError(
                "E-MTX-024",
                f"Sheet name {title!r} is {len(title)} characters.",
                remediation=f"Excel refuses to open a workbook whose sheet name runs "
                f"past {_MAX_SHEET_NAME} characters (§3.2).",
            )
    record_ids = source_record_ids(result.all_rows)
    index = {name: position for position, name in enumerate(result.source_columns)}
    plant, normalisations = plant_register(result.all_rows, index, record_ids, rules or {})
    return (
        Sheet(
            title=COMBINED_TAB,
            columns=PLANT_COLUMNS,
            rows=[list(row) for row in plant],
        ),
        Sheet(
            title=FULL_TAB,
            columns=(SOURCE_RECORD_ID_HEADER, *result.source_columns),
            rows=[
                [record_id, *row]
                for record_id, row in zip(record_ids, result.all_rows, strict=True)
            ],
        ),
        Sheet(
            title=SUMMARY_TAB,
            columns=("Metric", "Count"),
            rows=summary_rows(result, plant=plant, normalisations=normalisations),
        ),
    )


def write_sheets(built: Sequence[Sheet], path: Path) -> Path:
    """Write tabs already built, and return the path.

    The bytes-on-disk half of a release, and deliberately not the whole of one.
    §10 makes writing a Step 2 workbook conditional -- "Run A1-A13 in memory ...
    before writing", "do not release PASS until corrected" -- so what a caller
    should reach for is
    :func:`~pharma_layout.matrix.release.write_release`, which judges the tabs
    and then calls this with the same objects it judged.

    This took the name `write_combined` while there was nothing to judge, which
    made the ungated writer the obvious one to call. The gate lives a module
    above (`matrix.assertions` reads this module's tab names, so the dependency
    only runs one way), and the plainest name now belongs to the gated call.
    """
    path.write_bytes(serialize_workbook(workbook_of(built)))
    return path


def group_sizes(result: Combined) -> Counter[int]:
    """How many groups held one member, two, and so on -- for the appendix."""
    return Counter(
        len(str(row[0]).split(DELIMITER)) if isinstance(row[0], str) else 1
        for row in result.combined_rows
    )
