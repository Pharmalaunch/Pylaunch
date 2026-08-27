"""The assumption ledger.

The spec forbids taking any assumed value from open-ended judgement, and
requires every assumption be disclosed.  Neither obligation can be met by
intention alone, because the spec also *names* values it never supplies -- the
units-per-metre scale, the circulation buffer, the packing formula, seven others.
Those numbers have to come from somewhere.

So the standard here is not "no assumptions", which is unachievable, but **no
unregistered assumption**.  A value whose provenance resolves to the built-in
config layer, and which is not derived from the input, must have an entry in
``assumptions.json`` giving its rationale and the spec clause that left it open.
Three things follow:

* :func:`unregistered_builtin_values` is checked by a test, so inventing a new
  number without documenting it fails CI rather than shipping quietly.
* Appendix A is generated from the ledger, so the delivered document cannot
  understate what was assumed.
* ``review_status`` turns the ledger into a sign-off checklist rather than
  decoration -- a reviewer sees exactly what needs their judgement.

Entries tagged ``CONFLICT`` are a distinct case: not a gap in the spec but a
place where it contradicts itself, recorded with the reading that was taken and
why.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from functools import lru_cache
from importlib import resources
from typing import Any

from pharma_layout.config.resolved import ResolvedConfig
from pharma_layout.digest import load_json_decimal
from pharma_layout.errors import ConfigError

__all__ = ["Assumption", "load_ledger", "unregistered_builtin_values"]

_LEDGER_RESOURCE = ("pharma_layout.config.packs", "assumptions.json")

# Config subtrees that are structural rather than assumed values: identity,
# output plumbing, and switches whose default carries no engineering claim.
# Excluding them keeps the ledger about numbers a reviewer must actually judge.
_NOT_ASSUMPTIONS = (
    "meta.",
    "output.",
    "registers.",
    "ingest.fields.",
    "ingest.sheet_pick.",
    "ingest.utility_split.",
    "gates.",
    "operation_synonyms.",
    "zones.codes.",
    "zones.short_labels.",
    "zones.sequence",
    "format.",
    "limits.",
    "sheets.",
    "corridors.label_template",
    "corridors.name_template_mixed",
    "corridors.label_letter_spacing",
    "change_rooms.name_template",
    "change_rooms.entry_name_template",
    "change_rooms.exit_name_template",
    "change_rooms.material_name_template",
    "dispatch.internal_name",
    "numbering.flat_template",
    "numbering.transition_template",
    "numbering.composite_template",
    "project.name",
    "project.client",
    "project.site",
    "project.revision",
    "project.status",
    "project.drawn_by",
    "project.checked_by",
    "project.approved_by",
    "project.effective_date",
    "project.drawing_number_file2",
)


@dataclass(frozen=True, slots=True)
class Assumption:
    """One registered assumption.

    ``key`` is the dotted config path the entry justifies.  A prefix registers
    a whole table -- ``dimensions.equipment_footprint`` covers each of its
    entries, because they share one rationale and listing thirty separately
    would bury the reason in noise.
    """

    id: str
    key: str
    tag: str
    spec_ref: str
    rationale: str
    evidence: str | None
    review_status: str

    def covers(self, path: str) -> bool:
        return path == self.key or path.startswith(self.key + ".")


@lru_cache(maxsize=1)
def load_ledger() -> tuple[Assumption, ...]:
    """Load the packaged ledger, sorted by id."""
    package, name = _LEDGER_RESOURCE
    try:
        text = (resources.files(package) / name).read_text(encoding="utf-8")
    except (FileNotFoundError, ModuleNotFoundError) as exc:
        raise ConfigError(
            "E-CFG-025",
            "The assumption ledger is missing from the installed package.",
            remediation="Reinstall pharma-layout; the distribution is incomplete.",
            context={"resource": f"{package}/{name}"},
        ) from exc

    data = load_json_decimal(text)
    if not isinstance(data, Mapping) or "assumptions" not in data:
        raise ConfigError(
            "E-CFG-025",
            "The assumption ledger has no `assumptions` array.",
            remediation="Reinstall pharma-layout; the distribution is corrupt.",
            context={"resource": f"{package}/{name}"},
        )

    entries: list[Assumption] = []
    seen: set[str] = set()
    for i, raw in enumerate(data["assumptions"]):
        missing = {"id", "key", "tag", "spec_ref", "rationale"} - set(raw)
        if missing:
            raise ConfigError(
                "E-CFG-026",
                f"Assumption entry {i} is missing {', '.join(sorted(missing))}.",
                remediation="Every entry needs an id, the config key it justifies, a tag, the "
                "spec clause that left the value open, and a rationale.",
                context={"index": i},
            )
        entry = Assumption(
            id=str(raw["id"]),
            key=str(raw["key"]),
            tag=str(raw["tag"]),
            spec_ref=str(raw["spec_ref"]),
            rationale=str(raw["rationale"]),
            evidence=None if raw.get("evidence") is None else str(raw["evidence"]),
            review_status=str(raw.get("review_status", "pending_reviewer")),
        )
        if entry.id in seen:
            raise ConfigError(
                "E-CFG-027",
                f"Duplicate assumption id {entry.id!r}.",
                remediation="Ids are cited from Appendix A and must be unique.",
                context={"id": entry.id},
            )
        seen.add(entry.id)
        entries.append(entry)

    return tuple(sorted(entries, key=lambda a: a.id))


def _is_candidate(path: str) -> bool:
    """Whether a config path is the kind of value that needs justification."""
    return not any(path == p.rstrip(".") or path.startswith(p) for p in _NOT_ASSUMPTIONS)


def unregistered_builtin_values(
    config: ResolvedConfig, ledger: Iterable[Assumption] | None = None
) -> tuple[str, ...]:
    """Config paths that come from the built-in layer but have no ledger entry.

    A value the user set explicitly is their decision, not an assumption of
    ours, so only built-in-layer paths are candidates.  Structural keys are
    excluded by :data:`_NOT_ASSUMPTIONS`.
    """
    entries = tuple(ledger) if ledger is not None else load_ledger()
    unregistered = [
        path
        for path in config.paths_from("builtin")
        if _is_candidate(path) and not any(a.covers(path) for a in entries)
    ]
    return tuple(sorted(unregistered))


def as_appendix_rows(ledger: Iterable[Assumption] | None = None) -> tuple[tuple[str, ...], ...]:
    """Ledger rendered as Appendix A rows, sorted by id."""
    entries = tuple(ledger) if ledger is not None else load_ledger()
    return tuple(
        (a.id, a.tag, f"§{a.spec_ref}", a.key, a.rationale, a.review_status)
        for a in sorted(entries, key=lambda x: x.id)
    )


def summary(ledger: Iterable[Assumption] | None = None) -> Mapping[str, Any]:
    """Counts by tag and review status, for the run summary."""
    entries = tuple(ledger) if ledger is not None else load_ledger()
    by_tag: dict[str, int] = {}
    by_status: dict[str, int] = {}
    for a in entries:
        by_tag[a.tag] = by_tag.get(a.tag, 0) + 1
        by_status[a.review_status] = by_status.get(a.review_status, 0) + 1
    return {
        "total": len(entries),
        "by_tag": dict(sorted(by_tag.items())),
        "by_review_status": dict(sorted(by_status.items())),
    }
