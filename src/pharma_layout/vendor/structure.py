"""Step 3 §4 -- requirement decomposition and composite-equipment logic.

§4 classifies each Equipment Requirement ID into one of five structures, and is
explicit that the classification rests on "the full intended function and
process/GMP architecture, not merely the equipment name". That forbids keying on
the name *alone*; it does not forbid reading the name at all, and the register
gives no other signal for the distinction between a machine and an OEM line. So
the two rules that change how a row is sized and released -- site-configured and
composite -- require the GMP architecture to agree with the noun, and the rest
fall through to SINGLE.

**The order matters.** `Material Receipt & Verification System` carries a `&` and
would be COMPOSITE_MANDATORY if the composite test ran before the site-configured
one; it is a non-contact, unclassified goods-receipt workflow, which is exactly
§4's SITE_CONFIGURED_SYSTEM. Measured on the tracked register, the order below
yields 57 SINGLE, 18 INTEGRATED_ASSEMBLY, 15 SITE_CONFIGURED_SYSTEM and zero
composites -- and zero is the right answer there, because the register has
already decomposed its composites into separate Equipment Requirement IDs
(Lyophilizer and Partial Stoppering Unit are two requirements, not one).
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:  # pragma: no cover - typing only
    from pharma_layout.matrix.plantsource import PlantSource, Requirement

__all__ = ["STRUCTURES", "components_of", "structure_of", "structures_in"]

#: §4's table, in §4's order.
STRUCTURES: Final[tuple[str, ...]] = (
    "SINGLE",
    "INTEGRATED_ASSEMBLY",
    "COMPOSITE_MANDATORY",
    "ALTERNATIVE_ARCHITECTURE",
    "SITE_CONFIGURED_SYSTEM",
)

#: What an OEM sells as one defined assembly. Matched as whole words: a
#: substring test would call anything "inline" or "baseline" an assembly.
_ASSEMBLY_WORDS: Final[frozenset[str]] = frozenset(("line", "skid", "tunnel", "train"))

#: §4's own examples of a facility-configured system rather than a machine:
#: "racking/storage/utility distribution".
_SITE_WORDS: Final[frozenset[str]] = frozenset(
    ("storage", "warehouse", "racking", "distribution", "documentation", "receipt")
)

#: Conjunctions that join two *mandatory* technologies, longest first so
#: "followed by" is not reached by a shorter rule. `/` is deliberately absent:
#: "Powder Blending / Sizing Unit" is one machine that does either, and reading
#: alternation as conjunction turns thirty requirements composite.
_JOINERS: Final[tuple[str, ...]] = ("followed by", "&", "+", "and")

_YES: Final = "y"

#: How a register spells "this room carries no classification". The same three
#: `budgets._classified` uses, and for the same reason: Step 1 fills the column
#: on every row, so presence alone cannot stand in for "is this classified".
_UNCLASSIFIED_MARKERS: Final[tuple[str, ...]] = ("unclassified", "not-classified", "cnc")


def _words(value: str) -> frozenset[str]:
    return frozenset(re.findall(r"[a-z]+", value.casefold()))


def _states(value: str) -> bool:
    return value.strip().casefold().startswith(_YES)


def _classified(grade: str) -> bool:
    """Whether a `Cleanroom Grade` cell names an actual classification."""
    folded = " ".join(grade.split()).casefold()
    return bool(folded) and not any(marker in folded for marker in _UNCLASSIFIED_MARKERS)


def _split_composite(category: str) -> tuple[str, ...]:
    """The two-or-more technologies a category names, or ``()``.

    An alphabetic joiner is matched with surrounding whitespace so "and" does
    not split "Sandwich"; a symbolic one tolerates none, because "A&B" and
    "A & B" are the same category spelled two ways.
    """
    for joiner in _JOINERS:
        escaped = re.escape(joiner)
        pattern = rf"\s+{escaped}\s+" if joiner.isalpha() else rf"\s*{escaped}\s*"
        parts = [part.strip() for part in re.split(pattern, category, flags=re.IGNORECASE)]
        if len(parts) > 1 and all(parts):
            return tuple(parts)
    return ()


def structure_of(requirement: Requirement, *, variants: int) -> str:
    """§4's structure for one requirement.

    ``variants`` is how many distinct Configuration Variants this requirement's
    Equipment Requirement ID carries across the register -- a property of the
    set, not of the row, which is why it is passed in rather than read off
    ``requirement``. §4 represents each technically valid architecture *as a
    distinct Configuration Variant*, so more than one is what
    ALTERNATIVE_ARCHITECTURE looks like from here.
    """
    if variants < 1:
        msg = "a requirement carries at least one Configuration Variant"
        raise ValueError(msg)
    if variants > 1:
        return "ALTERNATIVE_ARCHITECTURE"

    words = _words(requirement.category)
    # The architecture has to agree with the noun, not merely the noun: a
    # classified, product-contact vessel called a "storage vessel" is a machine,
    # and §4 forbids giving a site-configured system a model footprint.
    if (
        words & _SITE_WORDS
        and not _states(requirement.contact_product)
        and not _classified(requirement.grade)
    ):
        return "SITE_CONFIGURED_SYSTEM"
    if _split_composite(requirement.category):
        return "COMPOSITE_MANDATORY"
    if words & _ASSEMBLY_WORDS:
        return "INTEGRATED_ASSEMBLY"
    return "SINGLE"


def components_of(requirement: Requirement) -> tuple[str, ...]:
    """§4's deterministic Component IDs, or ``()`` for a non-composite.

    §4: "retain the original Equipment Requirement ID and add deterministic
    Component IDs such as C01, C02" -- so the components are labelled in the
    order the category names them, and the requirement's own ID is untouched.
    """
    parts = _split_composite(requirement.category)
    return tuple(f"C{index:02d}: {part}" for index, part in enumerate(parts, start=1))


def structures_in(source: PlantSource) -> dict[tuple[str, str, str], str]:
    """Every requirement's structure, keyed by §18's join key.

    One pass to count each Equipment Requirement ID's distinct Configuration
    Variants, then one pass to classify -- because ALTERNATIVE_ARCHITECTURE is
    decided by the set and cannot be read off a single row.
    """
    variants: dict[str, set[str]] = {}
    for requirement in source.requirements:
        variants.setdefault(requirement.rid, set()).add(requirement.variant)
    return {
        requirement.key: structure_of(requirement, variants=len(variants[requirement.rid]))
        for requirement in source.requirements
    }
