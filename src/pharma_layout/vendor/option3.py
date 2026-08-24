"""Step 3 §2A and §7B -- Option 3 as a tier, not a price.

Tab 1 labels the third Option "3 - Lowest-cost", because that is the *register's*
question: which architecture is cheapest to build. §2A overrides what that label
means for vendor selection -- Option 3 "is not a cheapest-equipment tier and must
not be populated merely by the lowest visible price" -- and gives it a job
instead:

    Surface strong, established pharmaceutical-equipment manufacturers and
    credible model/model-family candidates that may otherwise be omitted
    because exact model price, dimensions, utilities, clearances or other
    vendor data are not accessible through approval-free evidence.

So Option 3 is where a good OEM that publishes nothing is allowed to stay
visible. **The whole of this module is the boundary that makes that safe.** §2A
permits a candidate to be shown on incomplete evidence and forbids the same
incompleteness being read as a GMP pass, and those two rules pull opposite ways:

* §2A's NO ASSUMED GMP PASS names nine facts -- product contact, cleaning,
  sterilisation, barrier, containment, safety controls, data integrity,
  environment, qualification -- that "may not be assumed compliant solely from
  OEM reputation or a comparable model";
* §9's OPTION 3 VISIBILITY EXCEPTION -- "NOT A COMPLIANCE EXCEPTION" in its own
  heading -- lets such a candidate remain in Vendor Options flagged
  `CONDITIONAL_CANDIDATE`, and forbids it "driving FACILITY_INPUT_READY".

The distinction the exception turns on is one this package already computes.
§9's gates end in three states, and only one of them is an *evidence gap*: a
`REJECTED` candidate was shown incompatible, while `HARD_GATE_UNRESOLVED` means
nobody could establish the fact. §2A's exception is for the second -- it exists
so a brand does not disappear for want of a datasheet -- and applying it to the
first would keep a machine that is known not to fit.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:  # pragma: no cover - typing only
    from pharma_layout.vendor.gates import GateReport
    from pharma_layout.vendor.model import VendorModel

__all__ = [
    "CONDITIONAL_CANDIDATE",
    "DEPTH",
    "FAMILY_LEVEL",
    "FAMILY_SUFFIX",
    "LIMITED_PUBLIC_DATA",
    "REPUTABLE_OEM_TIER",
    "VENDOR_CONFIRMATION_REQUIRED",
    "conditional",
    "flags_for",
    "is_family_level",
    "is_option3",
    "ordinal",
    "slots_for",
]

#: §2A: "retain up to three distinct reputable-OEM candidates per Equipment
#: Requirement ID + Option 3 + Configuration Variant when they add genuine
#: decision value". A ceiling, like §13's two -- §2A also says "Stop at fewer
#: candidates when evidence is insufficient", so a cluster holding two answers
#: emits two and is not short of anything.
DEPTH: Final = 3

#: §2A's flags, verbatim. Each is matched literally by somebody filtering the
#: sheet, so a paraphrase is a flag nobody finds.
LIMITED_PUBLIC_DATA: Final = "OPTION3_LIMITED_PUBLIC_DATA"
VENDOR_CONFIRMATION_REQUIRED: Final = "VENDOR_CONFIRMATION_REQUIRED"
CONDITIONAL_CANDIDATE: Final = "CONDITIONAL_CANDIDATE"
FAMILY_LEVEL: Final = "OPTION3_FAMILY_LEVEL"

#: What every Option 3 row says about which contract it was selected under.
#: Not one of §2A's named flags -- it is the flag the *reference output* carries
#: on all seventy-three of its Option 3 rows, and it earns its place: without it
#: a reader cannot tell an Option 3 row selected under §2A from one selected as
#: Tab 1's "Lowest-cost", and A25's whole subject is that difference.
REPUTABLE_OEM_TIER: Final = "OPTION3_REPUTABLE_OEM_TIER"

#: §2A's MODEL IDENTITY RULE: where "only a genuine manufacturer product family
#: is supportable, Option 3 may use the verified family name followed by ' -
#: exact model/configuration TBC' in Equipment Model Name". Verbatim, including
#: the leading space, because it is compared against a cell.
FAMILY_SUFFIX: Final = " - exact model/configuration TBC"

#: §9's middle outcome -- the one §2A's exception is for. Named here rather than
#: imported so this module stays a leaf: `gates` is what produces the report
#: this is compared against, and importing it back would be a cycle.
_EVIDENCE_GAP: Final = "HARD_GATE_UNRESOLVED"

#: Which Option §2A's contract governs. Distinct from :data:`DEPTH` although both
#: are three: one is which tier this is, the other is how many candidates it may
#: hold, and a single constant serving both would tie two unrelated rules
#: together.
_TIER: Final = 3

_ORDINAL = re.compile(r"^\s*(\d+)")


def ordinal(option: str) -> int | None:
    """The Option's number, read off Tab 1's own label.

    Tab 1 writes prose -- `3 - Lowest-cost` -- and §2A addresses "Option 3", so
    the number has to be recovered rather than matched. ``None`` where the label
    carries none: §2A's rules apply to Option 3 and to nothing else, and a
    default here would apply them to a tier that never asked for them.
    """
    found = _ORDINAL.match(option)
    return int(found.group(1)) if found else None


def is_option3(option: str) -> bool:
    """Whether §2A's contract governs this row's candidate selection."""
    return ordinal(option) == _TIER


def slots_for(option: str, *, held: int) -> tuple[int, ...]:
    """The Choice slots this Option's rows occupy, given what the cache holds.

    Options 1 and 2 keep §13's two, unconditionally: §13 makes two "a ceiling
    conditioned on verification" and `options.choices_for` is what decides how
    many of the two state a machine.

    Option 3 takes §2A's third **only when a third candidate was researched.**
    §2A's depth rule is a ceiling with a floor written into it -- "Stop at fewer
    candidates when evidence is insufficient or the additional candidate adds no
    material value" -- and a slot the cache cannot fill is a row stating
    `UNRESOLVED` forty-four times. That is not a candidate a customer weighs; it
    is the appearance of one.
    """
    base = (1, 2)
    if is_option3(option) and held >= DEPTH:
        return (*base, DEPTH)
    return base


def is_family_level(model_name: str) -> bool:
    """Whether the model names a family rather than an exact configuration.

    §2A allows this "only in Option 3" and says it "never implies an exact
    manufacturer specification" -- so a row carrying it must also carry
    `OPTION3_FAMILY_LEVEL` and `VENDOR_CONFIRMATION_REQUIRED`, which
    :func:`flags_for` is what guarantees.
    """
    return model_name.endswith(FAMILY_SUFFIX)


def conditional(option: str, report: GateReport) -> bool:
    """Whether §9's visibility exception applies to this candidate.

    Three conditions, all of them necessary:

    * the row is Option 3 -- §9 grants the exception nowhere else;
    * the candidate exists, so there is an identity to keep visible;
    * its gates ended in an **evidence gap** rather than a rejection.

    The third is the one worth stating twice. §9's exception exists so "good
    brands" do not "disappear from the comparison" for want of a published
    datasheet. A `REJECTED` candidate did not fail to be researched -- it was
    researched and found incompatible, and keeping it visible under a flag that
    says "vendor confirmation required" would misdescribe what happened.
    """
    return is_option3(option) and report.status == _EVIDENCE_GAP


def flags_for(option: str, model: VendorModel | None, report: GateReport) -> tuple[str, ...]:
    """§2A's and §7B's flags for one row, in a stable order.

    Empty for any row outside Option 3: §2A's contract is about that tier, and
    a `VENDOR_CONFIRMATION_REQUIRED` on an Option 1 row would say something
    §2A never claimed.

    An Option 3 row that named a model always carries the tier flag, because
    being selected under §2A rather than under Tab 1's "Lowest-cost" label is a
    fact about the row whatever else it also holds. The rest are conditional,
    and both of the conditions come from §2A's own text:

    * a family-level identity, which §2A permits only here and only alongside
      `OPTION3_FAMILY_LEVEL; VENDOR_CONFIRMATION_REQUIRED`;
    * an unresolved hard gate, which §9 requires be flagged
      `CONDITIONAL_CANDIDATE; OPTION3_LIMITED_PUBLIC_DATA;
      VENDOR_CONFIRMATION_REQUIRED`.
    """
    if model is None or not is_option3(option):
        return ()
    flags = [REPUTABLE_OEM_TIER]
    if is_family_level(model.model):
        flags.extend((FAMILY_LEVEL, VENDOR_CONFIRMATION_REQUIRED))
    if conditional(option, report):
        flags.extend((CONDITIONAL_CANDIDATE, LIMITED_PUBLIC_DATA, VENDOR_CONFIRMATION_REQUIRED))
    # Order-preserving de-duplication: `VENDOR_CONFIRMATION_REQUIRED` is asked
    # for by both rules and a cell naming it twice reads as two findings.
    return tuple(dict.fromkeys(flags))
