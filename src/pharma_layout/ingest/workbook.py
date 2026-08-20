"""Reading the Equipment Matrix.

Three decisions do most of the work here.

**``keep_default_na=False, na_filter=False, dtype=str``.** This single call
signature is the root fix for the data-loss defect. pandas' default NA set
includes the string ``"N/A"``, so a cell where someone wrote *no differential
pressure applies* arrives as ``float('nan')`` and becomes indistinguishable from
an empty cell. Reading everything as text keeps the distinction, and
:mod:`pharma_layout.text` classifies it afterwards.

**The sheet is chosen by header content, never by index.** Sheet 0 is a
``Basis`` tab in one supplied workbook and a ``Comparison`` tab in another;
reading it yields a five-column frame and a confusing failure three stages
later. Every worksheet is scored on how many required fields its candidate
header row matches, and the best wins.

**Blank runs terminate the read.** One supplied file declares 1,048,461 rows for
52 real ones -- Excel's full row limit, written out because of how the sheet was
saved. Trusting the declared extent turns a 27 KB file into a million-row scan.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile

import pandas as pd
from openpyxl.utils.exceptions import InvalidFileException

from pharma_layout.config.resolved import ResolvedConfig
from pharma_layout.errors import IngestError, LimitExceeded
from pharma_layout.ingest.headers import (
    FieldMap,
    FieldSpec,
    build_field_specs,
    describe_gap,
    missing_required,
    resolve_headers,
)
from pharma_layout.text import norm

__all__ = [
    "OptionCount",
    "RawRow",
    "RawTable",
    "SheetCandidate",
    "SheetChoice",
    "options_in",
    "read_matrix",
    "sheets_in",
]


@dataclass(frozen=True, slots=True)
class SheetChoice:
    """One worksheet that could be read as an Equipment Matrix, and its score."""

    name: str
    required_hits: int
    total_hits: int
    chosen: bool


@dataclass(frozen=True, slots=True)
class OptionCount:
    """One stacked equipment option, and what tells it apart from the others.

    The row count alone does not. Every option carries the same operations, so
    a chooser offering three tiers reads "177 rows, 177 rows, 177 rows" -- three
    identical labels against a decision that changes every machine, every room
    dimension and the capital cost. What differs is the automation level, so
    that is reported beside the count.
    """

    value: str
    rows: int
    #: The automation level most of this option's rows carry, or empty where the
    #: input states none. Most rather than all: a tier can hold one operation
    #: nobody builds a machine for at that grade, and naming the exception
    #: rather than the rule would describe the option by its outlier.
    character: str = ""


#: The one sheet-pick strategy with an implementation. Named so an unknown
#: value is refused rather than ignored, which is how `sharing.grouping`
#: already treats the same class of setting.
_SHEET_PICK_STRATEGY: Final = "header_quorum"

_CSV_SUFFIXES = frozenset({".csv", ".tsv", ".txt"})
_EXCEL_SUFFIXES = frozenset({".xlsx", ".xlsm", ".xltx"})


@dataclass(frozen=True, slots=True)
class RawRow:
    """One source row, keyed by canonical field name.

    Values are the raw text as read. Nothing is interpreted here -- that is the
    normalize stage's job, and keeping the two apart is what lets an ingest
    report show exactly what the file said.
    """

    index: int
    values: tuple[tuple[str, str], ...]

    def get(self, field: str) -> str | None:
        return next((v for k, v in self.values if k == field), None)

    def as_mapping(self) -> Mapping[str, str]:
        return dict(self.values)


@dataclass(frozen=True, slots=True)
class RawTable:
    """Everything read from one worksheet."""

    path: str
    sheet: str
    field_map: FieldMap
    rows: tuple[RawRow, ...]
    declared_rows: int
    skipped_blank: int
    options: tuple[str, ...]
    option_selected: str | None

    @property
    def row_count(self) -> int:
        return len(self.rows)


@dataclass(frozen=True, slots=True)
class SheetCandidate:
    """A worksheet's score, kept so a rejection can explain itself."""

    sheet: str
    header_row: int
    field_map: FieldMap
    required_hits: int
    total_hits: int

    @property
    def score(self) -> tuple[int, int]:
        return (self.required_hits, self.total_hits)


