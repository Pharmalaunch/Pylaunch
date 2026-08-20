"""Moving an existing vendor cache onto §6's cluster key, once.

The keys either side of this are built from different things -- the old one from
five fields including Dosage Form, the new one from §6's seven compatibility
axes plus the Option -- so nothing about the key text can be converted. What
converts is the *requirement*: Stage 1's reader gives every requirement both a
cluster and, through its Source Record IDs into Tab 2, the drug-level context
the old key was built from. An entry filed under that context belongs to that
requirement's cluster.

**Nothing is invented on the way across.** An entry carried over keeps exactly
the fields it had, which for the tracked cache is nine of the twenty the schema
now names, and no evidence level at all. §16's A4 will fail on those rows, which
is the true report: the model that answered was never asked where its figures
came from, and stamping a level onto them here would manufacture the audit trail
that assertion exists to check for.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from pharma_layout.matrix.plantsource import read_plant
from pharma_layout.vendor.clusters import cluster_of
from pharma_layout.vendor.options import context_for

__all__ = ["MigrationReport", "migrate"]


@dataclass(frozen=True, slots=True)
class MigrationReport:
    """What crossed, and what did not."""

    carried: int
    #: Old keys that name no requirement of this matrix -- answers for a plant
    #: this workbook does not describe.
    stranded: tuple[str, ...]
    #: Requirements whose old key the cache never held. Not a failure: they were
    #: never answered, and the fill will ask them.
    unreachable: tuple[str, ...]


def migrate(cache: Path, em2: Path, out: Path) -> MigrationReport:
    """Re-file every entry this matrix can place, and report the rest.

    Written to ``out`` rather than over ``cache``: the old keys cannot be
    re-derived once they are gone, so a migration that edits its input has no
    undo.
    """
    legacy = json.loads(cache.read_text("utf-8")) if cache.is_file() else {}
    source = read_plant(em2)

    moved: dict[str, object] = {}
    placed: set[str] = set()
    unreachable: list[str] = []
    for requirement in source.requirements:
        context = context_for(source, requirement)
        if context is None or context.key not in legacy:
            unreachable.append(requirement.rid)
            continue
        placed.add(context.key)
        moved.setdefault(cluster_of(requirement).key, legacy[context.key])

    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        json.dumps(moved, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return MigrationReport(
        carried=len(moved),
        stranded=tuple(sorted(set(legacy) - placed)),
        unreachable=tuple(sorted(set(unreachable))),
    )
