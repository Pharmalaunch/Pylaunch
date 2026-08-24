"""Where a bound instruction revision lives, and what identifies it.

Content-addressed, so "is this the script we ran under?" is settled by a digest
rather than by a filename and somebody's memory. Uploading the same bytes twice
yields one revision, not two copies with different names.

**Nothing here reads a clock.** §1c of the Step 5 script bans a wall-clock
dependency outright -- "contemporaneity is expressed as the immutability of the
record" -- and `tests/test_static_guards.py` bans a clock inside a stage. The
timestamp is an argument, stamped by the layer that has a request in its hand.

**Reading creates nothing.** A session directory that predates this feature has
no `instructions/` tree, and asking it which revision is bound must answer
rather than start writing. That is also why an unbound slot falls back to the
extraction shipped in the wheel: a fresh install should report the committed
revision, never "unknown".

**A bind is machine-local.** This lives under the session root, while the
extraction the code's `§`-references point into is the committed one. Promoting
a bound revision into the repository is a deliberate export, not a side effect
-- see `pharmalayout instructions export`.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from pharma_layout.errors import InstructionError
from pharma_layout.instructions.diff import sections
from pharma_layout.instructions.extract import to_markdown
from pharma_layout.instructions.registry import identify, slot

__all__ = ["DIRECTORY", "InstructionStore", "Revision"]

#: Under the session root, beside the run directories.
DIRECTORY: Final = "instructions"

#: Enough of the digest to be unambiguous in a UI and in a filename, and short
#: enough to read aloud. The full digest is recorded beside it.
_SHORT: Final = 12

#: How a revision reached the reader. `bound` was uploaded here; `packaged` is
#: the extraction committed with the code; `unbound` means neither exists, which
#: today is true only of the SOP set.
SOURCE_BOUND: Final = "bound"
SOURCE_PACKAGED: Final = "packaged"
SOURCE_UNBOUND: Final = "unbound"


@dataclass(frozen=True, slots=True)
class Revision:
    """One revision of one script, and what a reviewer needs to know about it."""

    slot_id: str
    revision: str
    sha256: str
    filename: str
    bytes: int
    bound_at: dt.datetime | None
    sections: int
    #: Which slot the document itself looks like it belongs to. Differs from
    #: `slot_id` when somebody uploaded into the wrong row.
    looks_like: str | None
    source: str
    markdown: str

    @property
    def is_bound(self) -> bool:
        return self.source == SOURCE_BOUND

    @property
    def misfiled(self) -> bool:
        """Bound somewhere its own opening does not claim to belong."""
        return self.looks_like is not None and self.looks_like != self.slot_id

    def summary(self) -> dict[str, object]:
        """The shape the page and the CLI both render."""
        return {
            "slot": self.slot_id,
            "revision": self.revision,
            "filename": self.filename,
            "bytes": self.bytes,
            "bound_at": self.bound_at.isoformat() if self.bound_at else "",
            "sections": self.sections,
            "source": self.source,
            "looks_like": self.looks_like or "",
            "misfiled": self.misfiled,
        }


@dataclass(frozen=True, slots=True)
class InstructionStore:
    """The bound revisions under one session root."""

    root: Path

    # ------------------------------------------------------------------ paths
    @property
    def base(self) -> Path:
        return self.root / DIRECTORY

    def _slot_dir(self, slot_id: str) -> Path:
        slot(slot_id)  # raises with the six names if it is not one of them
        return self.base / slot_id

    # ------------------------------------------------------------------ write
    def bind(
        self, slot_id: str, data: bytes, *, filename: str, at: dt.datetime
    ) -> Revision:
        """Store `data` as this slot's bound revision and return it.

        Content-addressed: identical bytes return the existing revision without
        writing a second copy, so re-uploading the file you already have is a
        no-op rather than a new entry to explain.
        """
        markdown = (
            data.decode("utf-8")
            if filename.lower().endswith(".md")
            else to_markdown(data, source_name=filename, modified=at)
        )
        digest = hashlib.sha256(data).hexdigest()
        revision = digest[:_SHORT]
        home = self._slot_dir(slot_id) / revision
        record = Revision(
            slot_id=slot_id,
            revision=revision,
            sha256=digest,
            filename=filename,
            bytes=len(data),
            bound_at=at,
            sections=len(sections(markdown)),
            looks_like=identify(markdown),
            source=SOURCE_BOUND,
            markdown=markdown,
        )
        if not home.exists():
            home.mkdir(parents=True, exist_ok=True)
            suffix = ".md" if filename.lower().endswith(".md") else ".docx"
            (home / f"original{suffix}").write_bytes(data)
            (home / "extracted.md").write_text(markdown, encoding="utf-8")
            (home / "meta.json").write_text(
                json.dumps(record.summary(), indent=2, sort_keys=True) + "\n",
                encoding="utf-8",
            )
        self._point_at(slot_id, revision)
        return record

    def rebind(self, slot_id: str, revision: str) -> Revision:
        """Make a revision already in the store the bound one again.

        A bad upload should not send somebody hunting for the previous file.
        """
        home = self._slot_dir(slot_id) / revision
        if not (home / "meta.json").is_file():
            raise InstructionError(
                "E-INS-010",
                f"{slot_id} has no revision {revision!r} in this session's store.",
                remediation="Run `pharmalayout instructions list` to see the revisions held.",
            )
        self._point_at(slot_id, revision)
        return self.read(slot_id, revision)

    def _point_at(self, slot_id: str, revision: str) -> None:
        directory = self._slot_dir(slot_id)
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "bound.json").write_text(
            json.dumps({"revision": revision}, indent=2) + "\n", encoding="utf-8"
        )

    def stamp(self, slot_id: str) -> str:
        """What a run under this slot should record as its instruction revision.

        Empty when the slot is running on the extraction committed with the
        build, which is the ordinary case and is already identified by
        `meta.spec_version`. A digest here therefore means one thing only:
        somebody bound a document on this machine, and this artifact came from
        it.
        """
        bound = self.bound(slot_id)
        return bound.revision if bound.is_bound else ""

    # ------------------------------------------------------------------- read
    def read(self, slot_id: str, revision: str) -> Revision:
        """One stored revision, by its digest."""
        home = self._slot_dir(slot_id) / revision
        meta_path = home / "meta.json"
        if not meta_path.is_file():
            raise InstructionError(
                "E-INS-011",
                f"{slot_id} revision {revision!r} is not in this session's store.",
                remediation="Run `pharmalayout instructions list` to see the revisions held.",
            )
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        # Read as the types `summary()` wrote, never through `str(x or "")`:
        # `nan` is truthy, so that idiom turns a missing number into the literal
        # "nan". `tests/test_static_guards.py` bans it repo-wide.
        stamp = meta.get("bound_at")
        looks_like = meta.get("looks_like")
        return Revision(
            slot_id=slot_id,
            revision=revision,
            sha256=str(meta.get("sha256", "")),
            filename=str(meta.get("filename", "")),
            bytes=int(meta.get("bytes", 0)),
            bound_at=dt.datetime.fromisoformat(stamp) if isinstance(stamp, str) and stamp else None,
            sections=int(meta.get("sections", 0)),
            looks_like=looks_like if isinstance(looks_like, str) and looks_like else None,
            source=SOURCE_BOUND,
            markdown=(home / "extracted.md").read_text(encoding="utf-8"),
        )

    def revisions(self, slot_id: str) -> tuple[Revision, ...]:
        """Every revision held for this slot, newest binding last."""
        directory = self._slot_dir(slot_id)
        if not directory.is_dir():
            return ()
        held = sorted(p.name for p in directory.iterdir() if (p / "meta.json").is_file())
        return tuple(self.read(slot_id, revision) for revision in held)

    def bound(self, slot_id: str) -> Revision:
        """What governs this slot right now: an upload, the wheel, or nothing."""
        record = slot(slot_id)
        pointer = self._slot_dir(slot_id) / "bound.json"
        if pointer.is_file():
            revision = str(json.loads(pointer.read_text(encoding="utf-8")).get("revision", ""))
            if revision and (self._slot_dir(slot_id) / revision / "meta.json").is_file():
                return self.read(slot_id, revision)

        packaged = record.packaged()
        if packaged is None:
            return Revision(
                slot_id=slot_id,
                revision="",
                sha256="",
                filename="",
                bytes=0,
                bound_at=None,
                sections=0,
                looks_like=None,
                source=SOURCE_UNBOUND,
                markdown="",
            )
        digest = hashlib.sha256(packaged.encode("utf-8")).hexdigest()
        return Revision(
            slot_id=slot_id,
            revision=digest[:_SHORT],
            sha256=digest,
            filename=f"{record.script_stem}.md",
            bytes=len(packaged.encode("utf-8")),
            bound_at=None,
            sections=len(sections(packaged)),
            looks_like=identify(packaged),
            source=SOURCE_PACKAGED,
            markdown=packaged,
        )
