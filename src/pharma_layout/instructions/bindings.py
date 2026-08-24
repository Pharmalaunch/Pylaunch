"""The one place instruction text is consumed at run time.

Every other stage reads a specification through code somebody wrote against it.
The vendor lookup does not: `vendor/prompt.py` holds a template that *is* the
question the script asks, and its docstring says so -- "kept verbatim rather
than paraphrased: the wording is part of the specification". A revised script
that changes that wording changes what the model is asked, and until now the
only way to apply it was to edit Python.

So a bound Step 3 revision may supply the template, and this module is the seam.

**It is validated before it is used, never after.** A template reaches
`str.format` with ten fields; one missing brace and the run dies mid-flight, on
a route that costs money per call. So a candidate is checked whole and either
replaces the default or is refused by name, leaving the default in place.

**A caveat worth stating plainly: on the script committed today this never
fires.** The 24 Aug Step 3 revision expresses the question in prose rather than
as a literal template with braces, so there is nothing here to bind and
`PROMPT` stands. The mechanism is here because the document is the kind of thing
that acquires one, and because a binding that cannot be validated is worse than
no binding at all.
"""

from __future__ import annotations

import re
import string

from pharma_layout.errors import InstructionError

__all__ = ["FIELDS", "find_template", "vendor_prompt"]

#: The ten fields `vendor/filler.py::prompt_for` renders. A candidate template
#: must accept exactly these: a missing one raises `KeyError` mid-run, and an
#: unknown one is a template written against a different caller.
FIELDS: frozenset[str] = frozenset(
    {
        "manufacturing_stage",
        "equipment_category",
        "sterile_boundary",
        "product_contact",
        "cleaning",
        "containment",
        "utilities",
        "cleanroom",
        "automation",
        "scale",
    }
)

#: A fenced block in the extracted Markdown. This is where a script would put a
#: template it wanted used verbatim.
_FENCED = re.compile(r"```[a-zA-Z]*\n(.*?)```", re.DOTALL)

#: How many of the ten fields make a block a *candidate* template. Recognition
#: is deliberately looser than acceptance: a block carrying nine of the ten is
#: obviously meant to be the prompt and obviously broken, and saying so is more
#: use than silently ignoring it and running the built-in wording instead. A
#: block carrying one or two is a code sample, and not this module's business.
_CANDIDATE_FIELDS = len(FIELDS) // 2


def _fields_in(template: str) -> set[str]:
    """Every `{name}` the template substitutes, ignoring `{{` escapes."""
    return {
        name
        for _, name, _, _ in string.Formatter().parse(template)
        if name is not None and name != ""
    }


def find_template(markdown: str) -> str | None:
    """The prompt template a bound script supplies, if it supplies one.

    Located by what it contains rather than by which clause holds it. The
    numbering is not stable enough to key on: the 24 Aug Step 3 revision renamed
    §7.2-§7.5 to §7A and §7B, which is precisely the renumbering that makes
    every "§7.4's template" comment in the code point at nothing.
    """
    for match in _FENCED.finditer(markdown):
        block = match.group(1)
        if len(_fields_in(block) & FIELDS) >= _CANDIDATE_FIELDS:
            return block.strip("\n")
    return None


def vendor_prompt(default: str, bound_markdown: str | None) -> str:
    """The template to render the vendor question with.

    `default` is passed in rather than imported: this package sits before every
    stage in the import order, and reaching into `vendor` to fetch its own
    constant would be the one thing that position exists to prevent.
    """
    if not bound_markdown:
        return default
    candidate = find_template(bound_markdown)
    if candidate is None:
        return default

    present = _fields_in(candidate)
    missing = sorted(FIELDS - present)
    unknown = sorted(present - FIELDS)
    if missing or unknown:
        raise InstructionError(
            "E-INS-020",
            "The bound Step 3 script supplies a prompt template that does not fit the "
            "question this build asks: "
            + ", ".join(
                part
                for part in (
                    f"missing {', '.join(missing)}" if missing else "",
                    f"unknown {', '.join(unknown)}" if unknown else "",
                )
                if part
            )
            + ".",
            remediation="Correct the template in the script, or unbind the revision to fall "
            "back to the built-in wording.",
            context={"missing": missing, "unknown": unknown},
        )
    return candidate


def caching_warning(template: str) -> str | None:
    """Whether this template throws away prefix caching, and why.

    The built-in wording states the ten identifying fields *last*, and that
    ordering is load-bearing rather than stylistic: a cache hit on the API route
    is a prefix match, so a template that opens with the fields shares no prefix
    between two questions and pays full price on every call. Worth a sentence
    when somebody's revision quietly reverses it.
    """
    positions = [template.find("{" + field + "}") for field in FIELDS]
    found = [p for p in positions if p >= 0]
    if not found:
        return None
    if min(found) < len(template) // 2:
        return (
            "This template states its identifying fields near the beginning. The built-in "
            "wording states them last so that the unchanging text forms a shared prefix, "
            "which is what makes prompt caching work on the API route. As written, every "
            "question pays for the whole template."
        )
    return None
