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

#: Every `supports_*` field a reply must carry: §9's nine capability gates, and
#: §2A's reputable-OEM eligibility indicator, which is not a gate.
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
    "supports_oem_capability",
)

#: The gates `REQUIRED_FIELDS` insists on, which is `_SUPPORT_FIELDS` minus
#: `supports_oem_capability` -- that one has a working default and the prompt
#: reads as licence to omit it. See `reply._SUPPORT_FIELDS` for the same list
#: with the reasoning, and `test_a_reply_missing_supports_oem_capability_is_ok`
#: for what happens then.
_GATE_FIELDS = tuple(f for f in _SUPPORT_FIELDS if f != "supports_oem_capability")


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


def _priced(**overrides: object) -> dict[str, object]:
    """A full reply record, in the shape `reply.parse` validates."""
    fields: dict[str, object] = {
        "rank": 1,
        "equipment_model_name": "M-1",
        "manufacturer": "Maker",
        "approx_cost_inr": 1_000_000,
        "cost_basis": "professional estimate",
        "cost_low_inr": None,
        "cost_high_inr": None,
        "price_source_url": None,
        "market_tier": "indian domestic",
        "market_rating": 4.0,
        "rated_capacity_display": "x",
        "source_url": None,
        "source_title": "",
        "evidence_level": "E5",
        "model_availability": "current",
        "rated_throughput_per_hour": None,
        "throughput_unit": None,
        "production_units_per_hour": None,
        "throughput_limited": False,
        "length_m": 2.0,
        "width_m": 1.0,
        "height_m": 2.0,
        "dimension_source": "professional estimate",
        "source_model_reference": "M-1",
        "service_clearance": "1.0 m all sides",
        **dict.fromkeys(_SUPPORT_FIELDS, "unknown"),
    }
    fields.update(overrides)
    return fields


def _reply(*records: dict[str, object]) -> str:
    import json  # noqa: PLC0415

    return json.dumps(list(records))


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
    @pytest.mark.parametrize("field", _GATE_FIELDS)
    def test_a_reply_missing_a_verdict_is_refused(self, field: str) -> None:
        from pharma_layout.vendor.filler import REQUIRED_FIELDS  # noqa: PLC0415

        assert field in REQUIRED_FIELDS

    def test_a_reply_missing_supports_oem_capability_is_ok(self) -> None:
        """The one exception. §2A's eligibility indicator defaults to unknown
        on the model, ranking treats unknown as zero on the OEM axis, and the
        prompt tells the researcher to answer `unknown` unless they saw an
        indicator -- which the model reads as licence to omit the field, seen
        on every candidate of the first real fill of the tracked cache. Making
        omission legal is faithful to the guidance and recovers the run."""
        from pharma_layout.vendor.filler import REQUIRED_FIELDS  # noqa: PLC0415

        assert "supports_oem_capability" not in REQUIRED_FIELDS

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


class TestThePromptStatesAutomation:
    """§6's eighth axis reaches the question, or the 87 clusters Stage C5
    creates all ask the same thing and cost three times as much for it."""

    def _cluster(self, automation: str):
        from pharma_layout.vendor.clusters import Cluster  # noqa: PLC0415

        return Cluster(
            category="Vial Filling Line",
            sterile="yes",
            contact="ss316l; yes",
            cleaning="cip then sip",
            containment="positive",
            utilities="wfi, clean steam",
            cleanroom="grade a in b",
            automation=automation,
        )

    def test_it_names_the_automation_demand(self) -> None:
        from pharma_layout.vendor.filler import prompt_for  # noqa: PLC0415

        assert "Fully Automated" in prompt_for(self._cluster("Fully Automated"))

    def test_two_automation_levels_produce_different_prompts(self) -> None:
        """The property that makes 87 clusters worth their cost."""
        from pharma_layout.vendor.filler import prompt_for  # noqa: PLC0415

        assert prompt_for(self._cluster("Fully Automated")) != prompt_for(
            self._cluster("Manual (Operator-Controlled)")
        )


class TestThePromptNamesPriceSources:
    """Measured: IndiaMART and TradeIndia publish an INR figure on nearly every
    listing; Exapro on about one in ten; tier-1 OEM sites on none. A researcher
    told none of that returns an estimate every time, which is what the supplied
    reference did -- all 252 of its cost cells read NOT RETRIEVED."""

    def test_it_names_the_indian_sources(self) -> None:
        from pharma_layout.vendor.prompt import PROMPT  # noqa: PLC0415

        for source in ("IndiaMART", "TradeIndia"):
            assert source in PROMPT, source

    def test_it_names_the_used_marketplaces(self) -> None:
        from pharma_layout.vendor.prompt import PROMPT  # noqa: PLC0415

        for source in ("Exapro", "EquipNet"):
            assert source in PROMPT, source

    def test_it_forbids_the_cross_tier_substitution(self) -> None:
        """The one rule keeping a real price off the wrong machine."""
        from pharma_layout.vendor.prompt import PROMPT  # noqa: PLC0415

        assert "same market tier" in PROMPT
        assert "worse than estimating" in PROMPT

    def test_it_names_the_cost_bases_a_reply_may_claim(self) -> None:
        from pharma_layout.vendor.model import COST_BASES  # noqa: PLC0415
        from pharma_layout.vendor.prompt import PROMPT  # noqa: PLC0415

        for basis in COST_BASES:
            assert basis in PROMPT, basis


