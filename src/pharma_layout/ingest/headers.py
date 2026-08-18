"""Mapping source column headers onto canonical fields.

Matching is on a slug -- case-folded, accent-stripped, punctuation removed -- so
``Contact Product? (Yes/No)``, ``Option (1/2/3)`` and
``Ingredient Names or Input Material`` all resolve without a branch per schema
family. Four workbooks were supplied and they share no single header list; a
per-family reader would have been four readers, and a fifth file would need a
fifth.

Two properties matter more than the matching itself.

**Position is never used.** One supplied workbook moves the option column from
index 38 to index 4 and the production columns from 4-6 to 20-22. Anything
reading by position would silently pick up ``Strength`` where it expected
``Dosage Form`` -- a wrong value rather than an error, which is worse.

**A miss reports its nearest neighbour.** When a required field has no match,
the error names the closest unmatched header and the exact config key that
would accept it. That turns a dead end into a one-line edit, which is the
difference between a usable tool and one that needs its author present.
"""

from __future__ import annotations

import difflib
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass

from pharma_layout.config.resolved import ResolvedConfig
from pharma_layout.digest import digest_of
from pharma_layout.errors import IngestError
from pharma_layout.text import norm, slug

__all__ = [
    "FieldMap",
    "FieldSpec",
    "build_field_specs",
    "columns_by_position",
    "resolve_headers",
]

_SUGGESTION_CUTOFF = 0.55


@dataclass(frozen=True, slots=True)
class FieldSpec:
    """One canonical field and the headers that satisfy it."""

    name: str
    required: bool
    kind: str
    aliases: tuple[str, ...]
    note: str

    @property
    def slugs(self) -> frozenset[str]:
        return frozenset(slug(a) for a in self.aliases)


@dataclass(frozen=True, slots=True)
class FieldMap:
    """The resolved mapping for one worksheet."""

    #: canonical field name -> the source header it came from
    resolved: tuple[tuple[str, str], ...]
    #: source headers that matched nothing
    unmatched_headers: tuple[str, ...]
    #: optional canonical fields with no source column
    absent_optional: tuple[str, ...]
    #: header row index, zero-based within the sheet
    header_row: int

    def column_for(self, field: str) -> str | None:
        return next((src for name, src in self.resolved if name == field), None)

    def has(self, field: str) -> bool:
        return any(name == field for name, _ in self.resolved)

    @property
    def field_names(self) -> tuple[str, ...]:
        return tuple(name for name, _ in self.resolved)

    def fingerprint(self) -> str:
        """A stable identifier for this schema shape.

        Lets a project pin behaviour per source family -- which reading of
        Equipment Category to assume, for instance -- without the reader
        carrying a list of known workbooks.
        """
        return digest_of(sorted(self.field_names), length=8)


def columns_by_position(
    header: Sequence[object],
    config: ResolvedConfig,
    *,
    aliases: Mapping[str, str] | None = None,
) -> dict[int, str]:
    """Which canonical field each column of a header row states, if any.

    :func:`resolve_headers` answers "which header satisfies this field", which
    is the wrong shape for a reader walking cells: it has a position and wants
    a field name. This turns one into the other, and is the only place that
    conversion is done -- both readings of a Step 2 workbook and the Vendor
    List's own reading share it, so a header that resolves for one resolves for
    all three.

    ``aliases`` maps a header spelling to a canonical field directly, for the
    spellings only one file family uses and which the shared alias table --
    every other source is read through it -- should not have to carry.

    Both sides are compared after :func:`norm`, because that is what
    :func:`resolve_headers` resolved its own side to. Comparing merely-stripped
    text against it meant a header needing normalisation -- a double space, a
    non-breaking space -- resolved in the field map and then matched no
    position, so its column silently stopped being read.
    """
    text = {position: norm(cell) for position, cell in enumerate(header)}
    field_map = resolve_headers(header, build_field_specs(config))
    columns = {
        position: name
        for name, source in field_map.resolved
        for position, spelling in text.items()
        if spelling == source
    }
    for position, spelling in text.items():
        alias = (aliases or {}).get(spelling.casefold())
        if alias is not None:
            columns[position] = alias
    return columns


def build_field_specs(config: ResolvedConfig) -> tuple[FieldSpec, ...]:
    """Read the field table from config, sorted for determinism."""
    fields = config.mapping("ingest.fields")
    specs = [
        FieldSpec(
            name=str(name),
            required=bool(spec["required"]),
            kind=str(spec.get("type", "string")),
            aliases=tuple(str(a) for a in spec["aliases"]),
            note=str(spec.get("note", "")),
        )
        for name, spec in fields.items()
    ]
    return tuple(sorted(specs, key=lambda s: s.name))


