#!/usr/bin/env python
"""Extract a governing instruction script from .docx to Markdown.

The instruction scripts are the specifications this tool implements, and every
`§`-reference in `src/` points into one of them. They arrive as Word documents,
which git cannot diff and `grep` cannot read -- so each one is committed twice:
the original under `docs/scripts/`, and the extraction beside it, which is what
anybody actually reads.

`docs/SPEC-v1.md`, `-v2` and `-v3` were produced this way before the script was
kept. Losing it meant a revised source could not be re-extracted the same way,
so this is that tool, written down. Its output is deterministic: the same input
produces the same bytes, and re-running it after a script is revised gives a
diff of what changed in the specification.

**Tables are rendered as tables.** The earlier extractions flattened them, which
was harmless for documents that had none -- and would have lost Step 2 §10, a
five-column table of the thirteen assertions that are that step's definition of
done.
"""

from __future__ import annotations

import argparse
import datetime as dt
import sys
from collections.abc import Iterator
from pathlib import Path

import docx
from docx.document import Document as DocxDocument
from docx.oxml.ns import qn
from docx.table import Table, _Row
from docx.text.paragraph import Paragraph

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


def markdown(path: Path, *, source_name: str | None = None) -> str:
    """The document as Markdown, with the provenance header `docs/SPEC-v*.md` use."""
    document = docx.Document(str(path))
    modified = dt.datetime.fromtimestamp(path.stat().st_mtime, tz=dt.UTC)
    lines: list[str] = []
    for block in _blocks(document):
        lines.extend(_table(block) if isinstance(block, Table) else _paragraph(block))

    body: list[str] = []
    for line in lines:
        if line == "" and body and body[-1] == "":
            continue
        body.append(line)

    header = (
        "<!--\n"
        f"  Extracted from {source_name or path.name}\n"
        f"  Source last modified: {modified:%Y-%m-%d %H:%M} UTC\n"
        "  Generated by scripts/extract_script_docx.py -- do not edit by hand.\n"
        "  The .docx beside it in docs/scripts/ is authoritative; this is what is read.\n"
        "  Word Title/Heading 1/2 map to Markdown #/##/###; List styles to bullets;\n"
        "  tables to Markdown tables; inline formatting flattened.\n"
        "-->\n"
    )
    return header + "\n".join(body).strip() + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="the .docx to extract")
    parser.add_argument("destination", type=Path, help="the .md to write")
    parser.add_argument(
        "--source-name",
        default=None,
        help="the name to record in the provenance header, if it differs from the file's",
    )
    args = parser.parse_args()
    args.destination.write_text(markdown(args.source, source_name=args.source_name))
    sys.stdout.write(f"{args.source.name} -> {args.destination}\n")


if __name__ == "__main__":
    main()
