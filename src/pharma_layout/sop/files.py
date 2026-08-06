"""What each file of the SOP set is called, and the map between them.

§0.1 splits the manual into Volume 0 and one file per drug, and §2.3 requires a
Section Index -- Drug Name to Section letter to file -- *"generated
programmatically, never hand-typed"*. This module is the one place the names are
formed, so the index and the files on disk cannot disagree: the index is built
from the same function that names them.

The names carry the project the way every other artifact in this build does, and
the Section letter and the drug come first so a folder of two hundred booklets
sorts into Section order rather than into whatever order the client name gives.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from pharma_layout.config.resolved import ResolvedConfig
from pharma_layout.naming import artifact_name, name_token

__all__ = ["BookletFile", "booklet_files", "booklet_name", "volume0_name"]


@dataclass(frozen=True, slots=True)
class BookletFile:
    """One per-drug Section, and the file it is written to."""

    section: str
    drug: str
    filename: str


def volume0_name(config: ResolvedConfig) -> str:
    """Volume 0's filename."""
    return artifact_name(config, "volume0", ".docx")


def booklet_name(config: ResolvedConfig, section: str, drug: str) -> str:
    """One per-drug Section file's name: Section letter, drug, project, revision.

    Built from :func:`~pharma_layout.naming.artifact_name`'s stem so the project
    tokens and the revision suffix are the ones every other artifact carries,
    with the Section letter and the drug spliced into the stem -- which is what
    makes a directory listing read as the Section Index.
    """
    stem = f"SECTION_{name_token(section)}_{name_token(drug)}"
    tail = artifact_name(config, "booklet", ".docx")
    return f"{stem}_{tail.removeprefix('SECTION_')}"


def booklet_files(config: ResolvedConfig, sections: dict[str, str]) -> tuple[BookletFile, ...]:
    """The Section Index: every drug, its letter, and the file it lives in.

    ``sections`` maps drug name to Section letter. Sorted by letter, which is
    order of first appearance in the matrix and therefore the order §0.1 letters
    them in.
    """
    return tuple(
        BookletFile(section=letter, drug=drug, filename=booklet_name(config, letter, drug))
        for drug, letter in sorted(sections.items(), key=lambda pair: pair[1])
    )


def written_files(out_dir: Path) -> tuple[str, ...]:
    """Every SOP file actually on disk, for the gate that compares the two."""
    return tuple(sorted(path.name for path in out_dir.glob("*.docx")))
