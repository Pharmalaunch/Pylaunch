"""Moving an existing vendor cache onto §6's cluster key, once.

The keys either side of this are built from different things -- the old one from
five fields including Dosage Form, the new one from §6's seven compatibility
axes -- so nothing about the key text can be converted. What converts is the
*requirement*: Stage 1's reader gives every requirement both a cluster and,
through its Source Record IDs into Tab 2, the drug-level context the old key
was built from. An entry filed under that context belongs to that
requirement's cluster.

**Several old entries can land in one cluster, and their models are merged,
not chosen among.** Dropping Option from the cluster key (see `clusters.py`)
means the old cache's per-Option answers for one piece of equipment -- up to
three -- now target the same cluster. §7 shortlists at most four candidates
per *researched* cluster; that is a discovery budget for Stage C2's filling,
not a ceiling on what a migration may carry across, so every surviving model
from every contributing old entry is kept, deduplicated on the machine it
names (folded manufacturer + model name -- the same machine answered for two
Options is one candidate, not two) and re-ranked 1..N in the order the
register reaches its contributors. A cluster that three old entries reach
therefore migrates with up to three times the candidate pool one of them held
alone.

The merged entry's provenance (`source`, `fetched`, `asked`) is the first
contributing entry's, in the register's own order -- which makes Choice 1 for
that cluster whichever Option's answer the register reaches first. That is
tier-arbitrary, and exactly as tier-arbitrary as keeping a single old entry
already was; it decides nothing GMP depends on, because §6 leaves the
per-Option compliance test to Stage C3's hard gates regardless of which
Option's provenance metadata is carried on the merged entry's header fields.

**Nothing is invented on the way across.** A merged model keeps exactly the
fields its own old entry had, which for the tracked cache is nine of the
twenty the schema now names, and no evidence level at all. §16's A4 will fail
on those rows, which is the true report: the model that answered was never
asked where its figures came from, and stamping a level onto it here would
manufacture the audit trail that assertion exists to check for.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final

from pharma_layout.matrix.combine import DELIMITER
from pharma_layout.matrix.plantsource import read_plant
from pharma_layout.vendor.clusters import cluster_of

if TYPE_CHECKING:  # pragma: no cover - typing only
    from pharma_layout.matrix.plantsource import PlantSource, Requirement

__all__ = ["MigrationReport", "legacy_key_for", "migrate"]


def legacy_key_for(source: PlantSource, requirement: Requirement) -> str | None:
    """The pre-cluster cache key this requirement answered under, once.

    Reconstructed here rather than imported: `Context` and `cache_key` are
    gone from the live path now that `VendorCache` is keyed on §6's cluster
    (`options.cluster_for`), and this migration is the one place still
    reading a file written under the key they used to build -- the same five
    fields, reached through Source Record IDs into Tab 2 for a Dosage Form,
    that `context_for` used to reach for.

    `None` where the citation names no record this workbook holds -- a Tab 1
    and Tab 2 that disagree, which `migrate` reports as unreachable rather
    than papering over with a key built from half the fields.
    """
    at = {name: n for n, name in enumerate(source.source_columns)}
    if "Dosage Form" not in at:
        return None
    for sid in requirement.source_record_ids:
        row = source.by_record.get(sid)
        if row is None:
            continue
        parts = (
            requirement.category,
            requirement.processes.split(";")[0].strip(),
            requirement.function,
            str(row[at["Dosage Form"]]).strip(),
            requirement.option,
        )
        return "|".join(part.split(DELIMITER)[0].strip().casefold() for part in parts)
    return None


@dataclass(frozen=True, slots=True)
class MigrationReport:
    """What crossed, and what did not."""

    #: Distinct clusters an old answer reached.
    carried: int
    #: Total models across every carried cluster, after merging and
    #: deduplication. What `carried` alone hides: a cluster three old entries
    #: reach counts once in `carried` but should count several models here.
    models: int
    #: Old keys that name no requirement of this matrix -- answers for a plant
    #: this workbook does not describe.
    stranded: tuple[str, ...]
    #: Requirements whose old key the cache never held. Not a failure: they were
    #: never answered, and the fill will ask them.
    unreachable: tuple[str, ...]


#: How many segments §6's key carries since Stage C5 added automation.
_AXES: Final = 8


def _is_seven_axis(key: str, cluster_key: str) -> bool:
    """Whether this legacy key is a pre-C5 cluster key.

    Compared against the requirement's own eight-segment key rather than
    counted in isolation: an axis value could itself contain the separator,
    and the prefix match is what actually establishes the relationship.
    """
    return key == cluster_key.rsplit("|", 1)[0]


def _unstated(entry: object) -> object:
    """One entry copied forward as a candidate rather than an answer.

    §9's automation gate reads `supports_automation`, and a pre-C5 record
    carries whatever the researcher said about a machine it was never told the
    automation demand for. Forcing it to `unknown` makes the gate report
    HARD_GATE_UNRESOLVED, which withholds the row -- the honest outcome, and
    the same one C2's evidence migration produced for the same reason.

    Everything else survives: the model name, the dimensions and the
    clearances are what this cache cost, and they are the facts least changed
    by an automation tier.
    """
    models = [
        {**model, "supports_automation": "unknown", "automation_stated": False}
        for model in _models_of(entry)
    ]
    if isinstance(entry, dict):
        return {**entry, "models": models}
    return models


def _source_key(
    source: PlantSource,
    requirement: Requirement,
    cluster_key: str,
    legacy: dict[str, object],
) -> str | None:
    """The legacy key holding this requirement's answer, under either scheme.

    Two shapes reach this migration now. A pre-cluster cache is keyed on the
    five drug-level fields `legacy_key_for` rebuilds; a Stage C1-C4 cache is
    keyed on §6's seven axes, which is this requirement's own key minus its
    automation segment. Tried in that order because the drug-level key is the
    more specific claim.
    """
    drug_level = legacy_key_for(source, requirement)
    if drug_level is not None and drug_level in legacy:
        return drug_level
    seven = cluster_key.rsplit("|", 1)[0]
    return seven if seven in legacy else None


def _fold(value: str) -> str:
    """One identity field reduced to the spelling deduplication compares it as."""
    return " ".join(value.split()).casefold()


def _models_of(entry: object) -> list[dict[str, Any]]:
    """The model list inside one legacy entry, whichever shape it is stored in.

    Mirrors `VendorCache.load`'s own reading of the same file: a dict carrying
    a "models" key, or a bare list of models.
    """
    models = entry.get("models", entry) if isinstance(entry, dict) else entry
    return list(models) if isinstance(models, list) else []


def _merged_entry(entries: list[object]) -> object:
    """Every contributing entry's models, deduplicated and re-ranked.

    ``entries`` is already in the register's own order, so both the surviving
    model order and which entry's provenance wins are the register's, not an
    artifact of dict or set ordering.
    """
    seen: set[tuple[str, str]] = set()
    merged: list[dict[str, Any]] = []
    for entry in entries:
        for model in _models_of(entry):
            identity = (
                _fold(str(model.get("manufacturer", ""))),
                _fold(str(model.get("equipment_model_name", ""))),
            )
            if identity in seen:
                continue
            seen.add(identity)
            merged.append(model)
    ranked = [dict(model, rank=n) for n, model in enumerate(merged, start=1)]

    first = entries[0]
    if isinstance(first, dict):
        result = dict(first)
        result["models"] = ranked
        return result
    return ranked


def migrate(cache: Path, em2: Path, out: Path) -> MigrationReport:
    """Re-file every entry this matrix can place, and report the rest.

    Written to ``out`` rather than over ``cache``: the old keys cannot be
    re-derived once they are gone, so a migration that edits its input has no
    undo.
    """
    legacy = json.loads(cache.read_text("utf-8")) if cache.is_file() else {}
    source = read_plant(em2)

    contributed: dict[str, set[str]] = {}
    contributors: dict[str, list[object]] = {}
    placed: set[str] = set()
    unreachable: list[str] = []
    for requirement in source.requirements:
        cluster_key = cluster_of(requirement).key
        key = _source_key(source, requirement, cluster_key, legacy)
        if key is None:
            unreachable.append(requirement.rid)
            continue
        placed.add(key)
        already = contributed.setdefault(cluster_key, set())
        if key not in already:
            already.add(key)
            entry = legacy[key]
            # A seven-axis entry answered a question that never named an
            # automation architecture, so its copy is a candidate for each of
            # the three levels it now spans and an answer to none of them.
            contributors.setdefault(cluster_key, []).append(
                _unstated(entry) if _is_seven_axis(key, cluster_key) else entry
            )

    moved: dict[str, object] = {
        cluster_key: _merged_entry(entries) for cluster_key, entries in contributors.items()
    }

    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        json.dumps(moved, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return MigrationReport(
        carried=len(moved),
        models=sum(len(_models_of(entry)) for entry in moved.values()),
        stranded=tuple(sorted(set(legacy) - placed)),
        unreachable=tuple(sorted(set(unreachable))),
    )
