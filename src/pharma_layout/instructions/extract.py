"""A governing instruction script, turned into the Markdown that is read.

Each script is committed twice: the `.docx` the author edits, and an extraction
that git can diff and `grep` can search. This module is that extraction, moved
in from `scripts/extract_script_docx.py` so the running program can perform it
on a document somebody has just uploaded rather than only on a file already sat
in `docs/`.

**Tables are rendered as tables.** The earlier extractions flattened them, which
was harmless for documents that had none -- and would have lost Step 2 §10, a
five-column table of the thirteen assertions that are that step's definition of
done.

**The upload is not trusted.** A `.docx` is a zip, and this one arrives from a
browser. The archive is inspected against its own headers before a byte is
decompressed: a member that escapes the archive root, an implausible
decompressed size or an implausible member count is refused without being read.
The old caller handed over a file the author had put there deliberately; this
one does not, and the difference is worth the fifty lines.

**The clock is an argument.** The provenance header records when the source was
last modified, which for a file on disk is its mtime and for an upload is
nothing at all. Passing it in keeps the extraction a pure function of its bytes
-- which is what lets the round-trip test compare against a committed `.md`
without depending on what `git checkout` did to a timestamp.
"""

from __future__ import annotations

import datetime as dt
import io
import zipfile
from collections.abc import Iterator
from pathlib import Path

import docx
from docx.document import Document as DocxDocument
from docx.oxml.ns import qn
from docx.table import Table, _Row
from docx.text.paragraph import Paragraph

from pharma_layout.errors import InstructionError

__all__ = [
    "MAX_MEMBERS",
    "MAX_TOTAL_UNCOMPRESSED",
    "committed_pairs",
    "header_modified",
    "header_source_name",
    "to_markdown",
]

#: Word style name -> Markdown prefix. Heading 1 maps to `##` because the Title
#: takes `#`, which is the mapping `docs/SPEC-v*.md` already record in their
#: provenance headers.
_HEADINGS = {
    "Title": "#",
    "Heading 1": "##",
    "Heading 2": "###",
    "Heading 3": "####",
    "Heading 4": "#####",
}
_BULLETS = ("List Bullet", "List Paragraph")
_NUMBERED = ("List Number",)

#: The part every `.docx` has and no other archive does. Its absence is the
#: cheapest proof that a file with the right extension is not a document.
_DOCUMENT_PART = "word/document.xml"

#: Ceilings for an archive that arrived over HTTP. Both are far above any real
#: instruction script -- the largest committed one is 180 KB across ~14 members
#: -- and far below anything that would exhaust memory.
MAX_TOTAL_UNCOMPRESSED = 256 * 1024 * 1024
MAX_MEMBERS = 2048

#: The four scripts committed as a `.docx` plus an extraction. The three
#: facility designs are deliberately absent: their Markdown is the curated
#: `docs/SPEC-v*.md`, and re-extracting them would leave two versions of one
#: document free to disagree.
_COMMITTED = (
    "step-1-equipment-matrix",
    "step-2-plant-level-combined-matrix",
    "step-3-vendor-listing",
    "step-6-planning-package",
)


def committed_pairs(repo: Path) -> list[tuple[Path, Path]]:
    """Every `(docx, md)` pair committed in this repository.

    The `.docx` stays in `docs/scripts/`, where the author edits it. The
    extraction lives in the package, because that is what ships in the wheel and
    what a fresh install falls back to when no revision has been bound.
    """
    docs = repo / "docs" / "scripts"
    extracted = repo / "src" / "pharma_layout" / "instructions" / "scripts"
    return [(docs / f"{stem}.docx", extracted / f"{stem}.md") for stem in _COMMITTED]


def _refuse(code: str, message: str, remediation: str) -> InstructionError:
    return InstructionError(code, message, remediation=remediation)


def _safe_archive(data: bytes, source_name: str) -> zipfile.ZipFile:
    """The archive, proved harmless from its own headers before anything is read.

    Every check here reads the central directory only. Nothing is decompressed
    to find out whether decompressing it is a good idea, which is the whole
    point: a bomb that has to be expanded before it is recognised has already
    won.
    """
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise _refuse(
            "E-INS-001",
            f"{source_name} is not a readable .docx: it is not a valid archive.",
            "Save the document again from Word as .docx and upload it.",
        ) from exc

    infos = archive.infolist()
    if len(infos) > MAX_MEMBERS:
        raise _refuse(
            "E-INS-002",
            f"{source_name} holds {len(infos)} members, above the {MAX_MEMBERS} a document "
            "is allowed.",
            "This does not look like an instruction script. Check the file and upload it again.",
        )

    total = sum(info.file_size for info in infos)
    if total > MAX_TOTAL_UNCOMPRESSED:
        raise _refuse(
            "E-INS-003",
            f"{source_name} decompresses to {total // (1024 * 1024)} MB, above the "
            f"{MAX_TOTAL_UNCOMPRESSED // (1024 * 1024)} MB a document is allowed.",
            "This does not look like an instruction script. Check the file and upload it again.",
        )

    for info in infos:
        name = info.filename
        pure = Path(name)
        if pure.is_absolute() or ".." in pure.parts or name.startswith(("/", "\\")):
            raise _refuse(
                "E-INS-004",
                f"{source_name} carries a member path that escapes the archive: {name!r}.",
                "Save the document again from Word as .docx and upload it.",
            )

    if _DOCUMENT_PART not in archive.namelist():
        raise _refuse(
            "E-INS-005",
            f"{source_name} has no {_DOCUMENT_PART}, so it is not a Word document.",
            "Upload the .docx itself rather than a .doc, a PDF or an archive of one.",
        )
    return archive


