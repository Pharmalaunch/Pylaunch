"""Whether this installation can actually run, asked one library at a time.

The launchers used to decide by importing :mod:`pharma_layout`, which is a
version string and nothing else -- it succeeds on an environment where pandas
never finished downloading and scipy is a directory of half-written files. The
answer to "is it installed?" was therefore yes on installations that could not
read a workbook, and the failure surfaced minutes later as a traceback in front
of somebody who had been told everything was ready.

So the question is asked of the dependencies themselves, and the list comes
from the installed distribution's own metadata rather than from a copy kept
here. A copy is a list that goes stale the first time ``pyproject.toml``
changes, in the one place where being out of date means telling a person their
machine is fine when it is not.
"""

from __future__ import annotations

import importlib
from collections.abc import Iterator
from dataclasses import dataclass
from importlib import metadata

__all__ = ["Missing", "check", "required"]

#: Distributions whose import name is not their package name. Small today and
#: expected to stay small; anything absent from here is imported under its own
#: name with hyphens turned into underscores, which is the usual convention.
_IMPORT_NAME: dict[str, str] = {"python-docx": "docx"}

_DISTRIBUTION = "pharma-layout"


@dataclass(frozen=True, slots=True)
class Missing:
    """One dependency that is declared but cannot be imported."""

    distribution: str
    module: str
    reason: str


def required() -> tuple[tuple[str, str], ...]:
    """Every runtime dependency, as ``(distribution, module)`` pairs.

    Read from the installed metadata, so this cannot disagree with what was
    installed. Optional extras are skipped: a marker means the requirement
    applies only under some condition, and ``dev`` tools are not needed to draw
    a floor plan.
    """
    out: list[tuple[str, str]] = []
    for raw in metadata.requires(_DISTRIBUTION) or ():
        requirement, _, marker = raw.partition(";")
        if "extra ==" in marker:
            continue
        name = requirement.split("[")[0].split(">")[0].split("<")[0].split("=")[0].strip()
        if not name:
            continue
        out.append((name, _IMPORT_NAME.get(name, name.replace("-", "_"))))
    return tuple(sorted(set(out)))


def check() -> Iterator[Missing]:
    """Import each dependency, yielding the ones that do not arrive.

    Imported rather than looked up in the metadata a second time. A
    distribution can be *recorded* as installed and still be unusable -- a
    partial download, a wheel built for another architecture, a native
    extension whose own dependency is missing -- and every one of those is a
    successful metadata lookup and a failed import.
    """
    for distribution, module in required():
        try:
            importlib.import_module(module)
        except Exception as exc:  # noqa: BLE001 - any failure is a failure
            yield Missing(distribution, module, f"{type(exc).__name__}: {exc}")
