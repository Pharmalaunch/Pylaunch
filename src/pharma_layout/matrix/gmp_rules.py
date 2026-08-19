"""Step 2 §6 -- the plant requirement's wording, where it differs from the source.

§6 normalises what Tab 1 says about SIP, environmental monitoring and HVAC. It
never edits Tab 2: the product-level record is what the source stated, and this
is what the plant is being asked to buy.

**Every rule returns its note.** §9 requires the Summary Tab to list every
normalisation that changes Tab-1 wording, by requirement, option and source
record. A rule that returned only its value would make that report impossible to
build without running the rule twice and diffing it.

The rules themselves live in the config pack rather than here. A GMP judgement
an engineer can read and correct in a reviewed file is worth more than one
spelled into a conditional, and §6 is explicit that these are judgements about
wording rather than derivations from data.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

__all__ = ["normalise_em", "normalise_hvac", "normalise_sip"]

_SIP_NOTE = (
    "SIP normalised to No: the unit performs a sterilisation or depyrogenation "
    "cycle; no installed process circuit is sterilised in place (§6.1)."
)
_EM_NOTE = (
    "Grade A environmental monitoring stated per operation and CCS rather than "
    "by frequency (§6.2)."
)
_HVAC_NOTE = "HVAC value labelled a design basis rather than a regulatory constant (§6.3)."


def normalise_sip(
    category: str,
    name: str,
    source: str,
    rules: Mapping[str, Any],
) -> tuple[str, str]:
    """§6.1 -- separate sterilisation equipment from sterilisation-in-place.

    Only ever removes a claim. Promoting a No to a Yes would invent a requirement
    the source never stated, and §6.1 asks for the opposite correction.
    """
    if not str(source).strip().casefold().startswith("y"):
        return source, ""
    haystack = f"{category} {name}".casefold()
    words = rules.get("sip", {}).get("cycle_equipment", ())
    if any(str(word).casefold() in haystack for word in words):
        return "No", _SIP_NOTE
    return source, ""


def normalise_em(grade: str, source: str, rules: Mapping[str, Any]) -> tuple[str, str]:
    """§6.2 -- Grade A monitoring is stated per operation, never per shift."""
    em = rules.get("em", {})
    folded = str(grade).casefold()
    if any(folded.startswith(str(p).casefold()) for p in em.get("grade_a_prefixes", ())):
        return str(em.get("grade_a_text", source)), _EM_NOTE
    return source, ""


def normalise_hvac(value: str, rules: Mapping[str, Any]) -> tuple[str, str]:
    """§6.3 -- a numeric HVAC figure is a planning basis, and says so."""
    text = str(value).strip()
    if not text:
        return text, ""
    label = str(rules.get("hvac", {}).get("label", "")).strip()
    return (f"{text} — {label}" if label else text), (_HVAC_NOTE if label else "")
