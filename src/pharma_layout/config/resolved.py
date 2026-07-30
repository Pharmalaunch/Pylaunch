"""The resolved configuration object: typed access with provenance.

Two properties matter more than convenience here.

**Every lookup is typed and total.**  There is no ``get(path, default)``.  A
default supplied at the call site is a magic number hiding in code, and the
silent-fallback rule forbids it -- if a key can be absent, the schema is wrong.
Accessors raise :class:`ConfigError` naming the missing path, and coerce to the
declared type so a value authored as ``14`` is usable where a ``Decimal`` is
expected without every caller writing the conversion.

**Every value knows where it came from.**  ``origin()`` returns the layer that
last set a path, which is what makes ``config show --provenance`` able to answer
"why is this 1.15?" without reading the source.  It is also what the assumption
ledger checks against: a value whose origin is the built-in layer, and which is
not derived from input, must be a registered assumption.
"""

from __future__ import annotations

import difflib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any

from pharma_layout.digest import digest_of
from pharma_layout.errors import ConfigError

__all__ = ["ConfigLayer", "ResolvedConfig"]

_MISSING = object()

# How many sibling keys to list when a lookup misses and nothing is a near
# match. Enough to orient, few enough to read in a terminal.
_MAX_SUGGESTED_SIBLINGS = 12


@dataclass(frozen=True, slots=True)
class ConfigLayer:
    """One contributing layer, in application order.

    ``source`` is what a user sees in a provenance listing -- a file path, or a
    label like ``"builtin"`` or ``"--set"``.  ``data`` is the raw tree as loaded,
    before merging.
    """

    name: str
    source: str
    data: Mapping[str, Any]


