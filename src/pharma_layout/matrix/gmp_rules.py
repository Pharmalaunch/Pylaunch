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

import re
from collections.abc import Mapping
from typing import Any

__all__ = ["normalise_em", "normalise_hvac", "normalise_pressure", "normalise_sip"]

_SIP_NOTE = (
    "SIP normalised to No: the unit performs a sterilisation or depyrogenation "
    "cycle; no installed process circuit is sterilised in place (§6.1)."
)
_EM_NOTE = (
    "Grade A environmental monitoring stated per operation and CCS rather than "
    "by frequency (§6.2)."
)
_HVAC_NOTE = "HVAC value labelled a design basis rather than a regulatory constant (§6.3)."
_PRESSURE_NOTE = (
    "Differential pressure stated as a conceptual design basis rather than a "
    "regulatory constant (§6.3)."
)


def normalise_sip(
    category: str,
    name: str,
    source: str,
    rules: Mapping[str, Any],
) -> tuple[str, str]:
    r"""§6.1 -- separate sterilisation equipment from sterilisation-in-place.

    Only ever removes a claim. Promoting a No to a Yes would invent a requirement
    the source never stated, and §6.1 asks for the opposite correction.

    **The cycle-equipment match is whole-word, plural allowed (§6.1, R12,
    R13).** A plain containment test matched "washer" inside
    "Dishwasher-adjacent Skid" and turned a real, source-stated SIP
    requirement into "No". Because this rule only ever removes a claim, that
    direction of error clears a GMP requirement the source actually stated
    rather than adding a spurious one -- the governing script forbids a
    compliance downgrade like that outright. The lookarounds
    ``(?<!\w)``/``(?!\w)`` are the same form used in `normalise_hvac`'s
    marker match, correct for the hyphenated and multi-word entries in
    ``cycle_equipment`` (e.g. "dry-heat", "depyrogenation tunnel") where
    ``\b`` is not reliable. ``(?:s)?`` sits inside them so a cell naming
    "Vial Washers" or "Depyrogenation Tunnels" reads the same as its
    singular: §6.1 turns on what the unit does, never on grammatical number,
    and a plural allowed uniformly here cannot be forgotten the way a plural
    spelled out entry-by-entry in the config pack could.
    """
    if not str(source).strip().casefold().startswith("y"):
        return source, ""
    haystack = f"{category} {name}".casefold()
    words = rules.get("sip", {}).get("cycle_equipment", ())
    if any(
        re.search(rf"(?<!\w){re.escape(str(word))}(?:s)?(?!\w)", haystack, re.IGNORECASE)
        for word in words
    ):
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
    r"""§6.3 -- label a numeric HVAC planning figure as a design basis; leave a
    classification alone.

    A Cleanroom Grade or an HVAC classification -- e.g. "ISO 5 (Grade A) within
    ISO 7 (Grade B) background" -- is a regulatory/quality requirement carried
    from source, not an assumption; labelling it DESIGN BASIS would tell a
    reader that a stated requirement is unverified. Air-change rates, specific
    pressure differentials and similar figures are conceptual engineering
    design bases, and only those earn the label (§6.3). A value only qualifies
    when it names one of the config pack's ``numeric_markers`` (ACH, Pa, m3/h,
    ...) *and* contains a digit.

    **The marker match is whole-word, plural allowed (§6.3, R11, R13).** A
    plain substring test labelled "ISO 8 area, no particulate control" -- an
    ISO classification, not a planning figure -- because "particulate"
    contains "pa". That is the exact mislabelling R10 exists to prevent, so a
    marker must match a whole word, not land inside a longer one. The
    lookarounds ``(?<!\w)`` / ``(?!\w)`` are used rather than ``\b``: two
    markers (``m3/h``, ``l/s``) end in a non-word character, where ``\b``
    does not behave consistently, and the lookarounds are correct for all
    seven. ``(?:s)?`` sits inside them, so "20 air changes per hour" and "12
    pascals differential" are labelled like their singulars -- the plural is
    the ordinary way to write these figures out, and a design basis is not
    less of one for being written in the plural. Allowing it uniformly rather
    than listing plural markers in the config pack keeps the next marker
    added from silently missing one; only ``pa`` -> ``pas`` even spells
    another English word, and the lookarounds require it to stand alone.

    Anything that fails either check, including an empty value, is returned
    unchanged with an empty note.
    """
    return _design_basis(value, rules, "hvac", _HVAC_NOTE)


def normalise_pressure(value: str, rules: Mapping[str, Any]) -> tuple[str, str]:
    """§6.3 -- a differential-pressure planning figure is a design basis.

    The same judgement `normalise_hvac` makes, over the same section, on the
    column beside it. "10-15 Pa" is a figure an engineer chose; "Grade C
    positive to adjacent Grade D" is a cascade direction the source stated, and
    labelling the second tells a reader that something verified is an
    assumption. See :func:`_design_basis` for why they share a body.
    """
    return _design_basis(value, rules, "pressure", _PRESSURE_NOTE)


def _design_basis(
    value: str, rules: Mapping[str, Any], block: str, note: str
) -> tuple[str, str]:
    r"""§6.3's rule, over whichever column's markers ``block`` names.

    Shared rather than copied because the judgement is one judgement, and
    because the regex carries two fixes this codebase found the hard way: the
    lookarounds (R11 -- "particulate" contains "pa", and labelling an ISO
    classification is the mislabelling §6.3 exists to prevent) and the optional
    plural (R13 -- "12 pascals" is not less of a design basis than "12 Pa").
    A second copy would mean the next fix lands in one of them.

    Anything failing either test, including an empty value or an unconfigured
    label, comes back unchanged with an empty note.
    """
    text = str(value).strip()
    settings = rules.get(block, {})
    label = str(settings.get("label", "")).strip()
    if not text or not label or not re.search(r"\d", text):
        return text, ""
    if not any(
        re.search(rf"(?<!\w){re.escape(str(marker))}(?:s)?(?!\w)", text, re.IGNORECASE)
        for marker in settings.get("numeric_markers", ())
    ):
        return text, ""
    return f"{text} — {label}", note