def read_matrix(
    path: Path,
    config: ResolvedConfig,
    *,
    sheet: str | None = None,
    option: str | None = None,
    aliases: Mapping[str, str] | None = None,
) -> RawTable:
    """Read one Equipment Matrix into canonical-field rows.

    ``aliases`` maps a header spelling straight to a canonical field, for the
    spellings only one file family uses. :func:`headers.columns_by_position`
    takes the same argument for the same reason, and the two behave alike: keys
    are compared case-folded, and an alias wins over the field map where both
    resolve one column. It is what lets the Step 2 master tab surrender its
    ``Source Record ID`` -- a column §8 gives that tab alone -- without adding
    it to the vocabulary every matrix in the project is read through.
    """
    chosen, rows, declared, skipped = _scan(path, config, sheet=sheet, aliases=aliases)
    options, selected = _resolve_option(rows, option, path)
    if selected is not None:
        rows = tuple(r for r in rows if r.get("option") == selected)

    return RawTable(
        path=str(path),
        sheet=chosen.sheet,
        field_map=chosen.field_map,
        rows=rows,
        declared_rows=declared,
        skipped_blank=skipped,
        options=options,
        option_selected=selected,
    )


def options_in(
    path: Path, config: ResolvedConfig, *, sheet: str | None = None
) -> tuple[OptionCount, ...]:
    """Which equipment options the workbook stacks, without choosing one.

    Asking the question separately from answering it is what lets a caller
    *offer* the choice. :func:`read_matrix` refuses to guess between stacked
    options and says so in an error, which is right for a command line -- the
    operator reruns with ``--option``. A page cannot rerun anything: it has one
    upload and a person in front of it, and an error naming three options it
    will not let them pick is a dead end.

    So the workbook is read down to its rows and no further. Nothing is
    resolved, nothing is filtered, and an empty result means the file stacks no
    options at all rather than that it has one this cannot see.
    """
    _, rows, _, _ = _scan(path, config, sheet=sheet)
    counts = Counter(value for row in rows if (value := row.get("option")))
    levels: dict[str, Counter[str]] = {value: Counter() for value in counts}
    for row in rows:
        value = row.get("option")
        if value and (level := row.get("automation_level")):
            levels[value][level] += 1
    return tuple(
        OptionCount(value=value, rows=counts[value], character=_dominant(levels[value]))
        for value in sorted(counts)
    )


def _dominant(levels: Counter[str]) -> str:
    """The automation level most rows of an option carry.

    Ties break on the level's own text so the answer is a function of the
    workbook rather than of the order its rows happened to be read in.
    """
    if not levels:
        return ""
    top = max(levels.values())
    return sorted(level for level, n in levels.items() if n == top)[0]


def sheets_in(path: Path, config: ResolvedConfig) -> tuple[SheetChoice, ...]:
    """Every worksheet that scores as an Equipment Matrix, best first.

    The pick is a *score*, not a certainty. One supplied workbook opens on a
    five-column ``Basis`` tab and another on ``Comparison``, which is why the
    sheet is chosen by header content rather than by index -- but a workbook
    carrying two plausible tables has a real answer the header scan cannot
    reach, and what resolves it there is a tie-break on sheet order.

    So the candidates are reportable. :func:`read_matrix` still picks the best
    and the CLI still overrides with ``--sheet``; this is what lets a caller
    show which one was taken and what else was on offer, rather than a reader
    discovering from the room count that the wrong table was read.
    """
    _, candidates, chosen = _candidates(path, config, sheet=None)
    return tuple(
        SheetChoice(
            name=c.sheet,
            required_hits=c.required_hits,
            total_hits=c.total_hits,
            chosen=c.sheet == chosen.sheet,
        )
        for c in sorted(candidates, key=lambda c: (-c.required_hits, -c.total_hits, c.sheet))
    )


