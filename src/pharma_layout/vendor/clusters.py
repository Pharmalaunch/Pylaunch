"""Step 3 §6 -- Research Clusters.

§6 permits one candidate pool per cluster, and names seven things that must be
technically compatible before two requirements may share one: "equipment
technology/function class and sterile boundary, product-contact/MOC,
cleaning/CIP/SIP, containment, utilities and cleanroom architecture". All seven
are columns Tab 1 carries, so a cluster is a pure function of a `Requirement`.

**The "function class" is `Equipment Category`, not `Equipment Function`.**
Step 1 writes a per-operation sentence into `Equipment Function` -- e.g. "Bulk
Hold within the Intermediate Holding stage." -- which names the *operation*,
not the *class* of equipment §6 asks to cluster on. Every requirement carries a
differently-worded sentence there, so keying on it made every requirement its
own cluster: measured on `01_PHASE0_Equipment_Matrix_1.xlsx`, 90 requirements
produced 90 clusters. `Equipment Category` is the field written at class
granularity -- the same 90 requirements carry 29 distinct categories -- and is
what §6 means.

**Option is not an axis.** An earlier version of this module kept Option in the
key as a "conservative reading" of §9's NO COMPLIANCE DOWNGRADE. That was
wrong, and contradicts §6's own next sentence: "Do not perform a new discovery
search merely because Option changes unless the cached pool has no compliant
candidate for that Option/Variant." The pool is shared across Options by
design; the per-Option compliance check is not skipped, it happens
downstream -- §6: "Map the pool back to each Equipment Requirement ID and
independently test every Option/Variant against its demand and hard
requirements", which is Stage C3's hard-gate filtering of the shared pool's
candidates, not a separate pool per Option. Keeping Option in the key cost
three times the research for no compliance benefit: measured on the same file,
87 clusters with Option in the key against 29 without it.

**Automation is an axis; Option is not, and the two are not in tension.**
Option is a commercial label and §6 says not to re-search for one. Automation
is a technical property Tab 1 states on every row, and §6's own next clause is
why it belongs here: a pool may be reused across Options "unless the cached
pool has no compliant candidate for that Option/Variant". A manual downflow
booth is not a fully automated one, so a pool holding one has no candidate for
the other -- that is §6's stated exception, not a violation of its rule.

Measured before the axis was added: 29 clusters, every one of them spanning all
three automation levels, and all three Options of the plant totalling an
identical Rs 293.99 Cr. With it, 87 clusters -- three times the research, for
the reason §6 names rather than for a label.

This replaces `vendors.cache_key`, which folded five fields one of which was
Dosage Form -- product identity, and so a key that split one plant question into
one question per drug.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:  # pragma: no cover - typing only
    from pharma_layout.matrix.plantsource import PlantSource, Requirement

__all__ = ["Cluster", "cluster_of", "clusters_in"]


def _fold(value: str) -> str:
    """One axis reduced to the spelling the key compares it as."""
    return " ".join(value.split()).casefold()


@dataclass(frozen=True, slots=True)
class Cluster:
    """§6's compatibility signature: what two requirements must share.

    Exactly §6's seven: equipment technology/function class and sterile
    boundary, product-contact/MOC, cleaning/CIP/SIP, containment, utilities and
    cleanroom architecture. Neither Equipment Name nor Option is here -- see
    the module docstring for why each is left out.
    """

    category: str
    sterile: str
    #: §6's "product-contact/MOC" is two facts, and both decide compatibility:
    #: what the machine is made of, and whether the product touches it. A
    #: signature carrying only the material would cluster a contact vessel with
    #: a non-contact one of the same steel.
    contact: str
    cleaning: str
    containment: str
    utilities: str
    cleanroom: str
    #: §6's eighth, added in Stage C5. Not one of the seven §6 lists as
    #: *compatibility* axes -- it is the one that decides *which machine*, and
    #: without it all three Options of a requirement shared one pool.
    automation: str

    @property
    def key(self) -> str:
        """One string, because the cache is a JSON file a person edits.

        A tuple key would have to be encoded, and an encoding is a thing that
        can be got wrong on the way back in -- the same reason `cache_key` gave
        for the key this replaces.
        """
        return "|".join(
            (
                self.category,
                self.sterile,
                self.contact,
                self.cleaning,
                self.containment,
                self.utilities,
                self.cleanroom,
                self.automation,
            )
        )


def cluster_of(requirement: Requirement) -> Cluster:
    """§6's signature for one requirement."""
    return Cluster(
        category=_fold(requirement.category),
        sterile=_fold(requirement.sip),
        contact=_fold(f"{requirement.material} {requirement.contact_product}"),
        cleaning=_fold(requirement.cleaning),
        containment=_fold(requirement.pressure),
        utilities=_fold(requirement.utilities),
        cleanroom=_fold(requirement.grade),
        automation=_fold(requirement.automation),
    )


def clusters_in(source: PlantSource) -> dict[str, tuple[Requirement, ...]]:
    """Every distinct cluster, in the register's own order, with its members.

    First-seen order rather than sorted: this is a research queue, each entry
    costs a real lookup, and a queue ordered by string would be a function of
    the spellings rather than of the plant.
    """
    found: dict[str, list[Requirement]] = {}
    for requirement in source.requirements:
        found.setdefault(cluster_of(requirement).key, []).append(requirement)
    return {key: tuple(members) for key, members in found.items()}
