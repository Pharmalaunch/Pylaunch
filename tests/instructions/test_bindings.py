"""Binding a template a revised script supplies, and refusing one that will not fit."""

from __future__ import annotations

import pytest

from pharma_layout.errors import InstructionError
from pharma_layout.instructions.bindings import (
    FIELDS,
    caching_warning,
    find_template,
    vendor_prompt,
)
from pharma_layout.instructions.registry import slot
from pharma_layout.vendor.filler import prompt_for
from pharma_layout.vendor.prompt import PROMPT


def block(body: str) -> str:
    return f"## 7A. The question\n\n```\n{body}\n```\n"


GOOD = "Name equipment for:\n" + "\n".join(f"  {f}: {{{f}}}" for f in sorted(FIELDS))


class TestTheDefaultStands:
    def test_with_nothing_bound(self) -> None:
        assert vendor_prompt(PROMPT, None) is PROMPT

    def test_with_a_script_that_supplies_no_template(self) -> None:
        assert vendor_prompt(PROMPT, "## 7A. Prose only\n\nAsk for four models.\n") is PROMPT

    def test_on_the_script_committed_today(self) -> None:
        """Stated as a test because it is a caveat, not an accident.

        The 24 Aug Step 3 revision expresses the question in prose rather than
        as a literal template, so this binding never fires against it. If a
        later revision ships one, this test changes -- which is the signal.
        """
        assert find_template(slot("step-3").packaged() or "") is None


class TestARefusalLeavesTheDefaultInPlace:
    def test_a_missing_field_is_refused_by_name(self) -> None:
        short = GOOD.replace("  scale: {scale}\n", "").replace("  scale: {scale}", "")
        with pytest.raises(InstructionError) as caught:
            vendor_prompt(PROMPT, block(short))
        assert "scale" in str(caught.value)

    def test_an_unknown_field_is_refused_by_name(self) -> None:
        with pytest.raises(InstructionError) as caught:
            vendor_prompt(PROMPT, block(GOOD + "\n  budget: {budget}"))
        assert "budget" in str(caught.value)

    def test_a_malformed_template_never_reaches_format(self) -> None:
        """The failure this guards: a KeyError mid-run, on a route costing money."""
        short = GOOD.replace("  scale: {scale}", "")
        with pytest.raises(InstructionError):
            vendor_prompt(PROMPT, block(short))


class TestAValidTemplateIsUsed:
    def test_it_replaces_the_default(self) -> None:
        assert vendor_prompt(PROMPT, block(GOOD)).strip() == GOOD.strip()

    def test_and_it_renders_every_field(self) -> None:
        rendered = vendor_prompt(PROMPT, block(GOOD)).format(**dict.fromkeys(FIELDS, "x"))
        assert "{" not in rendered


class TestTheDefaultStillRenders:
    def test_prompt_for_fills_all_ten_fields(self) -> None:
        """The contract the binding has to fit, asserted against the real caller."""
        from pharma_layout.vendor.clusters import Cluster  # noqa: PLC0415

        cluster = Cluster(*(("x",) * len(Cluster.__dataclass_fields__)))  # type: ignore[arg-type]
        rendered = prompt_for(cluster, "Filling", "1000/h")
        assert "{" not in rendered.split("The equipment to answer for:")[-1]


class TestThePrefixCachingWarning:
    def test_fields_stated_last_are_not_warned_about(self) -> None:
        assert caching_warning(PROMPT) is None

    def test_fields_stated_first_are(self) -> None:
        """Load-bearing ordering: a cache hit on the API route is a prefix match."""
        reversed_template = GOOD + "\n" + ("filler text. " * 400)
        assert caching_warning(reversed_template) is not None