def _candidates(
    path: Path, config: ResolvedConfig, *, sheet: str | None
) -> tuple[dict[str, pd.DataFrame], tuple[SheetCandidate, ...], SheetCandidate]:
    """Every worksheet that scores, and the one the tie-break takes.

    Split out from :func:`_scan` so the choice can be reported without being
    acted on. One implementation of the scoring rule, so a caller offering the
    alternatives cannot name a sheet the run would not read.
    """
    if not path.is_file():
        raise IngestError(
            "E-ING-001",
            f"No such file: {path}",
            remediation="Check the path to the Equipment Matrix.",
            context={"path": str(path)},
        )

    strategy = config.text("ingest.sheet_pick.strategy")
    if strategy != _SHEET_PICK_STRATEGY:
        raise IngestError(
            "E-ING-007",
            f"Unknown sheet-pick strategy {strategy!r}.",
            remediation=f"`ingest.sheet_pick.strategy` accepts {_SHEET_PICK_STRATEGY}. A "
            "strategy with no implementation must not fall through to a default, because the "
            "fallback would silently choose a different worksheet.",
            context={"strategy": strategy},
        )

    specs = build_field_specs(config)
    frames = _load_frames(path, sheet=sheet)
    scan_rows = config.integer("ingest.sheet_pick.header_scan_rows")
    quorum = config.integer("ingest.sheet_pick.min_required_hits")

    # The declared quorum, applied. It used to be read by nobody: a worksheet
    # matching a single required field became a candidate and was then chosen,
    # so `drugs.xlsx` was reported as "sheet 'Drugs' is missing 10 required
    # fields" -- pointing at a table that was never a matrix -- where the
    # quorum says plainly that no worksheet qualifies.
    candidates = tuple(
        best
        for name, frame in frames.items()
        if (best := _score_sheet(name, frame, specs, scan_rows)) is not None
        and best.required_hits >= quorum
    )
    if not candidates:
        raise IngestError(
            "E-ING-002",
            f"No worksheet in {path.name} has a header row resembling an Equipment Matrix.",
            remediation="Pass --sheet NAME to force one, or check the file is the right export.",
            context={"path": str(path), "sheets": ", ".join(frames)},
        )

    # Highest required-field count wins; ties break on total matches, then on
    # sheet order, so the choice is reproducible rather than dict-order luck.
    chosen = max(candidates, key=lambda c: (*c.score, -list(frames).index(c.sheet)))
    return frames, candidates, chosen


def _scan(
    path: Path,
    config: ResolvedConfig,
    *,
    sheet: str | None,
    aliases: Mapping[str, str] | None = None,
) -> tuple[SheetCandidate, tuple[RawRow, ...], int, int]:
    """Pick the worksheet and pull its rows -- everything before the option.

    Shared by :func:`read_matrix` and :func:`options_in` so the two cannot
    disagree about which sheet a workbook's options belong to. A second copy of
    the sheet-scoring rule would be a second answer to that question, and the
    page would offer options from a sheet the run then reads.
    """
    frames, _, chosen = _candidates(path, config, sheet=sheet)
    specs = build_field_specs(config)
    if missing_required(chosen.field_map, specs):
        raise describe_gap(chosen.field_map, specs, sheet=chosen.sheet, path=str(path))

    rows, declared, skipped = _extract_rows(
        frames[chosen.sheet], chosen, config, path, aliases=aliases
    )
    return chosen, rows, declared, skipped


