"""Step 3 §7.5 -- try a stronger model for the clusters the last one botched.

**Why this exists.** Haiku is fast and cheap and it costs the fill roughly a
tenth of what Sonnet or Opus would. On the tracked em2 it also gave one
sealing-machine model a throughput of 200 vials/h -- physically plausible for
a laboratory sealer, orders of magnitude off for a production line -- and the
facility stage refused the row at 27 units against a 68,736/day demand. §8
already has a limit for exactly that kind of answer
(:data:`limits.max_equipment_qty_per_row`), and §7.5 already asks the
researcher to retry a scale-refused answer with the arithmetic named. This
does the same thing across a different axis: **retry the whole cluster with a
stronger model**, once, when the last one's answer would make the plant
un-sizable.

Nothing in :mod:`~pharma_layout.vendor.filler` changes. This calls
:func:`~pharma_layout.vendor.filler.fill_cache` once per rung of the ladder,
invalidating the flagged clusters between passes so the next rung sees them
as work outstanding. A cluster the first rung answered well is reused by
every later rung, which is what makes the escalation *cheap*: only the
handful of hard clusters cost a stronger model.

The audit -- which clusters "botched" -- is deliberately narrow. It runs
sizing under the current cache and flags a cluster whose Choice-1 sizing
would trip ``limits.max_equipment_qty_per_row``. A cluster that failed to
parse is already re-asked by `fill_cache` inside a single rung; this catches
the case where the reply *parses* but the rate it names would produce an
absurd machine count.

Nothing here reaches the network. The transports do; this is the loop
around them.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING, Final

from pharma_layout.vendor.clusters import cluster_of
from pharma_layout.vendor.filler import FillReport, fill_cache
from pharma_layout.vendor.model import VendorCache
from pharma_layout.vendor.sizing import extract_daily_demand, units_required
from pharma_layout.vendor.vendors import CHOICES, demands_for, scales_for

if TYPE_CHECKING:  # pragma: no cover - typing only
    from pharma_layout.config.resolved import ResolvedConfig
    from pharma_layout.matrix.plantsource import PlantSource, Requirement
    from pharma_layout.vendor.clusters import Cluster
    from pharma_layout.vendor.filler import Transport

__all__ = ["EscalationReport", "Rung", "fill_with_escalation", "suspect_clusters"]

#: How many candidates §8 will let one line hold before the sizing must be
#: wrong. Kept in step with `limits.max_equipment_qty_per_row` here so the
#: audit refuses the same rows the facility stage does -- a cluster we let
#: past this check would raise E-LIM-006 later, which is worse than not
#: escalating.
_MAX_QTY_FALLBACK: Final = 20


@dataclass(frozen=True, slots=True)
class Rung:
    """One step of the escalation ladder: a display name and a transport factory.

    The factory is a callable rather than a live transport so a rung that goes
    unused costs nothing to open. A live subprocess-forking transport that was
    never called still charges a `claude` CLI setup somewhere on the way out.
    """

    label: str
    transport: Callable[[], Transport]


@dataclass(slots=True)
class EscalationReport:
    """What escalating did, per rung, in a shape a UI can render."""

    rungs: list[tuple[str, FillReport]] = field(default_factory=list)
    escalated: list[str] = field(default_factory=list)


def fill_with_escalation(
    clusters: list[Cluster],
    cache_path: Path,
    ladder: list[Rung],
    *,
    source: PlantSource,
    config: ResolvedConfig,
    refresh: bool = False,
    label: Callable[[str], None] | None = None,
    progress: Callable[[int, int], None] | None = None,
    max_qty_per_row: int | None = None,
) -> EscalationReport:
    """Fill the cache, escalating suspect clusters through ``ladder``.

    The first rung answers every unanswered cluster. Its answers are then
    audited; any cluster whose Choice-1 sizing would exceed the max-qty limit
    is invalidated, and the next rung re-asks it. The audit runs after each
    rung until either no cluster is suspect or the ladder is exhausted.

    ``refresh`` -- when True -- forces the first rung to re-ask every cluster
    rather than reusing cached answers, exactly as `fill_cache`'s own
    ``refresh``. Only the first rung sees it: later rungs re-ask only the
    audits' suspects, so a refresh across the whole ladder would ask every
    cluster twice.

    ``label`` is called with a short human sentence before each rung -- what
    the UI displays above the progress bar. ``progress`` is the fill's own
    per-cluster counter, forwarded unchanged so the count keeps advancing
    across rungs and the page bar does not reset.

    A cluster the first rung answered well is not re-asked. `fill_cache` reuses
    it via `model.answered`, and the ladder narrows to only what audits
    flagged. On a 111-cluster em2 with 105 good answers from Haiku and 6 that
    trip the limit, only those 6 pay Opus's per-call cost.
    """
    limit = max_qty_per_row if max_qty_per_row is not None else _MAX_QTY_FALLBACK
    result = EscalationReport()
    remaining = list(clusters)
    for index, rung in enumerate(ladder):
        if label is not None:
            _label(label, rung.label, index, len(ladder), pending=len(remaining))
        report = fill_cache(
            remaining,
            cache_path,
            rung.transport(),
            model_name=rung.label,
            scales=scales_for(source),
            demands=demands_for(source),
            refresh=refresh and index == 0,
            progress=progress,
        )
        result.rungs.append((rung.label, report))
        cache = VendorCache.load(cache_path)
        suspects = suspect_clusters(source, cache, config, max_qty_per_row=limit)
        if not suspects:
            return result
        if index + 1 >= len(ladder):
            # No stronger rung to try. Leave the suspect entries in the cache
            # rather than delete them: a bad answer is still one a reader can
            # inspect, and E-LIM-006 will name the exact row on the next
            # facility run.
            return result
        result.escalated.extend(sorted(suspects))
        _invalidate(cache_path, suspects)
        remaining = [c for c in clusters if c.key in suspects]
    return result


def _label(
    label: Callable[[str], None],
    rung: str,
    index: int,
    total: int,
    *,
    pending: int,
) -> None:
    """The sentence a page sees above the bar for one rung of the ladder."""
    if index == 0:
        label(f"Filling {pending} cluster(s) with {rung}")
    else:
        label(f"Escalating {pending} cluster(s) to {rung} ({index + 1}/{total})")


def suspect_clusters(
    source: PlantSource,
    cache: VendorCache,
    config: ResolvedConfig,
    *,
    max_qty_per_row: int = _MAX_QTY_FALLBACK,
) -> set[str]:
    """The cluster keys whose Choice-1 sizing exceeds ``max_qty_per_row``.

    Reads the cache's own Choice-1 model for each cluster and runs §8's sizing
    against the requirement's demand. A cluster whose result asks for more
    machines than §8's ceiling allows is one whose rate is almost certainly
    wrong -- either the researcher named a lab-scale sealer for a production
    line, or the throughput unit is not what the demand is counted in and
    `units_required` could not reconcile it.

    Returns a *set* rather than a list because two Options of the same
    requirement share a cluster: one bad rate flags both, and the escalator
    invalidates the cluster once.
    """
    suspects: set[str] = set()
    for requirement in source.requirements:
        key = cluster_of(requirement).key
        if key in suspects:
            continue
        model = cache.ranked(key, CHOICES[0])
        if model is None or not model.throughput_limited:
            continue
        demand = _demand(requirement)
        if demand is None:
            continue
        sizing = units_required(demand, model, config=config)
        if sizing.units > max_qty_per_row:
            suspects.add(key)
    return suspects


def _demand(requirement: Requirement) -> Decimal | None:
    """A daily demand for `units_required`, from bare number or extracted prose."""
    try:
        value = Decimal(requirement.demand_basis)
    except (ArithmeticError, ValueError):
        return extract_daily_demand(requirement.demand_basis)
    return value if value > 0 else None


def _invalidate(cache_path: Path, keys: set[str]) -> None:
    """Delete the named cluster entries so the next rung re-asks them.

    Rewritten in place rather than merged: `fill_cache` reads the file itself,
    and a stale entry left on disk would be reused before the new rung ran.
    """
    raw = json.loads(cache_path.read_text("utf-8"))
    for key in keys:
        raw.pop(key, None)
    cache_path.write_text(
        json.dumps(raw, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