@dataclass(frozen=True, slots=True)
class ResolvedConfig:
    """A merged config tree plus the provenance of each leaf."""

    data: Mapping[str, Any]
    provenance: Mapping[str, str]
    layers: tuple[ConfigLayer, ...]
    _cache: dict[str, Any] = field(default_factory=dict, compare=False, repr=False)

    # ------------------------------------------------------------------ access

    def raw(self, path: str) -> Any:
        """Return the value at a dotted path, raising if absent."""
        cached = self._cache.get(path, _MISSING)
        if cached is not _MISSING:
            return cached
        node: Any = self.data
        walked: list[str] = []
        for part in path.split("."):
            if not isinstance(node, Mapping) or part not in node:
                raise ConfigError(
                    "E-CFG-001",
                    f"No configuration key `{path}`.",
                    remediation=self._suggest(walked, part),
                    context={"path": path, "resolved_prefix": ".".join(walked) or "(root)"},
                )
            node = node[part]
            walked.append(part)
        self._cache[path] = node
        return node

    def has(self, path: str) -> bool:
        """True when a path exists.

        For genuinely optional *structures* -- an override block that may not be
        present -- not as a way to reintroduce defaulting on scalars.
        """
        try:
            self.raw(path)
        except ConfigError:
            return False
        return True

    def _suggest(self, walked: Sequence[str], missing: str) -> str:
        """Offer sibling keys at the point the walk failed."""
        node: Any = self.data
        for part in walked:
            node = node[part]
        if isinstance(node, Mapping) and node:
            keys = sorted(str(k) for k in node)
            close = difflib.get_close_matches(missing, keys, n=3, cutoff=0.6)
            prefix = ".".join(walked)
            if close:
                shown = ", ".join(f"`{prefix + '.' if prefix else ''}{k}`" for k in close)
                return f"Did you mean {shown}?"
            listed = ", ".join(keys[:_MAX_SUGGESTED_SIBLINGS])
            overflow = " ..." if len(keys) > _MAX_SUGGESTED_SIBLINGS else ""
            return f"Keys available at `{prefix or 'root'}`: {listed}{overflow}"
        return "The parent path exists but holds no keys."

    # ------------------------------------------------------- typed accessors

    def _wrong_type(self, path: str, want: str, value: object) -> ConfigError:
        shown = value if not isinstance(value, str) else repr(value)
        return ConfigError(
            "E-CFG-002",
            f"Configuration key `{path}` should be {want}, got {type(value).__name__} ({shown}).",
            remediation=f"Set `{path}` to {want}.",
            context={"path": path, "origin": self.origin(path)},
        )

    def decimal(self, path: str) -> Decimal:
        """A numeric value as :class:`~decimal.Decimal`.

        Only a real JSON number is accepted.  A *string* that happens to look
        numeric is a config authoring error, not something to coerce -- silently
        accepting ``"14.0"`` where a number was meant is how a typo becomes a
        geometry value nobody notices.  Floats are rejected outright: one
        reaching a coordinate is exactly the reproducibility hole the Decimal
        discipline exists to close.
        """
        value = self.raw(path)
        if isinstance(value, bool):
            raise self._wrong_type(path, "a number", value)
        if isinstance(value, float):
            raise ConfigError(
                "E-CFG-003",
                f"Configuration key `{path}` was parsed as a float.",
                remediation="Config must be loaded with `load_json_decimal`; a float here "
                "would make output non-reproducible across platforms.",
                context={"path": path, "origin": self.origin(path)},
            )
        if isinstance(value, Decimal):
            return value
        if isinstance(value, int):
            return Decimal(value)
        raise self._wrong_type(path, "a number", value)

    def integer(self, path: str) -> int:
        """An integral value.

        A non-integral number is an error rather than something to truncate.
        ``int(Decimal("1.15"))`` returns ``1`` without complaint, which would
        turn a mis-typed ratio into a plausible-looking count -- the precise
        class of silent fallback this codebase forbids.  ``Decimal("14.0")`` is
        accepted because it *is* integral; only real fractions are rejected.
        """
        value = self.raw(path)
        if isinstance(value, bool):
            raise self._wrong_type(path, "an integer", value)
        if isinstance(value, int):
            return value
        if isinstance(value, Decimal):
            try:
                integral = value == value.to_integral_value()
            except InvalidOperation as exc:  # NaN / Infinity
                raise self._wrong_type(path, "an integer", value) from exc
            if integral:
                return int(value)
            raise ConfigError(
                "E-CFG-002",
                f"Configuration key `{path}` should be a whole number, got {value}.",
                remediation=f"Set `{path}` to an integer. Truncating {value} would silently "
                "change the meaning of the setting.",
                context={"path": path, "origin": self.origin(path)},
            )
        raise self._wrong_type(path, "an integer", value)

    def optional_integer(self, path: str) -> int | None:
        """An integer, or ``null`` where the schema gives null its own meaning.

        Never a stand-in for "absent": the key must still be present, and a
        missing one raises exactly as it would through :meth:`integer`. Null is
        a value a caller has to handle -- a cap that is off rather than a cap
        of zero.
        """
        return None if self.raw(path) is None else self.integer(path)

    def text(self, path: str) -> str:
        value = self.raw(path)
        if not isinstance(value, str):
            raise ConfigError(
                "E-CFG-002",
                f"Configuration key `{path}` should be a string, got {type(value).__name__}.",
                remediation=f"Set `{path}` to a string.",
                context={"path": path, "origin": self.origin(path)},
            )
        return value

    def flag(self, path: str) -> bool:
        value = self.raw(path)
        if not isinstance(value, bool):
            raise ConfigError(
                "E-CFG-002",
                f"Configuration key `{path}` should be true or false, got {type(value).__name__}.",
                remediation=f"Set `{path}` to true or false.",
                context={"path": path, "origin": self.origin(path)},
            )
        return value

    def seq(self, path: str) -> tuple[Any, ...]:
        """An ordered list as a tuple, so callers cannot mutate shared config."""
        value = self.raw(path)
        if isinstance(value, str) or not isinstance(value, Sequence):
            raise ConfigError(
                "E-CFG-002",
                f"Configuration key `{path}` should be a list, got {type(value).__name__}.",
                remediation=f"Set `{path}` to a list.",
                context={"path": path, "origin": self.origin(path)},
            )
        return tuple(value)

    def mapping(self, path: str) -> Mapping[str, Any]:
        value = self.raw(path)
        if not isinstance(value, Mapping):
            raise ConfigError(
                "E-CFG-002",
                f"Configuration key `{path}` should be an object, got {type(value).__name__}.",
                remediation=f"Set `{path}` to an object.",
                context={"path": path, "origin": self.origin(path)},
            )
        return value

    def rules(self, path: str) -> tuple[Mapping[str, Any], ...]:
        """An ordered rule list, validated to carry ids.

        Order is semantic -- first match wins -- so this returns a tuple and
        never sorts.  Anything that reorders vocabulary rules changes
        classifications, and must be a deliberate config edit.
        """
        items = self.seq(path)
        for i, item in enumerate(items):
            if not isinstance(item, Mapping) or "id" not in item:
                raise ConfigError(
                    "E-CFG-006",
                    f"Rule at `{path}[{i}]` has no `id`.",
                    remediation="Every rule needs a stable `id` so merge directives and the "
                    "vocabulary report can reference it.",
                    context={"path": path, "index": i},
                )
        return tuple(items)

    # ---------------------------------------------------------- provenance

    def origin(self, path: str) -> str:
        """The layer that last set ``path``.

        Falls back to the nearest declared ancestor, because a layer that
        supplies a whole subtree owns every leaf beneath it.
        """
        if path in self.provenance:
            return self.provenance[path]
        parts = path.split(".")
        for cut in range(len(parts) - 1, 0, -1):
            ancestor = ".".join(parts[:cut])
            if ancestor in self.provenance:
                return self.provenance[ancestor]
        return "builtin"

    def digest(self) -> str:
        """Content digest of the merged tree.

        Insensitive to formatting, comments and key order in the source files,
        so a whitespace-only edit does not appear to change the configuration.
        """
        return digest_of(self.data, length=16)

    def paths_from(self, layer: str) -> tuple[str, ...]:
        """Every leaf path whose value came from ``layer``, sorted."""
        return tuple(sorted(p for p, src in self.provenance.items() if src == layer))
