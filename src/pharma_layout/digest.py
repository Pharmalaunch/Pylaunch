"""Canonical JSON serialisation and content digests.

The spec's Determinism Contract requires that the same input *content* produce
identical output, and that a digest be stamped into the model.  Three
consequences shape this module:

* **Canonical form, not "some JSON".**  Keys sorted, no insignificant
  whitespace, ``ensure_ascii=False`` so a non-ASCII equipment name is one
  codepoint rather than an escape whose casing could vary.  Two structurally
  equal objects must produce byte-identical output regardless of how they were
  built.

* **No ``default=`` fallback.**  ``json.dump(..., default=str)`` will silently
  stringify anything, which is how an unintended object -- a numpy scalar, a
  pandas ``NaT`` -- reaches an output file and changes representation between
  library versions.  Here an unserialisable type raises.

* **A hand-written emitter rather than ``json.dumps`` plus post-processing.**
  ``json.dumps`` offers no hook for writing a :class:`~decimal.Decimal` as a
  bare numeric token.  The obvious workaround -- encode it as a marker string
  and strip the quotes afterwards with a regex -- is unsound: a genuine *string*
  value of ``"14.0"`` matches the same pattern and silently becomes the number
  ``14.0``.  Walking the tree directly costs about forty lines and removes the
  ambiguity entirely.  String escaping still delegates to ``json.dumps`` for one
  scalar at a time, where it is exactly correct.

Floats are deliberately unsupported.  Geometry and lookup values are ``Decimal``
throughout precisely so formatting is exact and platform-independent; admitting
a float here would reopen that hole.  The one place floats legitimately exist --
numpy predicates inside gates -- never reaches serialisation.
"""

from __future__ import annotations

import hashlib
import json
from decimal import Decimal
from typing import Any

from pharma_layout.errors import InvariantError

__all__ = ["canonical_bytes", "canonical_json", "digest_of", "load_json_decimal"]

_DIGEST_PREFIX_LEN = 12


def _reject(obj: object) -> InvariantError:
    """Build the error for a type with no canonical representation."""
    if isinstance(obj, float):
        return InvariantError(
            "E-INV-003",
            "A float reached canonical serialisation. Geometry and lookup values must be "
            "Decimal so their formatting is exact and platform-independent.",
            context={"value": repr(obj)},
        )
    if isinstance(obj, frozenset | set):
        return InvariantError(
            "E-INV-002",
            f"Refusing to serialise an unordered {type(obj).__name__}; iteration order is not "
            "part of the object's identity and would leak into output.",
            context={"value": repr(obj)[:200]},
        )
    return InvariantError(
        "E-INV-001",
        f"No canonical JSON representation for {type(obj).__name__}.",
        context={"value": repr(obj)[:200]},
    )


def _decimal_token(value: Decimal) -> str:
    """Render a Decimal as a JSON number token, preserving its stored digits.

    ``str()`` keeps trailing zeros and the original exponent form, both of which
    are valid JSON numbers, so a value authored as ``14.0`` stays ``14.0``
    rather than collapsing to ``14``.  Non-finite Decimals have no JSON
    representation at all and are rejected rather than emitted as the bare words
    ``NaN`` or ``Infinity``, which would produce a file no strict parser accepts.
    """
    if not value.is_finite():
        raise InvariantError(
            "E-INV-004",
            f"Decimal {value} is not finite and has no JSON representation.",
            context={"value": str(value)},
        )
    return str(value)


def _emit(obj: object, out: list[str], indent: int | None, level: int) -> None:  # noqa: PLR0911
    """Append the canonical encoding of ``obj`` to ``out``.

    One early return per admissible type.  Splitting this to satisfy a
    return-count limit would separate the type checks from each other, and their
    *order* is the correctness property worth protecting: ``bool`` is a subclass
    of ``int``, so it must be tested first or ``True`` would serialise as ``1``.
    Keeping the ladder in one place makes that ordering reviewable at a glance.
    """
    if obj is None:
        out.append("null")
        return
    if obj is True:
        out.append("true")
        return
    if obj is False:
        out.append("false")
        return
    if isinstance(obj, int):
        out.append(str(obj))
        return
    if isinstance(obj, Decimal):
        out.append(_decimal_token(obj))
        return
    if isinstance(obj, str):
        # json.dumps on a lone string is exactly the escaping we want, and it is
        # unambiguous because the result is consumed as a complete token.
        out.append(json.dumps(obj, ensure_ascii=False))
        return
    if isinstance(obj, dict):
        _emit_mapping(obj, out, indent, level)
        return
    if isinstance(obj, list | tuple):
        _emit_sequence(obj, out, indent, level)
        return
    raise _reject(obj)


def _pad(indent: int | None, level: int) -> str:
    return "" if indent is None else "\n" + " " * (indent * level)


def _emit_mapping(obj: dict[Any, Any], out: list[str], indent: int | None, level: int) -> None:
    if not obj:
        out.append("{}")
        return
    inner, outer = _pad(indent, level + 1), _pad(indent, level)
    colon = ":" if indent is None else ": "
    out.append("{")
    # Keys are stringified before sorting so a mixed-key mapping still has one
    # deterministic order rather than raising on an int-vs-str comparison.
    for i, (key, value) in enumerate(sorted(obj.items(), key=lambda kv: str(kv[0]))):
        if i:
            out.append(",")
        out.append(inner)
        out.append(json.dumps(str(key), ensure_ascii=False))
        out.append(colon)
        _emit(value, out, indent, level + 1)
    out.append(outer)
    out.append("}")


def _emit_sequence(
    obj: list[Any] | tuple[Any, ...], out: list[str], indent: int | None, level: int
) -> None:
    if not obj:
        out.append("[]")
        return
    inner, outer = _pad(indent, level + 1), _pad(indent, level)
    out.append("[")
    for i, value in enumerate(obj):
        if i:
            out.append(",")
        out.append(inner)
        _emit(value, out, indent, level + 1)
    out.append(outer)
    out.append("]")


def canonical_json(obj: object, *, indent: int | None = None) -> str:
    """Serialise to canonical JSON.

    ``indent`` is for human-readable artifacts only (``model.json`` on disk).  It
    does not affect :func:`digest_of`, which always digests the compact form, so
    pretty-printing a file never changes its recorded digest.
    """
    out: list[str] = []
    _emit(obj, out, indent, 0)
    return "".join(out)


def canonical_bytes(obj: object) -> bytes:
    """Canonical JSON as UTF-8 bytes -- the exact input to :func:`digest_of`."""
    return canonical_json(obj).encode("utf-8")


def digest_of(obj: object, *, length: int = _DIGEST_PREFIX_LEN) -> str:
    """SHA-256 of the canonical form, truncated for display.

    Truncation is for readability in banners and console output.  ``length=64``
    gives the full hex digest where a comparison needs one.
    """
    return hashlib.sha256(canonical_bytes(obj)).hexdigest()[:length]


def load_json_decimal(text: str) -> Any:
    """Parse JSON with every non-integer number as :class:`~decimal.Decimal`.

    This is the *only* sanctioned way to read config and model files.  Plain
    ``json.load`` yields floats, and a float that reaches a coordinate makes the
    output non-reproducible across platforms in the last decimal place.
    """
    return json.loads(text, parse_float=Decimal)