def _blocks(document: DocxDocument) -> Iterator[Paragraph | Table]:
    """Paragraphs and tables in document order.

    `python-docx` exposes the two as separate collections, so a naive reader
    emits every paragraph and then every table -- which puts §10's assertion
    table at the end of the file, under §12, where nothing refers to it.
    """
    body = document.element.body
    for child in body.iterchildren():
        if child.tag == qn("w:p"):
            yield Paragraph(child, document)
        elif child.tag == qn("w:tbl"):
            yield Table(child, document)


def _cell(text: str) -> str:
    """One table cell, safe to sit between pipes."""
    return " ".join(text.split()).replace("|", "\\|")


def _row(row: _Row) -> list[str]:
    """One table row, with horizontally-merged cells collapsed.

    `row.cells` yields one entry per *grid* column, so a cell spanning three
    columns comes back three times. Left alone, Step 2 §10 renders its
    "Pass condition" column twice and its HALT RULE -- a full-width merge --
    three times, which reads like the document says everything twice.
    Consecutive entries sharing an underlying `<w:tc>` are one cell.
    """
    seen: list[str] = []
    last = None
    for cell in row.cells:
        # The merge is only visible on the underlying element, so this reaches
        # for it deliberately: `python-docx` exposes no public span accessor.
        if cell._tc is last:
            continue
        last = cell._tc
        seen.append(_cell(cell.text))
    return seen


def _table(table: Table) -> list[str]:
    rows = [_row(row) for row in table.rows]
    if not rows:
        return []
    width = max(len(row) for row in rows)
    rows = [row + [""] * (width - len(row)) for row in rows]
    # A one-cell table is a callout, not a table; rendering it with a header
    # rule would invent a column heading the document does not have.
    if width == 1:
        return [f"> {rows[0][0]}" if len(rows) == 1 else "\n".join(f"> {r[0]}" for r in rows), ""]
    head, *body = rows
    return [
        "| " + " | ".join(head) + " |",
        "|" + "|".join(["---"] * width) + "|",
        *("| " + " | ".join(row) + " |" for row in body),
        "",
    ]


def _paragraph(paragraph: Paragraph) -> list[str]:
    text = " ".join(paragraph.text.split())
    if not text:
        return []
    style = paragraph.style.name if paragraph.style is not None else "Normal"
    if style in _HEADINGS:
        return ["", f"{_HEADINGS[style]} {text}", ""]
    if style in _NUMBERED:
        return [f"1. {text}"]
    if style in _BULLETS:
        return [f"- {text}"]
    return ["", text, ""]


def header_modified(markdown: str) -> dt.datetime | None:
    """The source timestamp an extraction recorded, read back out of it.

    Git does not preserve mtimes, so a fresh clone cannot reproduce a committed
    extraction from the `.docx` alone. Reading the timestamp the extraction
    itself carries is what makes the round-trip a test of the document rather
    than of what `git checkout` did to the filesystem.
    """
    for line in markdown.splitlines()[:8]:
        marker = "Source last modified:"
        if marker in line:
            stamp = line.split(marker, 1)[1].strip().removesuffix(" UTC")
            return dt.datetime.strptime(stamp, "%Y-%m-%d %H:%M").replace(tzinfo=dt.UTC)
    return None


def header_source_name(markdown: str) -> str | None:
    """The source filename an extraction recorded.

    Not always the name of the `.docx` beside it: three of the four committed
    scripts were extracted under the author's original filename and renamed
    afterwards, so the header is the only place the original survives. Reading
    it back is what lets the round-trip compare the document rather than the
    rename.
    """
    for line in markdown.splitlines()[:8]:
        marker = "Extracted from"
        if marker in line:
            return line.split(marker, 1)[1].strip()
    return None


def to_markdown(data: bytes, *, source_name: str, modified: dt.datetime | None = None) -> str:
    """The document as Markdown, with the provenance header the committed pairs use."""
    archive = _safe_archive(data, source_name)
    archive.close()

    try:
        document = docx.Document(io.BytesIO(data))
    except Exception as exc:
        raise _refuse(
            "E-INS-006",
            f"{source_name} is not a readable .docx: {exc}",
            "Save the document again from Word as .docx and upload it.",
        ) from exc

    lines: list[str] = []
    for block in _blocks(document):
        lines.extend(_table(block) if isinstance(block, Table) else _paragraph(block))

    body: list[str] = []
    for line in lines:
        if line == "" and body and body[-1] == "":
            continue
        body.append(line)

    stamp = f"{modified:%Y-%m-%d %H:%M} UTC" if modified is not None else "not recorded"
    header = (
        "<!--\n"
        f"  Extracted from {source_name}\n"
        f"  Source last modified: {stamp}\n"
        "  Generated by scripts/extract_script_docx.py -- do not edit by hand.\n"
        "  The .docx beside it in docs/scripts/ is authoritative; this is what is read.\n"
        "  Word Title/Heading 1/2 map to Markdown #/##/###; List styles to bullets;\n"
        "  tables to Markdown tables; inline formatting flattened.\n"
        "-->\n"
    )
    return header + "\n".join(body).strip() + "\n"