def resolve_headers(
    headers: Sequence[object], specs: Iterable[FieldSpec], *, header_row: int = 0
) -> FieldMap:
    """Match a row of source headers against the canonical fields.

    Does not raise on a missing required field -- the caller decides whether an
    incomplete match is a rejection or just a low score, because sheet
    selection needs to compare several candidates before rejecting any.
    """
    specs = tuple(specs)
    by_slug: dict[str, str] = {}

    for raw in headers:
        text = norm(raw)
        if not text:
            continue
        key = slug(text)
        if not key:
            continue
        # Two source headers with the same slug: the later wins, and the
        # duplicate-target check below catches it if both claim one field.
        by_slug[key] = text

    resolved: list[tuple[str, str]] = []
    claimed: set[str] = set()
    for spec in specs:
        # Collect *every* alias present, not the first. Stopping at the first
        # match would silently pick whichever alias happens to be enumerated
        # earlier when a sheet carries two columns for one field -- discarding
        # the other without anyone noticing, which is exactly the ambiguity the
        # check below exists to surface.
        hits = sorted({by_slug[c] for c in spec.slugs if c in by_slug})
        if not hits:
            continue
        if len(hits) > 1:
            raise IngestError(
                "E-ING-007",
                f"{len(hits)} columns map to the canonical field {spec.name!r}: "
                f"{', '.join(repr(h) for h in hits)}.",
                remediation=f"Remove an alias from `ingest.fields.{spec.name}.aliases`, or "
                "rename one of the columns. Picking either silently would discard the other.",
                context={"field": spec.name, "columns": ", ".join(hits)},
            )
        resolved.append((spec.name, hits[0]))
        claimed.update(c for c in spec.slugs if c in by_slug)

    unmatched = tuple(sorted(text for key, text in by_slug.items() if key not in claimed))
    matched = {name for name, _ in resolved}
    absent_optional = tuple(
        sorted(s.name for s in specs if not s.required and s.name not in matched)
    )

    return FieldMap(
        resolved=tuple(sorted(resolved)),
        unmatched_headers=unmatched,
        absent_optional=absent_optional,
        header_row=header_row,
    )


def missing_required(field_map: FieldMap, specs: Iterable[FieldSpec]) -> tuple[FieldSpec, ...]:
    return tuple(s for s in specs if s.required and not field_map.has(s.name))


def _nearest_header(spec: FieldSpec, candidates: Sequence[str]) -> str | None:
    """Closest unmatched header to any of a field's aliases.

    Every alias is tried, not just the first: a workbook writing
    "Manufacturing Operations" should be matched against the alias that is one
    character away, whichever position it happens to occupy in the list.
    Comparison is on the slug, so spacing and punctuation do not mask a match
    that is really about the words.
    """
    if not candidates:
        return None
    by_slug = {slug(c): c for c in candidates}
    best: tuple[float, str] | None = None
    for alias in spec.aliases:
        for match in difflib.get_close_matches(
            slug(alias), list(by_slug), n=1, cutoff=_SUGGESTION_CUTOFF
        ):
            score = difflib.SequenceMatcher(None, slug(alias), match).ratio()
            if best is None or score > best[0]:
                best = (score, by_slug[match])
    return best[1] if best else None


def describe_gap(
    field_map: FieldMap, specs: Iterable[FieldSpec], *, sheet: str, path: str
) -> IngestError:
    """Build the rejection message for a sheet that cannot be used.

    The nearest-neighbour suggestion is the highest-value part of this module.
    A user reading ``manufacturing_operation  nearest: "Actual Manufacturing
    Process"`` knows immediately both what went wrong and what to add.
    """
    missing = missing_required(field_map, specs)
    lines: list[str] = []
    for spec in missing:
        nearest = _nearest_header(spec, field_map.unmatched_headers)
        lines.append(f"  {spec.name}" + (f'   nearest header: "{nearest}"' if nearest else ""))
        if nearest:
            lines.append(f'      to accept it: ingest.fields.{spec.name}.aliases += ["{nearest}"]')
        elif spec.note:
            lines.append(f"      {spec.note}")

    return IngestError(
        "E-ING-003",
        f"Sheet {sheet!r} is missing {len(missing)} required field(s).",
        remediation="Missing:\n" + "\n".join(lines),
        context={
            "path": path,
            "sheet": sheet,
            "matched": len(field_map.resolved),
            "unmatched_headers": len(field_map.unmatched_headers),
        },
    )


def degraded_notes(field_map: FieldMap, specs: Iterable[FieldSpec]) -> tuple[str, ...]:
    """What is lost because an optional field is absent.

    Surfaced as a warning rather than swallowed: a matrix with no Ingredient
    column means the segregation keyword check runs against the drug name
    alone, so a segregated API not named in that string goes undetected. That
    is a real reduction in sensitivity and the operator should know.
    """
    lookup = {s.name: s for s in specs}
    return tuple(
        f"{name}: {lookup[name].note}"
        for name in field_map.absent_optional
        if name in lookup and lookup[name].note
    )
