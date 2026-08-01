"""Deterministic ``.xlsx`` serialisation.

An Office spreadsheet is a ZIP of XML, and two things in what openpyxl writes are
not a function of the model alone:

* every ZIP member is stamped with ``time.localtime()``, so the bytes move with
  the wall clock *and* the host time zone; and
* the workbook's ``modified`` property is overwritten with ``utcnow()`` at save,
  regardless of what the caller set -- ``created`` is respected, ``modified`` is
  not.

Either one makes the same job produce different bytes on two runs, and the
determinism suite compares the bytes on disk -- so File 1 has to be normalised
the way the SVG already is. Both are closed here, at the one serialisation
point, rather than asked of every writer:

* the archive is repacked with a fixed 1980-01-01 timestamp and a fixed
  create-system on every member, so neither the clock nor the OS reaches it; and
* the ``dcterms:created`` / ``dcterms:modified`` instants inside
  ``docProps/core.xml`` are rewritten to that same fixed time, closing the one
  openpyxl overwrites after the property is set.

The member *content* openpyxl emits is already identical across hash seed, time
zone and locale -- measured against the two probes this module was written from,
not assumed -- so nothing else is touched. Members are re-emitted in sorted name
order, which is an ordering that does not depend on openpyxl's internal walk.
"""

from __future__ import annotations

import io
import re
import zipfile
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Final

from openpyxl import Workbook
from openpyxl.styles import Font

from pharma_layout.errors import ReportError

__all__ = ["Sheet", "serialize_workbook", "workbook_of", "write_workbook"]

#: The one instant every timestamp in the archive is pinned to. 1980-01-01 is
#: the earliest a ZIP date field can express, so it reads unmistakably as "not a
#: real build time" rather than as a plausible-but-wrong one a reader might act
#: on.
_EPOCH_ZIP: Final = (1980, 1, 1, 0, 0, 0)
_EPOCH_W3C: Final = "1980-01-01T00:00:00Z"
_EPOCH_DT: Final = datetime(1980, 1, 1, tzinfo=UTC)

_CORE: Final = "docProps/core.xml"
#: Rewrites whatever W3CDTF instant sits inside a created/modified element,
#: keeping the tags and their attributes and replacing only the text between
#: them. Anchored on the element names so no other date in the archive is touched.
_CORE_TIME: Final = re.compile(
    r"(<dcterms:(?:created|modified)\b[^>]*>)[^<]*(</dcterms:(?:created|modified)>)"
)
#: A fixed compression level, so the bytes do not ride on a zlib default that a
#: runtime upgrade could move.
_LEVEL: Final = 6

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
    """

    title: str
    columns: Sequence[str]
    rows: Sequence[Sequence[object]]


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
    if default is not None:
        wb.remove(default)
    return wb


def serialize_workbook(wb: Workbook) -> bytes:
    """The workbook as deterministic bytes, ready to write or hash."""
    _pin_properties(wb)
    raw = io.BytesIO()
    wb.save(raw)
    return _normalise(raw.getvalue())


def write_workbook(wb: Workbook, path: Path) -> None:
    """Serialise deterministically and write to ``path``."""
    path.write_bytes(serialize_workbook(wb))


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
    props.created = _EPOCH_DT
    props.modified = _EPOCH_DT


def _normalise(data: bytes) -> bytes:
    out = io.BytesIO()
    with (
        zipfile.ZipFile(io.BytesIO(data)) as src,
        zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as dst,
    ):
        for name in sorted(src.namelist()):
            payload = src.read(name)
            if name == _CORE:
                payload = _fix_core_time(payload)
            info = zipfile.ZipInfo(name, date_time=_EPOCH_ZIP)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.create_system = 0
            info.external_attr = 0
            dst.writestr(info, payload, compresslevel=_LEVEL)
    return out.getvalue()


def _fix_core_time(payload: bytes) -> bytes:
    """Pin both timestamps inside ``docProps/core.xml`` to the fixed epoch."""
    text = payload.decode("utf-8")
    return _CORE_TIME.sub(rf"\g<1>{_EPOCH_W3C}\g<2>", text).encode("utf-8")
