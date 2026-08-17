"""Step 4 §0.2 -- equipment sharing, detected in one pass rather than by pairing.

The naive way to find shared equipment is to compare every drug against every
other. §0.2 forbids it, and the arithmetic is the reason: 200 drugs make 19,900
pairs, and a cluster of 40 drugs on one filling line makes 780 of them describing
a single machine. Grouping instead of pairing is linear, and it supports N-way
sharing natively -- three drugs on one line is one cluster, not three pairs.

**The signature is name and capacity, as §0.2 states.** Two rows naming the same
machine at the same capacity are the same machine. Two rows naming the same
machine at different capacities are two machines, which is what the capacity
column is for.

**A cluster is two or more distinct drugs.** Not two or more rows: one drug with
the same machine at three process steps is one drug's machine, and putting it in
Part III's changeover table would ask an operator to clear a line between a batch
and itself.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final

from pharma_layout.tiers.source import Row, Source

__all__ = ["Cluster", "Usage", "build_clusters"]

#: §0.3 -- above this many drugs a cluster is bracketed rather than paired. Four
#: is the section's own figure: "automatically only when a cluster has <= 4
#: shared drugs (small enough to be genuinely useful un-bracketed)".
PAIRWISE_LIMIT: Final = 4


@dataclass(frozen=True, slots=True)
class Usage:
    """One place a shared machine is used: a drug, its Section, and the step."""

    drug: str
    section: str
    sequence: int
    operation: str
    stage: str

    @property
    def reference(self) -> str:
        """How Part III's table cites the step: Section letter and sequence."""
        return f"{self.section}.{self.sequence}"


@dataclass(frozen=True, slots=True)
class Cluster:
    """One equipment signature and every drug-step that uses it."""

    cluster_id: str
    equipment_name: str
    capacity: str
    category: str
    usages: tuple[Usage, ...]

    @property
    def drugs(self) -> tuple[str, ...]:
        """The distinct drugs on this machine, in Section order."""
        seen: list[str] = []
        for usage in self.usages:
            if usage.drug not in seen:
                seen.append(usage.drug)
        return tuple(seen)

    @property
    def sections(self) -> tuple[str, ...]:
        seen: list[str] = []
        for usage in self.usages:
            if usage.section not in seen:
                seen.append(usage.section)
        return tuple(seen)

    @property
    def is_shared(self) -> bool:
        return len(self.drugs) > 1

    @property
    def pairwise_is_useful(self) -> bool:
        """§0.3 -- small enough that a full directed-pair table earns its space."""
        return len(self.drugs) <= PAIRWISE_LIMIT

    def steps_for(self, drug: str) -> tuple[Usage, ...]:
        return tuple(usage for usage in self.usages if usage.drug == drug)


def build_clusters(source: Source, option: str, sections: dict[str, str]) -> tuple[Cluster, ...]:
    """§0.2 -- one dictionary, one pass, keyed on the equipment signature.

    ``sections`` maps a drug name to its Section letter, so a usage can cite the
    step the way Part III's table does without this module deciding the
    lettering -- which belongs to the document architecture, not to the graph.
    """
    grouped: dict[tuple[str, str], list[Row]] = {}
    for row in source.for_option(option):
        if not row.equipment_name.strip():
            continue
        grouped.setdefault(row.signature, []).append(row)

    clusters: list[Cluster] = []
    for number, signature in enumerate(sorted(grouped), start=1):
        rows = grouped[signature]
        clusters.append(
            Cluster(
                cluster_id=f"C-{number:03d}",
                equipment_name=rows[0].equipment_name,
                capacity=rows[0].equipment_capacity,
                category=rows[0].equipment_category,
                usages=tuple(
                    Usage(
                        drug=row.drug,
                        section=sections.get(row.drug, "?"),
                        sequence=row.sequence,
                        operation=row.operation,
                        stage=row.stage,
                    )
                    for row in sorted(rows, key=lambda r: (sections.get(r.drug, ""), r.sequence))
                ),
            )
        )
    return tuple(clusters)


def shared_only(clusters: tuple[Cluster, ...]) -> tuple[Cluster, ...]:
    """The clusters Part III has to write a changeover clearance for."""
    return tuple(cluster for cluster in clusters if cluster.is_shared)