def _load_frames(path: Path, *, sheet: str | None) -> dict[str, pd.DataFrame]:
    """Load every candidate worksheet as raw text.

    ``header=None`` because the header row is not always row 0 -- one supplied
    workbook has its data starting at B2 -- so the row is located by content
    afterwards rather than assumed.
    """
    suffix = path.suffix.lower()
    common: dict[str, Any] = {
        "dtype": str,
        "header": None,
        "keep_default_na": False,
        "na_filter": False,
    }
    try:
        if suffix in _CSV_SUFFIXES:
            sep = "\t" if suffix == ".tsv" else ","
            return {path.stem: pd.read_csv(path, sep=sep, encoding="utf-8-sig", **common)}
        if suffix in _EXCEL_SUFFIXES:
            # sheet_name=None asks pandas for every sheet as a mapping; a name
            # asks for one frame. Both shapes are normalised to a mapping here
            # so the caller has a single thing to score.
            loaded = pd.read_excel(path, sheet_name=sheet, **common)
            if isinstance(loaded, pd.DataFrame):
                return {sheet if sheet is not None else path.stem: loaded}
            return {str(name): frame for name, frame in loaded.items()}
    except (BadZipFile, InvalidFileException, ParseError) as exc:
        # A .xlsx is a zip of XML. Truncated, empty, or renamed-from-something-
        # else, it fails deep inside the reader with an exception that carries
        # no code and no remediation -- a bare traceback for what is simply a
        # bad file. Named explicitly rather than caught broadly: an unexpected
        # failure in the reader should still surface as the bug it is.
        raise IngestError(
            "E-ING-002",
            f"Cannot read {path.name}: the file is not a readable workbook ({exc}).",
            remediation="Open it in Excel and re-save it, or export the sheet as .csv. "
            "A file downloaded from a browser or mail client is sometimes truncated.",
            context={"path": str(path), "sheet": str(sheet), "cause": type(exc).__name__},
        ) from exc
    except ValueError as exc:
        raise IngestError(
            "E-ING-002",
            f"Cannot read {path.name}: {exc}",
            remediation="Check the sheet name, or that the file is not corrupt.",
            context={"path": str(path), "sheet": str(sheet)},
        ) from exc
    except OverflowError as exc:
        # A cell holding a number beyond the range a spreadsheet can store comes
        # back from the reader as infinity, and the converter raises while
        # deciding whether it is a whole number. OverflowError is an
        # ArithmeticError, not a ValueError, so the clause above does not catch
        # it and the traceback escaped bare -- the same shape of defect as the
        # unreadable-zip case, found by the same fuzz test.
        raise IngestError(
            "E-ING-002",
            f"Cannot read {path.name}: a cell holds a number outside the range a "
            f"spreadsheet can store ({exc}).",
            remediation="Look for a cell showing #NUM! or a value near 1E+308 -- usually a "
            "division or an exponent that ran away -- and correct or clear it, then re-save.",
            context={"path": str(path), "sheet": str(sheet), "cause": type(exc).__name__},
        ) from exc
    except OSError as exc:
        raise IngestError(
            "E-ING-001",
            f"Cannot open {path.name}: {exc.strerror}",
            remediation="Check the path and permissions.",
            context={"path": str(path)},
        ) from exc

    raise IngestError(
        "E-ING-001",
        f"Unsupported input format {suffix!r}.",
        remediation=f"Supported: {', '.join(sorted(_EXCEL_SUFFIXES | _CSV_SUFFIXES))}",
        context={"path": str(path)},
    )


def _score_sheet(
    name: str, frame: pd.DataFrame, specs: Sequence[FieldSpec], scan_rows: int
) -> SheetCandidate | None:
    """Find the best header row in one sheet, if any row looks like one."""
    required = {s.name for s in specs if s.required}
    best: SheetCandidate | None = None

    for row_index in range(min(scan_rows, len(frame))):
        headers = list(frame.iloc[row_index])
        field_map = resolve_headers(headers, specs, header_row=row_index)
        matched = set(field_map.field_names)
        candidate = SheetCandidate(
            sheet=name,
            header_row=row_index,
            field_map=field_map,
            required_hits=len(matched & required),
            total_hits=len(matched),
        )
        if candidate.required_hits and (best is None or candidate.score > best.score):
            best = candidate
    return best


