"""Turning a governing instruction script into the Markdown that is read.

The extraction is the diffable half of every script. If it drifts, every
`§`-reference in `src/` starts pointing at a document nobody can reproduce, so
the round-trip against the committed pairs is the load-bearing test here.
"""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pytest

from pharma_layout.errors import InstructionError
from pharma_layout.instructions.extract import (
    committed_pairs,
    header_modified,
    header_source_name,
    to_markdown,
)

REPO = Path(__file__).resolve().parents[2]


class TestTheCommittedScriptsRoundTrip:
    """Re-extracting a committed `.docx` reproduces its committed `.md`.

    This is the regression that protects every `§`-reference in `src/`: it
    fails on the day the extractor changes shape, which is the day a revised
    script would silently produce a different document.
    """

    @pytest.mark.parametrize("docx_path,md_path", committed_pairs(REPO), ids=lambda p: p.name)
    def test_byte_for_byte(self, docx_path: Path, md_path: Path) -> None:
        if not docx_path.exists() or not md_path.exists():
            pytest.skip(f"{docx_path.name} has no committed pair")
        committed = md_path.read_text(encoding="utf-8")
        produced = to_markdown(
            docx_path.read_bytes(),
            source_name=header_source_name(committed) or docx_path.name,
            modified=header_modified(committed),
        )
        assert produced == committed


class TestTheUploadIsNotTrusted:
    """It reads a browser upload now, not a file the author put in `docs/`."""

    def test_a_file_that_is_not_a_zip_is_refused(self) -> None:
        with pytest.raises(InstructionError) as caught:
            to_markdown(b"this is not a docx at all", source_name="x.docx")
        assert "not a readable .docx" in str(caught.value)

    def test_a_zip_without_a_document_part_is_refused(self) -> None:
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as archive:
            archive.writestr("word/settings.xml", "<settings/>")
        with pytest.raises(InstructionError) as caught:
            to_markdown(buf.getvalue(), source_name="x.docx")
        assert "word/document.xml" in str(caught.value)

    def test_a_traversing_member_is_refused_before_it_is_read(self) -> None:
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as archive:
            archive.writestr("word/document.xml", "<document/>")
            archive.writestr("../../etc/passwd", "root")
        with pytest.raises(InstructionError) as caught:
            to_markdown(buf.getvalue(), source_name="x.docx")
        assert "member path" in str(caught.value)

    def test_a_bomb_is_refused_on_its_declared_size(self) -> None:
        """Refused from the header, never by decompressing it to find out."""
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("word/document.xml", "<document/>")
            archive.writestr("word/fat.xml", b"\0" * (400 * 1024 * 1024))
        with pytest.raises(InstructionError) as caught:
            to_markdown(buf.getvalue(), source_name="x.docx")
        assert "decompresses to" in str(caught.value)

    def test_too_many_members_is_refused(self) -> None:
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as archive:
            archive.writestr("word/document.xml", "<document/>")
            for n in range(3000):
                archive.writestr(f"word/media/{n}.bin", b"x")
        with pytest.raises(InstructionError) as caught:
            to_markdown(buf.getvalue(), source_name="x.docx")
        assert "members" in str(caught.value)
