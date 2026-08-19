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
    r"""§6.1 -- separate sterilisation equipment from sterilisation-in-place.

    Only ever removes a claim. Promoting a No to a Yes would invent a requirement
    the source never stated, and §6.1 asks for the opposite correction.

    **The cycle-equipment match is whole-word (§6.1, R12).** A plain
    containment test matched "washer" inside "Dishwasher-adjacent Skid" and
    turned a real, source-stated SIP requirement into "No". Because this rule
    only ever removes a claim, that direction of error clears a GMP
    requirement the source actually stated rather than adding a spurious one
    -- the governing script forbids a compliance downgrade like that outright.
    The lookarounds ``(?<!\w)``/``(?!\w)`` are the same form used in
    `normalise_hvac`'s marker match, correct for the hyphenated and
    multi-word entries in ``cycle_equipment`` (e.g. "dry-heat",
    "depyrogenation tunnel") where ``\b`` is not reliable.
    """
    if not str(source).strip().casefold().startswith("y"):
        return source, ""
    haystack = f"{category} {name}".casefold()
    words = rules.get("sip", {}).get("cycle_equipment", ())
    if any(
        re.search(rf"(?<!\w){re.escape(str(word))}(?!\w)", haystack, re.IGNORECASE)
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

    **The marker match is whole-word (§6.3, R11).** A plain substring test
    labelled "ISO 8 area, no particulate control" -- an ISO classification,
    not a planning figure -- because "particulate" contains "pa". That is the
    exact mislabelling R10 exists to prevent, so a marker must match a whole
    word, not land inside a longer one. The lookarounds ``(?<!\w)`` /
    ``(?!\w)`` are used rather than ``\b``: two markers (``m3/h``, ``l/s``)
    end in a non-word character, where ``\b`` does not behave consistently,
    and the lookarounds are correct for all seven.

    Anything that fails either check, including an empty value, is returned
    unchanged with an empty note.
    """
    text = str(value).strip()
    if not text:
        return text, ""
    hvac = rules.get("hvac", {})
    label = str(hvac.get("label", "")).strip()
    markers = hvac.get("numeric_markers", ())
    if not label or not re.search(r"\d", text):
        return text, ""
    if not any(
        re.search(rf"(?<!\w){re.escape(str(marker))}(?!\w)", text, re.IGNORECASE)
        for marker in markers
    ):
        return text, ""
    return f"{text} — {label}", _HVAC_NOTE
