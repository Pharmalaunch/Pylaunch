"""What each artifact is called on disk.

A delivered drawing is filed by whoever receives it, and `model.json` says
nothing about which job it belongs to. Three packages from three clients land in
one downloads folder under the same three names, and the only way to tell them
apart is to open them. So the name carries the job: what the file is, who it is
for, who drew it, and which revision.

``MODEL_ARVIND_PHARMA_P_LAKSHMI(A).json``

**The extension stays.** It is not decoration -- the web app lists artifacts by
suffix and finds the drawing with ``p.suffix == ".svg"``, so a bare stem would
empty the download list and blank the preview.

**An empty project field is skipped, not left as a gap.** A run before anyone
has filled in the project section still has to produce a usable name, and
``MODEL__(A).json`` is not one. The parts that exist are joined; the ones that
do not are absent.
"""

from __future__ import annotations

import re
from typing import Final

from pharma_layout.config.resolved import ResolvedConfig

__all__ = ["artifact_name", "name_token"]

#: Runs of anything that is not a letter or digit collapse to one separator. A
#: client is written as somebody types it -- ``Arvind Pharma Ltd.``, ``P
#: Lakshmi`` -- and a filename should not carry their punctuation. Unicode
#: letters survive: a name is not less of a name for being written in another
#: script, and every filesystem this runs on stores it.
_SEPARATORS: Final = re.compile(r"[^0-9A-Za-zÀ-ɏ]+")


def name_token(value: object) -> str:
    """One project value as a filename part, or ``""`` where there is none.

    Upper case because the whole sheet is, and a package whose drawing shouts
    and whose filename whispers looks like two different documents.
    """
    text = "" if value is None else str(value).strip()
    return _SEPARATORS.sub("_", text).strip("_").upper()


def artifact_name(config: ResolvedConfig, kind: str, suffix: str) -> str:
    """The filename for one artifact, from the project's own details.

    ``kind`` is the artifact's identity -- ``model``, ``validation``, ``file2``
    -- and is looked up rather than passed as text, so a caller cannot invent a
    fourth kind that no configuration names.
    """
    stems = config.mapping("output.artifact_stem")
    if kind not in stems:
        raise KeyError(f"no stem configured for artifact kind {kind!r}")

    parts = [str(stems[kind])]
    parts += [
        token
        for field in config.seq("output.artifact_name_fields")
        if (token := name_token(config.raw(str(field))))
    ]

    revision_field = config.raw("output.artifact_name_revision_field")
    revision = "" if revision_field is None else name_token(config.raw(str(revision_field)))
    return "_".join(parts) + (f"({revision})" if revision else "") + suffix
