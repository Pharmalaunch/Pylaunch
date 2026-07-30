"""Canonical JSON and digest behaviour.

The determinism contract rests entirely on this module, so the tests here are
about *representation* rather than round-tripping: two structurally equal
objects must produce identical bytes, and no type may change meaning on the way
out.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from pharma_layout.digest import canonical_json, digest_of, load_json_decimal
from pharma_layout.errors import InvariantError


class TestRepresentation:
    def test_numeric_looking_string_stays_a_string(self) -> None:
        """A regression: an earlier marker-and-regex encoder unquoted this.

        The bug was silent -- `{"a": "14.0"}` came back as the number 14.0 --
        and it lived in the one module every other guarantee depends on.
        """
        assert canonical_json({"a": "14.0"}) == '{"a":"14.0"}'
        assert canonical_json({"a": "-3"}) == '{"a":"-3"}'
        assert canonical_json({"a": "1e5"}) == '{"a":"1e5"}'

    def test_decimal_emits_as_a_bare_number(self) -> None:
        assert canonical_json({"a": Decimal("14.0")}) == '{"a":14.0}'

    def test_decimal_keeps_trailing_zeros_and_exponent_form(self) -> None:
        """`14.0` authored in config must not collapse to `14`.

        Dimension strings are compared character-for-character between the
        register and the card, so a value that changes shape on a round trip
        would fail the consistency gate for no real reason.
        """
        assert canonical_json({"a": Decimal("14.50")}) == '{"a":14.50}'
        assert canonical_json({"a": Decimal("1E+2")}) == '{"a":1E+2}'

    def test_bool_is_not_an_int(self) -> None:
        assert canonical_json({"t": True, "f": False, "n": 1}) == '{"f":false,"n":1,"t":true}'

    def test_unicode_is_literal_and_escapes_are_correct(self) -> None:
        assert canonical_json({"a": "µm"}) == '{"a":"µm"}'
        assert canonical_json({"a": 'q"\\\n'}) == '{"a":"q\\"\\\\\\n"}'

    def test_empty_containers(self) -> None:
        assert canonical_json({"d": {}, "l": []}) == '{"d":{},"l":[]}'

    def test_tuples_and_lists_are_indistinguishable(self) -> None:
        """The model stores tuples; JSON has only arrays."""
        assert canonical_json({"a": (1, 2)}) == canonical_json({"a": [1, 2]})


class TestOrdering:
    def test_key_order_does_not_affect_output(self) -> None:
        assert canonical_json({"b": 1, "a": 2}) == canonical_json({"a": 2, "b": 1})

    def test_digest_is_insensitive_to_key_order(self) -> None:
        assert digest_of({"b": 1, "a": 2}) == digest_of({"a": 2, "b": 1})

    def test_mixed_key_types_sort_deterministically(self) -> None:
        """Sorting on str(key) avoids raising on an int-vs-str comparison."""
        assert canonical_json({1: "a", "1": "b", 2: "c"}).count('"1"') == 2

    def test_list_order_is_preserved(self) -> None:
        """Sequence order is semantic and must never be normalised away."""
        assert canonical_json([3, 1, 2]) == "[3,1,2]"


class TestRejection:
    @pytest.mark.parametrize(
        ("value", "code"),
        [
            (1.5, "E-INV-003"),
            ({1, 2}, "E-INV-002"),
            (frozenset({1}), "E-INV-002"),
            (Decimal("NaN"), "E-INV-004"),
            (Decimal("Infinity"), "E-INV-004"),
            (object(), "E-INV-001"),
        ],
    )
    def test_unserialisable_types_raise(self, value: object, code: str) -> None:
        with pytest.raises(InvariantError) as exc:
            canonical_json({"x": value})
        assert exc.value.code == code

    def test_float_rejection_names_the_reason(self) -> None:
        with pytest.raises(InvariantError, match="Decimal"):
            canonical_json({"x": 0.1})


class TestDigest:
    def test_indent_does_not_change_the_digest(self) -> None:
        obj = {"a": [1, 2], "b": {"c": Decimal("3.5")}}
        assert digest_of(obj) == digest_of(load_json_decimal(canonical_json(obj, indent=2)))

    def test_length_is_configurable(self) -> None:
        assert len(digest_of({"a": 1})) == 12
        assert len(digest_of({"a": 1}, length=64)) == 64

    def test_differing_content_differs(self) -> None:
        assert digest_of({"a": 1}) != digest_of({"a": 2})


class TestRoundTrip:
    def test_reserialising_is_idempotent(self) -> None:
        obj = {"s": "14.0", "d": Decimal("14.0"), "l": [Decimal("0.1")], "b": True, "n": None}
        once = canonical_json(obj)
        assert canonical_json(load_json_decimal(once)) == once

    def test_fractions_parse_as_decimal_not_float(self) -> None:
        parsed = load_json_decimal('{"a": 0.1}')
        assert isinstance(parsed["a"], Decimal)
        assert parsed["a"] == Decimal("0.1")

    def test_integers_stay_int(self) -> None:
        assert isinstance(load_json_decimal('{"a": 5}')["a"], int)

    def test_nested_structures_survive(self) -> None:
        obj = {"rooms": [{"id": "R-01", "dims": Decimal("8.0"), "tags": ["a", "b"]}]}
        assert load_json_decimal(canonical_json(obj)) == obj
