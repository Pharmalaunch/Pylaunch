"""Dosage-form archetype classification (Step 1 §4).

**Only the drug's own row may decide.** §4 forbids consulting any name-specific
fact about the API -- its solubility, its stability, how the innovator makes it.
The reason is auditability at scale: a classification that came from knowing
something about a particular molecule cannot be checked against the source file,
and does not survive contact with a 300-drug list of unfamiliar names. So every
rule below reads only Drug Name, Dosage Form and Equivalent text, and every
inference it draws is written into Engineering Notes rather than made quietly.

**Ambiguity is resolved by a stated default, not by knowing better.** "Powder for
injection" genuinely does not say whether the powder is lyophilised in the vial
or filled as a sterile bulk. §4 fixes that with a documented default -- assume
lyophilisation, log that the assumption fired. A fixed rule that is wrong the
same way every time and says so is worth more than a clever one that is right
more often and cannot be audited.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Final

from pharma_layout.matrix.operations import Archetype

__all__ = ["Classification", "classify"]


@dataclass(frozen=True, slots=True)
class Classification:
    """An archetype and every inference that produced it."""

    archetype: str
    notes: tuple[str, ...]
    #: §10(i)'s "Dosage Form pattern": the dosage-form *family* the input text
    #: matched, before §4 resolves a sub-path within it. Two sterile injectables
    #: share this and may still take different §5.2 process cores, which is why
    #: the gate cannot compare archetypes to decide whether the input carried
    #: more than one dosage form -- that would be comparing the derived value
    #: against itself. Defaulted so a `Classification` built by hand still works.
    pattern: str = "unmatched"
    #: §12 -- whether §4's documented default supplied this archetype rather
    #: than the source text determining it. A flag, not something inferred from
    #: the note text: §12 asks for a count, and counting drugs by grepping their
    #: own prose breaks the first time the sentence is reworded.
    defaulted: bool = False


def _words(*fields: str) -> str:
    return " ".join(f.lower() for f in fields if f)


#: Route and presentation keywords. Ordered dictionaries rather than a chain of
#: conditionals so a new archetype is a table entry, and so the matching itself
#: can be shown in the appendix as evidence the lookup was consulted per drug.
_PARENTERAL: Final = re.compile(
    r"\b(?:intravenous|i\.?v\.?|parenteral|injection|injectable|infusion|"
    r"intramuscular|i\.?m\.?|subcutaneous|ampoule|vial)\b"
)
_LYOPHILISED: Final = re.compile(r"lyophili[sz]|freeze[- ]?dried|lyophile")
_POWDER: Final = re.compile(r"\bpowder\b")
#: Language that marks a powder as one reconstituted from a liquid fill, which
#: §4 treats as evidence against the bulk-powder sub-path.
_RECONSTITUTION: Final = re.compile(r"reconstitut|diluent|dissolve[sd]? in|after mixing")
_TERMINAL: Final = re.compile(r"terminal(?:ly)? steril|autoclav")

#: Non-parenteral archetypes, tried in order. First hit wins.
_BY_KEYWORD: Final[tuple[tuple[re.Pattern[str], str], ...]] = (
    (re.compile(r"\b(?:eye|ophthalmic|ocular|eye[- ]?drop)\b"), Archetype.OPHTHALMIC),
    (
        re.compile(r"\b(?:inhal|nasal|nebuli[sz]|mdi|dpi|spray|aerosol)\b"),
        Archetype.NASAL,
    ),
    (
        re.compile(r"\b(?:vaccine|biologic|monoclonal|antibody|mab|recombinant|insulin)\b"),
        Archetype.BIOLOGIC,
    ),
    (
        re.compile(r"\b(?:cream|ointment|gel|topical|lotion|transdermal|patch)\b"),
        Archetype.TOPICAL,
    ),
    (
        re.compile(r"\b(?:syrup|suspension|oral solution|elixir|oral liquid|drops)\b"),
        Archetype.ORAL_LIQUID,
    ),
    (
        re.compile(r"\b(?:tablet|capsule|caplet|oral solid|film[- ]?coated|tab|cap)\b"),
        Archetype.ORAL_SOLID,
    ),
    (
        re.compile(r"\b(?:medical gas|oxygen|nitrous oxide|cylinder)\b"),
        Archetype.MEDICAL_GAS,
    ),
    (
        re.compile(r"\b(?:api|drug substance|active pharmaceutical ingredient|bulk drug)\b"),
        Archetype.API,
    ),
)


def classify(name: str, dosage_form: str = "", equivalent: str = "") -> Classification:
    """The archetype for one drug, from that drug's own row text only."""
    text = _words(name, dosage_form, equivalent)
    notes: list[str] = []

    if _PARENTERAL.search(text):
        return _parenteral(text, notes)

    for pattern, archetype in _BY_KEYWORD:
        if pattern.search(text):
            return Classification(archetype, tuple(notes), pattern=archetype)

    notes.append(
        "Archetype: no dosage-form keyword matched; fell back to the generic "
        "oral-solid sequence per §4, and the Oral solid row of the §5.3 checksum."
    )
    return Classification(Archetype.ORAL_SOLID, tuple(notes), pattern="unmatched", defaulted=True)


#: The one dosage-form family whose sub-paths §4 resolves separately. Named
#: rather than repeated at each return so the three sub-paths cannot drift apart
#: on the value §10(i) compares them by.
_PARENTERAL_PATTERN: Final = "sterile parenteral"


def _parenteral(text: str, notes: list[str]) -> Classification:
    """Which sterile-parenteral sub-path, in the order §4 states them.

    The order matters and is not alphabetical: an explicit lyophilisation
    keyword beats everything, a bare powder beats the default, and a text that
    says only "injection" reaches the documented default rather than being
    guessed at.
    """
    if _LYOPHILISED.search(text):
        return Classification(Archetype.LYOPHILISE, tuple(notes), pattern=_PARENTERAL_PATTERN)

    if _TERMINAL.search(text):
        return Classification(Archetype.TERMINAL, tuple(notes), pattern=_PARENTERAL_PATTERN)

    if _POWDER.search(text) and not _RECONSTITUTION.search(text):
        notes.append(
            "Archetype: inferred the sterile bulk-powder sub-path from 'powder' with "
            "no lyophilisation or reconstitution language present. "
            "'Powder for injection' alone is genuinely ambiguous between the two "
            "sterile-powder sub-paths (§4); this is an inference from the source text, "
            "not a determination."
        )
        return Classification(Archetype.POWDER_FILL, tuple(notes), pattern=_PARENTERAL_PATTERN)

    notes.append(
        "Archetype: the source text did not resolve the sterile-parenteral sub-path, "
        "so §4's documented default applied -- liquid-fill-and-lyophilize, the more "
        "common industrial route across the sterile-injectable category. "
        "Defaulted, not determined from source."
    )
    return Classification(
        Archetype.LYOPHILISE, tuple(notes), pattern=_PARENTERAL_PATTERN, defaulted=True
    )
