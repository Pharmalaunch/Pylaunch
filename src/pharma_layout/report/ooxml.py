"""Deterministic serialisation for the Office Open XML formats.

An ``.xlsx`` and a ``.docx`` are both a ZIP of XML, and the two things that make
either one non-deterministic are the same:

* every ZIP member is stamped with ``time.localtime()``, so the bytes move with
  the wall clock *and* the host time zone; and
* a build time reaches ``docProps/core.xml`` -- openpyxl overwrites ``modified``
  with ``utcnow()`` at save, and any writer that sets a real date leaks it there.

The determinism suite compares the bytes on disk, so both registers and the
schematic document have to be normalised the way the SVG already is. It is done
once, here, rather than asked of every writer:

* the archive is repacked with a fixed 1980-01-01 timestamp and a fixed
  create-system on every member, so neither the clock nor the OS reaches it; and
* the ``dcterms:created`` / ``dcterms:modified`` instants inside
  ``docProps/core.xml`` are rewritten to that same fixed time.

Members are re-emitted in sorted name order, an ordering that does not depend on
the writing library's internal walk. The member *content* the libraries emit is
already identical across hash seed, time zone and locale -- measured, not assumed
-- so nothing else is touched.
"""

from __future__ import annotations

import io
import re
import zipfile
from datetime import UTC, datetime
from typing import Final

__all__ = ["EPOCH_DT", "normalize_zip"]

#: The one instant every timestamp in an archive is pinned to. 1980-01-01 is the
#: earliest a ZIP date field can express, so it reads unmistakably as "not a real
#: build time" rather than as a plausible-but-wrong one a reader might act on.
_EPOCH_ZIP: Final = (1980, 1, 1, 0, 0, 0)
_EPOCH_W3C: Final = "1980-01-01T00:00:00Z"

#: A serialiser that sets document properties uses this so ``created`` carries no
#: real date to begin with; ``modified`` is pinned by the core.xml rewrite below
#: regardless, because openpyxl overwrites it at save.
EPOCH_DT: Final = datetime(1980, 1, 1, tzinfo=UTC)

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


def normalize_zip(data: bytes) -> bytes:
    """Repack an OOXML archive so its bytes are a function of its content alone."""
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
