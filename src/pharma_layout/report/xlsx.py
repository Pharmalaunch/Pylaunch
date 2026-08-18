"""Deterministic ``.xlsx`` serialisation.

An Office spreadsheet is a ZIP of XML, and two things in what openpyxl writes are
not a function of the model alone: every ZIP member is stamped with
``time.localtime()``, and the workbook's ``modified`` property is overwritten
with ``utcnow()`` at save regardless of what the caller set. Both are closed by
:func:`~pharma_layout.report.ooxml.normalize_zip`, which the ``.docx`` writer
shares -- the two formats have the same two problems. What is left here is the
xlsx-specific half: turning a model into worksheets, and pinning the properties
before the archive is normalised.

The member *content* openpyxl emits is already identical across hash seed, time
zone and locale -- measured against the two probes this module was written from,
not assumed -- so nothing else is touched.
"""

from __future__ import annotations

import io
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from openpyxl import Workbook
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter

from pharma_layout.errors import ReportError
from pharma_layout.report.ooxml import EPOCH_DT, normalize_zip

__all__ = ["Sheet", "serialize_workbook", "workbook_of", "write_workbook"]

#: Excel refuses these in a sheet title, and caps the title at 31 characters. A
#: title that breaks either is a defect in the writer, not something to silently
#: mangle -- a truncated title could collide with another and lose a worksheet.
_TITLE_FORBIDDEN: Final = frozenset(r"[]:*?/\\")
_TITLE_MAX: Final = 31


@dataclass(frozen=True, slots=True)
class Sheet:
    """One worksheet: a title, a header row, and the body rows beneath it.

    ``rows`` is a sequence of rows, each a sequence of cell values in the same
    order as ``columns``. Values are written as text unless they are integers,
    which stay numeric so a spreadsheet sums them rather than concatenating.

    ``hidden`` names columns that are written but not displayed. A value a
    reader needs and a person does not: the join identity is on the row it
    identifies, where it cannot be separated from it, without appearing in a
    file somebody opens expecting the columns their specification lists.
    """

    title: str
    columns: Sequence[str]
    rows: Sequence[Sequence[object]]
    hidden: Sequence[str] = ()


def workbook_of(sheets: Iterable[Sheet]) -> Workbook:
    """Assemble a workbook, one worksheet per :class:`Sheet`, in the given order.

    The header row is written bold and frozen so it stays visible when the body
    is scrolled -- a register with three hundred rooms is read by scrolling, and
    a column heading that scrolls off the top with the first screen is a heading
    that is not there when it is needed.
    """
    materialised = list(sheets)
    if not materialised:
        raise ReportError(
            "E-RPT-001",
            "A workbook must have at least one worksheet.",
            remediation="This is a writer defect: build_file1 always emits the Room Register.",
        )
    wb = Workbook()
    default = wb.active
    for sheet in materialised:
        ws = wb.create_sheet(title=_title(sheet.title))
        ws.append(list(sheet.columns))
        for cell in ws[1]:
            cell.font = Font(bold=True)
        ws.freeze_panes = "A2"
        for row in sheet.rows:
            ws.append([_cell(value) for value in row])
        for name in sheet.hidden:
            if name not in sheet.columns:
                raise ReportError(
                    "E-RPT-002",
                    f"Sheet {sheet.title!r} cannot hide {name!r}: it has no such column.",
                    remediation="This is a writer defect. Hiding a column that is not "
                    "there hides nothing and reports nothing, which is how a column "
                    "meant to be invisible reaches a reader's screen.",
                    context={"sheet": sheet.title, "columns": ", ".join(sheet.columns)},
                )
            ws.column_dimensions[
                get_column_letter(list(sheet.columns).index(name) + 1)
            ].hidden = True
    if default is not None:
        wb.remove(default)
    return wb


def serialize_workbook(wb: Workbook) -> bytes:
    """The workbook as deterministic bytes, ready to write or hash."""
    _pin_properties(wb)
    raw = io.BytesIO()
    wb.save(raw)
    return normalize_zip(raw.getvalue())


def write_workbook(wb: Workbook, path: Path) -> Path:
    """Serialise deterministically and write to ``path``."""
    path.write_bytes(serialize_workbook(wb))
    return path


# ----------------------------------------------------------------- internals


def _title(title: str) -> str:
    bad = sorted(set(title) & _TITLE_FORBIDDEN)
    if bad or len(title) > _TITLE_MAX or not title.strip():
        forbidden = "".join(sorted(_TITLE_FORBIDDEN))
        raise ReportError(
            "E-RPT-002",
            f"Worksheet title {title!r} is not a legal Excel sheet name.",
            remediation=f"Keep it 1-{_TITLE_MAX} characters and clear of these: {forbidden}",
            context={"title": title, "length": len(title)},
        )
    return title


def _cell(value: object) -> object:
    """One cell value: integers stay numeric, everything else is text.

    ``None`` becomes the empty string rather than an empty cell so a register
    reads the same whether a value is absent or blank, and a bool is written as
    an integer's text would be -- never Python's ``True``/``False`` -- because no
    register column means a boolean literal.
    """
    if value is None:
        return ""
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, int):
        return value
    return str(value)


def _pin_properties(wb: Workbook) -> None:
    """Fix the document properties that would otherwise carry a build time."""
    props = wb.properties
    props.creator = "pharma-layout"
    props.lastModifiedBy = "pharma-layout"
    props.created = EPOCH_DT
    props.modified = EPOCH_DT