def _extract_rows(
    frame: pd.DataFrame,
    chosen: SheetCandidate,
    config: ResolvedConfig,
    path: Path,
    *,
    aliases: Mapping[str, str] | None = None,
) -> tuple[tuple[RawRow, ...], int, int]:
    """Pull data rows below the header, stopping at a long blank run.

    Aliases are appended after the field map's own columns and so take
    precedence in :meth:`RawRow.get`, matching what
    :func:`headers.columns_by_position` does with the same argument. Folded on
    both sides, because a header spelling is matched folded everywhere else.
    """
    header = list(frame.iloc[chosen.header_row])
    position = {norm(h): i for i, h in enumerate(header) if norm(h)}
    columns = tuple(
        (field, position[source])
        for field, source in chosen.field_map.resolved
        if source in position
    )
    folded = {name.casefold(): at for name, at in position.items()}
    columns += tuple(
        (field, folded[spelling])
        for spelling, field in (aliases or {}).items()
        if spelling in folded
    )

    terminator = config.integer("limits.blank_run_terminator")
    max_rows = config.integer("limits.max_rows")
    max_chars = config.integer("limits.max_cell_chars")

    rows: list[RawRow] = []
    blank_run = 0
    declared = len(frame) - chosen.header_row - 1
    skipped = 0

    for offset in range(chosen.header_row + 1, len(frame)):
        raw = frame.iloc[offset]
        values = tuple(
            (field, _clamp(norm(raw.iloc[col]), max_chars))
            for field, col in columns
            if col < len(raw)
        )
        if not any(text for _, text in values):
            blank_run += 1
            skipped += 1
            if blank_run >= terminator:
                # A run this long means the real data ended; the rest is the
                # phantom extent Excel wrote out.
                break
            continue

        blank_run = 0
        rows.append(RawRow(index=offset + 1, values=values))
        if len(rows) > max_rows:
            raise LimitExceeded(
                "E-LIM-002",
                f"{path.name} has more data rows than this configuration accepts.",
                limit_key="limits.max_rows",
                limit=max_rows,
                observed=f">{max_rows}",
                context={"sheet": chosen.sheet},
            )

    return tuple(rows), declared, skipped


def _clamp(text: str, limit: int) -> str:
    """Bound a pathological cell rather than carrying it through the pipeline."""
    return text if len(text) <= limit else text[:limit]


def _resolve_option(
    rows: Sequence[RawRow], requested: str | None, path: Path
) -> tuple[tuple[str, ...], str | None]:
    """Determine which equipment option to use.

    Never auto-picks. A workbook may stack options 1/2/3 as rows, and choosing
    between them changes the equipment set, every derived room dimension and
    therefore every coordinate on the drawing. Guessing would produce a
    plausible package answering a question nobody asked.
    """
    present = sorted({value for row in rows if (value := row.get("option"))})
    if not present:
        return (), None
    if len(present) == 1:
        return tuple(present), present[0]

    if requested is None:
        counts = {value: sum(1 for r in rows if r.get("option") == value) for value in present}
        listing = "\n".join(f"    {v}   ({counts[v]} rows)" for v in present)
        raise IngestError(
            "E-ING-004",
            f"{path.name} stacks {len(present)} equipment options as rows.",
            remediation=f"Choose one with --option:\n{listing}\n"
            "  The choice changes the equipment set, and therefore every derived room "
            "dimension and every coordinate on the drawing, so it is never guessed.",
            context={"path": str(path), "options": ", ".join(present)},
        )

    match = next((v for v in present if v == requested or v.startswith(f"{requested} ")), None)
    if match is None:
        raise IngestError(
            "E-ING-004",
            f"No option {requested!r} in {path.name}.",
            remediation=f"Available: {', '.join(present)}",
            context={"requested": requested, "options": ", ".join(present)},
        )
    return tuple(present), match
