"""Deep-merge for layered configuration, with directives for ordered rule lists.

Config arrives in layers -- built-in pack, ``--config`` file, a project-local
file beside the input, then ``--set`` overrides.  Later layers win.  Mappings
merge key by key so a layer can change one nested value without restating its
siblings; scalars simply replace.

Ordered lists are the interesting case.  Several config values are *ordered rule
lists* -- vocabulary rules, sharing criteria, buffer patterns -- where position
is semantic: the first matching rule wins, so inserting a rule in the wrong
place changes classifications.  A plain list override replaces the list
wholesale, which is correct but forces a user who wants one extra rule to
restate all forty.  The directive form solves that:

.. code-block:: json

    {"vocab": {"zone_class": {"rules": {
        "$insert":  [{"before": "single_a", "rule": {"id": "acme_local_a", "...": "..."}}],
        "$replace": [{"id": "combined_ab", "value": "GRADE_C"}],
        "$disable": ["reference"]
    }}}}

A list-valued key whose override is a plain list replaces; whose override is a
mapping with ``$`` keys applies directives.  The two forms cannot be confused
because JSON distinguishes them structurally.

Every rule that participates must carry a stable ``id``.  That single
requirement is what lets three separate mechanisms share one handle: these merge
directives, the unmatched-vocabulary report (which cites rule ids), and the
audit trail in Appendix E.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from typing import Any

from pharma_layout.errors import ConfigError

__all__ = ["DIRECTIVE_KEYS", "apply_directives", "deep_merge", "leaf_paths"]

DIRECTIVE_KEYS = frozenset({"$insert", "$replace", "$disable", "$append", "$prepend"})

_JsonValue = Any


def _is_directive_map(value: object) -> bool:
    """True when ``value`` is a directive mapping rather than a literal override."""
    return isinstance(value, Mapping) and bool(DIRECTIVE_KEYS & set(value))


def deep_merge(base: _JsonValue, overlay: _JsonValue, *, path: str = "") -> _JsonValue:
    """Merge ``overlay`` onto ``base``, returning a new structure.

    Neither argument is mutated -- layers are reused across runs in tests and in
    the ``config diff`` command, so in-place merging would corrupt them.
    """
    if isinstance(base, Mapping) and isinstance(overlay, Mapping):
        merged: dict[str, _JsonValue] = dict(base)
        for key, value in overlay.items():
            child = f"{path}.{key}" if path else str(key)
            merged[key] = deep_merge(base.get(key), value, path=child) if key in base else value
        return merged

    if _is_directive_map(overlay):
        if not isinstance(base, Sequence) or isinstance(base, str | bytes):
            raise ConfigError(
                "E-CFG-005",
                f"Directive override at `{path}` targets a value that is not an ordered list.",
                remediation="Directives ($insert/$replace/$disable) apply only to rule lists. "
                "To replace a scalar or mapping, supply the value directly.",
                context={"path": path, "base_type": type(base).__name__},
            )
        return apply_directives(list(base), dict(overlay), path=path)

    return overlay


def _rule_id(rule: object, path: str, index: int) -> str:
    if not isinstance(rule, Mapping) or "id" not in rule:
        raise ConfigError(
            "E-CFG-006",
            f"Rule at `{path}[{index}]` has no `id`.",
            remediation="Every rule in an ordered list needs a stable `id` so it can be "
            "targeted by merge directives and cited in the vocabulary report.",
            context={"path": path, "index": index},
        )
    return str(rule["id"])


def _index_of(rules: list[_JsonValue], target: str, path: str, directive: str) -> int:
    for i, rule in enumerate(rules):
        if isinstance(rule, Mapping) and str(rule.get("id")) == target:
            return i
    known = [str(r.get("id")) for r in rules if isinstance(r, Mapping)]
    raise ConfigError(
        "E-CFG-007",
        f"Directive `{directive}` at `{path}` references unknown rule id {target!r}.",
        remediation=f"Known ids at this path: {', '.join(known) or '(none)'}",
        context={"path": path, "directive": directive, "target": target},
    )


def _do_replace(out: list[_JsonValue], patches: Sequence[_JsonValue], path: str) -> None:
    for patch in patches:
        target = _rule_id(patch, f"{path}.$replace", 0)
        idx = _index_of(out, target, path, "$replace")
        # A partial patch amends the rule in place; this is a merge, not a swap,
        # so changing one field does not require restating the whole rule.
        out[idx] = deep_merge(out[idx], patch, path=f"{path}[{idx}]")


def _do_disable(out: list[_JsonValue], ids: Sequence[_JsonValue], path: str) -> list[_JsonValue]:
    disabled = {str(x) for x in ids}
    for target in sorted(disabled):
        _index_of(out, target, path, "$disable")  # validate before removing
    if not disabled:
        return out
    return [r for r in out if not (isinstance(r, Mapping) and str(r.get("id")) in disabled)]


def _do_insert(out: list[_JsonValue], specs: Sequence[_JsonValue], path: str) -> None:
    for i, spec in enumerate(specs):
        if not isinstance(spec, Mapping) or "rule" not in spec:
            raise ConfigError(
                "E-CFG-009",
                f"`$insert[{i}]` at `{path}` must be an object with a `rule` key.",
                remediation='Use {"before": "<id>", "rule": {...}} or {"after": "<id>", '
                '"rule": {...}}.',
                context={"path": path, "index": i},
            )
        rule = spec["rule"]
        _rule_id(rule, f"{path}.$insert", i)
        has_before, has_after = "before" in spec, "after" in spec
        if has_before and has_after:
            raise ConfigError(
                "E-CFG-010",
                f"`$insert[{i}]` at `{path}` sets both `before` and `after`.",
                remediation="Position an inserted rule relative to exactly one anchor.",
                context={"path": path, "index": i},
            )
        if has_before:
            out.insert(_index_of(out, str(spec["before"]), path, "$insert.before"), rule)
        elif has_after:
            out.insert(_index_of(out, str(spec["after"]), path, "$insert.after") + 1, rule)
        else:
            raise ConfigError(
                "E-CFG-011",
                f"`$insert[{i}]` at `{path}` has no `before` or `after` anchor.",
                remediation="Rule order is semantic -- the first match wins -- so an insert must "
                "state its position. Use $append or $prepend for the ends.",
                context={"path": path, "index": i},
            )


def _assert_unique_ids(rules: Sequence[_JsonValue], path: str) -> None:
    seen: dict[str, int] = {}
    for i, rule in enumerate(rules):
        if not isinstance(rule, Mapping) or "id" not in rule:
            continue
        rid = str(rule["id"])
        if rid in seen:
            raise ConfigError(
                "E-CFG-012",
                f"Duplicate rule id {rid!r} at `{path}` after merging "
                f"(positions {seen[rid]} and {i}).",
                remediation="Rule ids must be unique within a list; a duplicate makes "
                "$replace and $disable ambiguous.",
                context={"path": path, "id": rid},
            )
        seen[rid] = i


def apply_directives(
    rules: list[_JsonValue], directives: Mapping[str, _JsonValue], *, path: str
) -> list[_JsonValue]:
    """Apply ``$insert`` / ``$replace`` / ``$disable`` / ``$append`` / ``$prepend``.

    Order of application is fixed and does not depend on key order in the source
    file: replace, then disable, then insert, then prepend/append.  Replacing
    before inserting means a directive block can both amend an existing rule and
    add a new one next to it without the two interacting.  Disabling before
    inserting means an insert positioned relative to a disabled rule is a clear
    error rather than a silent no-op.
    """
    unknown = set(directives) - DIRECTIVE_KEYS
    if unknown:
        raise ConfigError(
            "E-CFG-008",
            f"Unknown directive(s) at `{path}`: {', '.join(sorted(unknown))}.",
            remediation=f"Supported directives: {', '.join(sorted(DIRECTIVE_KEYS))}",
            context={"path": path},
        )

    out = list(rules)
    _do_replace(out, directives.get("$replace", []), path)
    out = _do_disable(out, directives.get("$disable", []), path)
    _do_insert(out, directives.get("$insert", []), path)

    for rule in directives.get("$prepend", []):
        _rule_id(rule, f"{path}.$prepend", 0)
        out.insert(0, rule)
    for rule in directives.get("$append", []):
        _rule_id(rule, f"{path}.$append", 0)
        out.append(rule)

    _assert_unique_ids(out, path)
    return out


def leaf_paths(obj: _JsonValue, *, prefix: str = "") -> Iterator[str]:
    """Yield the dotted path of every leaf in ``obj``.

    Lists are treated as leaves rather than being indexed.  Provenance answers
    "which layer set this value", and for an ordered rule list the meaningful
    unit is the list -- a per-element path would be invalidated by the next
    insert anyway.
    """
    if isinstance(obj, Mapping):
        if not obj:
            yield prefix
            return
        for key, value in sorted(obj.items(), key=lambda kv: str(kv[0])):
            child = f"{prefix}.{key}" if prefix else str(key)
            yield from leaf_paths(value, prefix=child)
    else:
        yield prefix
