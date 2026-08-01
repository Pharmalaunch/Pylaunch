"""Shared machinery for the register workbooks (File 1, File 2).

The registers differ in their rows and their columns, but not in how a column
set is read from the pack, how a ``sort`` name is resolved to an ordering, or how
a column the pack names without a value builder is refused. Those three live here
so File 1 and File 2 cannot answer the same structural question two different
ways -- and so the lock-step rule (a pack column and a code builder for it, or a
loud error) is stated once rather than copied.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence

from pharma_layout.config.resolved import ResolvedConfig
from pharma_layout.errors import ReportError

__all__ = ["check_builders", "columns_for", "require_sort", "resolve_sort"]

type Order[Item] = Callable[[Item], tuple[object, ...]]


def columns_for(register: str, config: ResolvedConfig) -> list[str]:
    """A register's columns: its declared set followed by any extra columns.

    Extra columns are additions this build makes beyond the columns the spec
    fixes -- the Equipment Register's Watermark text is one -- kept in their own
    list so the drawing between the spec's set and ours stays visible in the pack.
    """
    base = [str(c) for c in config.seq(f"registers.{register}.columns")]
    extra = [str(c) for c in config.seq(f"registers.{register}.extra_columns")]
    return base + extra


def check_builders(
    register: str, columns: Sequence[str], builders: Mapping[str, object]
) -> None:
    """Refuse a column the pack names but the code cannot fill.

    The two are kept in lock-step: a register cannot silently omit a column the
    configuration asked it to carry, nor carry a column with no value behind it.
    """
    unknown = [name for name in columns if name not in builders]
    if unknown:
        raise ReportError(
            "E-RPT-005",
            f"`registers.{register}` names {unknown}, which have no value builder.",
            remediation="Add a builder in the register writer for each column, or remove it from "
            "the pack. The two are kept in lock-step so a register cannot silently omit a column.",
            context={"register": register, "columns": list(columns), "unknown": unknown},
        )


def require_sort(register: str, config: ResolvedConfig, allowed: frozenset[str]) -> str:
    """Read a register's ``sort`` name and refuse one this build cannot honour.

    Every register reads its sort through here, so the refusal is stated once. A
    register whose rows are composed in a fixed order rather than sorted from a
    key -- the Corridor Details register is one -- still validates its sort name
    against the one ordering it supports, so a pack cannot ask for an order the
    writer silently ignores.
    """
    name = config.text(f"registers.{register}.sort")
    if name not in allowed:
        raise ReportError(
            "E-RPT-004",
            f"`registers.{register}.sort` is {name!r}, which this register cannot honour.",
            remediation=f"Use one of {sorted(allowed)}, or add the ordering to model.sortkeys.",
            context={"register": register, "sort": name, "allowed": sorted(allowed)},
        )
    return name


def resolve_sort[Item](
    register: str, config: ResolvedConfig, orderings: Mapping[str, Order[Item]]
) -> Order[Item]:
    """Map a register's configured ``sort`` name to the ordering that implements it.

    Sorts live in ``model.sortkeys``, so a register and the diagram that share an
    order cannot fall out of step. A sort the pack names but no ordering
    implements is refused rather than silently left in the model's own order.
    """
    return orderings[require_sort(register, config, frozenset(orderings))]
