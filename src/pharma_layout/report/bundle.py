"""Several artifacts as one archive, without breaking the determinism contract.

Twelve planning documents downloaded one chip at a time is twelve clicks and a
Downloads folder nobody can tell apart afterwards. They are one deliverable, so
they should arrive as one file.

**A zip is an artifact too.** Every other archive this package writes -- every
``.docx`` and ``.xlsx``, which are zips -- is repacked so its bytes are a
function of its content alone: members in sorted order, a fixed timestamp, a
pinned compression level. A bundle that skipped that would be the one output in
the package whose bytes moved between two identical runs, and it would move for
the least interesting reason: the minute somebody pressed the button.

So the epoch and the level are borrowed from
:mod:`~pharma_layout.report.ooxml` rather than restated. There is one answer to
"what makes an archive reproducible here", and it lives beside the code that
first needed it.

**The members are not recompressed.** A ``.docx`` is already deflated, and
deflating it again costs time to make it very slightly larger. Stored, the
bundle's bytes are its members' bytes -- which is also what makes the archive's
determinism follow from theirs rather than from anything this module does.
"""

from __future__ import annotations

import io
import zipfile
from collections.abc import Sequence
from pathlib import Path

from pharma_layout.errors import ReportError
from pharma_layout.report.ooxml import EPOCH_ZIP, MEMBER_ATTR

__all__ = ["bundle"]


def bundle(files: Sequence[Path]) -> bytes:
    """Pack ``files`` into one archive whose bytes depend only on their contents.

    Members are written under their base names, in sorted order, so the archive
    is a set rather than a sequence -- two callers listing the same files in
    different orders get the same bytes.

    Two files with one base name would silently collide, one overwriting the
    other inside the archive, and a reader would find eleven documents where
    twelve were promised. That is refused rather than resolved: renaming one
    would be this module inventing a name for somebody else's artifact.
    """
    if not files:
        raise ReportError(
            "E-RPT-040",
            "Nothing to bundle.",
            remediation="Ask for an archive of at least one artifact.",
        )
    by_name: dict[str, Path] = {}
    for path in files:
        seen = by_name.get(path.name)
        if seen is not None and seen != path:
            raise ReportError(
                "E-RPT-041",
                f"Two different files are both called {path.name!r}.",
                remediation="A bundle stores members by base name, so the two would "
                "collide. Bundle them separately, or give one a distinct name.",
                context={"first": str(seen), "second": str(path)},
            )
        by_name[path.name] = path

    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_STORED) as archive:
        for name in sorted(by_name):
            info = zipfile.ZipInfo(name, date_time=EPOCH_ZIP)
            info.compress_type = zipfile.ZIP_STORED
            # Neither the writing platform nor the source file's permissions may
            # reach the archive: both are facts about this machine, and an
            # archive that carried them would differ between two machines
            # running the same input.
            info.create_system = 0
            info.external_attr = MEMBER_ATTR
            archive.writestr(info, by_name[name].read_bytes())
    return out.getvalue()