class TestAPriceClaimNeedsItsUrl:
    """§7 forbids presenting an estimate as a price. A sourced basis is a claim
    about a document, so the document has to be named."""

    @pytest.mark.parametrize(
        "basis", ["published list price", "distributor listing", "used market listing"]
    )
    def test_a_sourced_basis_without_a_url_is_refused(self, basis: str) -> None:
        from pharma_layout.vendor.reply import parse  # noqa: PLC0415

        with pytest.raises(ValueError, match="price_source_url"):
            parse(_reply(_priced(cost_basis=basis, price_source_url=None), _priced(rank=2)))

    def test_an_estimate_needs_no_url(self) -> None:
        from pharma_layout.vendor.reply import parse  # noqa: PLC0415

        found = parse(
            _reply(
                _priced(cost_basis="professional estimate", price_source_url=None),
                _priced(rank=2),
            )
        )
        assert found[0]["cost_basis"] == "professional estimate"

    def test_a_sourced_basis_with_a_url_passes(self) -> None:
        from pharma_layout.vendor.reply import parse  # noqa: PLC0415

        found = parse(
            _reply(
                _priced(
                    cost_basis="published list price",
                    price_source_url="https://www.indiamart.com/proddetail/x",
                ),
                _priced(rank=2),
            )
        )
        assert found[0]["price_source_url"].startswith("https://")

    def test_the_model_carries_the_url_and_the_tier(self) -> None:
        found = VendorModel.from_json(
            _raw(
                cost_basis="published list price",
                price_source_url="https://www.indiamart.com/proddetail/x",
                market_tier="indian domestic",
            )
        )
        assert found.price_source_url.endswith("/x")
        assert found.market_tier == "indian domestic"


class TestTheShortlistIsFourNotTwo:
    """§7: "shortlist no more than four technically plausible manufacturer/model
    families unless all fail hard gates" -- `budgets.SHORTLIST` has said four
    since Stage C2 while the reply schema demanded exactly two.

    The failure this guards is the empty second slot. Measured on the searched
    cache, 80 of 180 candidate slots were blocked by a gate the researcher
    answered `unknown`; with only two candidates per cluster, one blocked
    candidate leaves the Choice with no spare and the row states nothing.
    """

    def test_the_reply_accepts_four_ranked_models(self) -> None:
        from pharma_layout.vendor.reply import parse  # noqa: PLC0415

        found = parse(_reply(*[_priced(rank=n) for n in (1, 2, 3, 4)]))
        assert [r["rank"] for r in found] == [1, 2, 3, 4]

    def test_it_still_accepts_two(self) -> None:
        """A cache filled before the shortlist grew must keep loading."""
        from pharma_layout.vendor.reply import parse  # noqa: PLC0415

        found = parse(_reply(_priced(rank=1), _priced(rank=2)))
        assert [r["rank"] for r in found] == [1, 2]

    def test_one_model_is_still_refused(self) -> None:
        """§7 wants competing families, and one is not a comparison."""
        from pharma_layout.vendor.reply import parse  # noqa: PLC0415

        with pytest.raises(ValueError, match="ranked models"):
            parse(_reply(_priced(rank=1)))

    def test_more_than_the_shortlist_is_refused(self) -> None:
        """§8: do not "research merely to increase citation count"."""
        from pharma_layout.vendor.reply import parse  # noqa: PLC0415

        with pytest.raises(ValueError, match="ranked models"):
            parse(_reply(*[_priced(rank=n) for n in (1, 2, 3, 4, 5)]))

    def test_the_ranks_must_be_contiguous_from_one(self) -> None:
        from pharma_layout.vendor.reply import parse  # noqa: PLC0415

        with pytest.raises(ValueError, match="ranked"):
            parse(_reply(_priced(rank=1), _priced(rank=3)))


class TestUnknownIsALastResortNotAFirstAnswer:
    """§9's `unknown` must stay legal -- a guessed `supported` puts a
    non-compliant machine in a sterile suite -- but Stage C5 measured 80 of 180
    candidate slots blocked by it, with search enabled and a datasheet
    reachable. The prompt has to require the look before the shrug."""

    def test_the_prompt_requires_a_look_before_unknown(self) -> None:
        from pharma_layout.vendor.prompt import PROMPT  # noqa: PLC0415

        assert "last resort" in PROMPT
        assert "after you have looked" in PROMPT

    def test_it_still_says_unknown_beats_a_guess(self) -> None:
        """The safety rule survives the tightening."""
        from pharma_layout.vendor.prompt import PROMPT  # noqa: PLC0415

        assert "preferred to a guess" in PROMPT
