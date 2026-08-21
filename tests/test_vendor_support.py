"""Step 3 §9 -- the capability side of the hard gates.

§9 is a comparison and the repository held only one side of it: Tab 1 states
what each requirement *demands* on all ten GMP columns, and `VendorModel` stated
what a candidate *is* without one field saying what it *supports*.

The failure this guards is the tautology. A gate that reads the demand column
for both sides passes by construction, and A6 becomes a check that cannot fail.
The second failure it guards is the loose verdict: a reply answering "yes"
has not answered §9's question, and reading it as support is how a
non-compliant machine enters a sterile process on a word nobody defined.
"""

from __future__ import annotations

import pytest

from pharma_layout.vendor.model import SUPPORT_UNKNOWN, SUPPORT_VALUES, VendorModel

#: Every `supports_*` field §9's nine capability gates read.
_SUPPORT_FIELDS = (
    "supports_moc",
    "supports_cleaning",
    "supports_sterilisation",
    "supports_barrier",
    "supports_containment",
    "supports_automation",
    "supports_utilities",
    "supports_environment",
    "supports_qualification",
)


def _raw(**overrides: object) -> dict[str, object]:
    """A minimal reply in the shape `from_json` accepts."""
    fields: dict[str, object] = {
        "rank": 1,
        "equipment_model_name": "M-1",
        "manufacturer": "Maker",
        "approx_cost_inr": 1,
        "market_rating": 4.0,
        "rated_capacity_display": "x",
        "throughput_limited": False,
    }
    fields.update(overrides)
    return fields


class TestTheThreeVerdicts:
    def test_they_are_section_nines_three(self) -> None:
        """`unknown` is not a failure state. §9 names HARD_GATE_UNRESOLVED as
        distinct from rejection, so a researcher that could not establish a
        gate must be able to say so without the candidate being reported
        non-compliant."""
        assert SUPPORT_VALUES == ("supported", "not_supported", "unknown")
        assert SUPPORT_UNKNOWN == "unknown"


class TestTheGateVerdicts:
    def test_a_reply_stating_support_is_kept(self) -> None:
        found = VendorModel.from_json(_raw(supports_sterilisation="supported"))
        assert found.supports_sterilisation == "supported"

    def test_a_reply_stating_a_failure_is_kept(self) -> None:
        found = VendorModel.from_json(_raw(supports_barrier="not_supported"))
        assert found.supports_barrier == "not_supported"

    @pytest.mark.parametrize("field", _SUPPORT_FIELDS)
    def test_an_absent_verdict_is_unknown_not_supported(self, field: str) -> None:
        """Absent means nobody asked, and the safe reading withholds release
        rather than granting it."""
        assert getattr(VendorModel.from_json(_raw()), field) == SUPPORT_UNKNOWN

    @pytest.mark.parametrize("stated", ["yes", "y", "true", "compliant", "", "SUPPORTED?"])
    def test_a_verdict_outside_the_three_is_unknown(self, stated: str) -> None:
        """"yes" has not answered §9's question. Narrowing rather than
        accepting is what stops a hard gate passing on an undefined word."""
        found = VendorModel.from_json(_raw(supports_cleaning=stated))
        assert found.supports_cleaning == SUPPORT_UNKNOWN

    def test_a_verdict_is_read_case_and_space_insensitively(self) -> None:
        """"Not Supported" is the same verdict as "not_supported"; a reply is
        prose from a model, not a keyword from a schema validator."""
        assert VendorModel.from_json(_raw(supports_moc="Not Supported")).supports_moc == (
            "not_supported"
        )
        assert VendorModel.from_json(_raw(supports_moc=" SUPPORTED ")).supports_moc == "supported"

    def test_the_notes_survive_the_read(self) -> None:
        found = VendorModel.from_json(_raw(gate_notes="Isolator is optional on this model."))
        assert found.gate_notes == "Isolator is optional on this model."


class TestTheLegacyCacheStillLoads:
    def test_an_entry_carrying_no_capability_reads_as_unknown(self) -> None:
        """The 94 tracked entries predate every one of these fields. They must
        load, and they must not be given a support they never claimed."""
        found = VendorModel.from_json(_raw())
        assert found.manufacturer == "Maker"
        assert all(getattr(found, field) == SUPPORT_UNKNOWN for field in _SUPPORT_FIELDS)
        assert found.gate_notes == ""


class TestTheFillerDemandsThem:
    @pytest.mark.parametrize("field", _SUPPORT_FIELDS)
    def test_a_reply_missing_a_verdict_is_refused(self, field: str) -> None:
        from pharma_layout.vendor.filler import REQUIRED_FIELDS  # noqa: PLC0415

        assert field in REQUIRED_FIELDS

    def test_the_notes_are_not_required(self) -> None:
        """Commentary on the verdicts. A researcher with nothing to add should
        not be forced to invent a sentence."""
        from pharma_layout.vendor.filler import REQUIRED_FIELDS  # noqa: PLC0415

        assert "gate_notes" not in REQUIRED_FIELDS

    def test_the_prompt_asks_for_the_three_values_by_name(self) -> None:
        from pharma_layout.vendor.prompt import PROMPT  # noqa: PLC0415

        assert "supported|not_supported|unknown" in PROMPT
        for field in _SUPPORT_FIELDS:
            assert field in PROMPT, field

    def test_the_prompt_says_unknown_is_a_correct_answer(self) -> None:
        """Without this the model guesses, and a guessed `supported` puts a
        non-compliant machine into a sterile suite."""
        from pharma_layout.vendor.prompt import PROMPT  # noqa: PLC0415

        assert "unknown" in PROMPT
        assert "preferred to a guess" in PROMPT
