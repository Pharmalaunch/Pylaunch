"""Properties of canonical serialisation, over generated structures.

The determinism contract is that identical input yields identical bytes, on
either operating system, today or next year. Everything downstream of that --
the config digest, the model digest, the reproducibility claim in `START
HERE.md` -- rests on `canonical_json` being a *function* of content and not of
how a mapping happened to be built.

Python's dict preserves insertion order, so a mapping assembled in a different
order is a different object that must serialise to the same bytes. That is the
property no fixed-input test can check, because a fixture is always built one
way.
"""

from __future__ import annotations

from decimal import Decimal

from hypothesis import given
from hypothesis import strategies as st

from pharma_layout.digest import canonical_json, digest_of, load_json_decimal

keys = st.text(alphabet=st.characters(min_codepoint=97, max_codepoint=122), min_size=1, max_size=8)
scalars = st.one_of(
    st.none(),
    st.booleans(),
    st.integers(min_value=-10_000, max_value=10_000),
    st.text(alphabet=st.characters(min_codepoint=32, max_codepoint=126), max_size=20),
    st.integers(min_value=-10_000, max_value=10_000).map(lambda n: Decimal(n) / Decimal(100)),
)
structures = st.recursive(
    scalars,
    lambda children: st.one_of(
        st.lists(children, max_size=5),
        st.dictionaries(keys, children, max_size=5),
    ),
    max_leaves=15,
)


def shuffled(value: object) -> object:
    """The same content with every mapping rebuilt in reverse order."""
    if isinstance(value, dict):
        return {k: shuffled(v) for k, v in reversed(list(value.items()))}
    if isinstance(value, list):
        return [shuffled(v) for v in value]
    return value


class TestCanonicalJson:
    @given(value=structures)
    def test_insertion_order_cannot_change_the_bytes(self, value: object) -> None:
        """The single property the whole determinism claim rests on."""
        assert canonical_json(value) == canonical_json(shuffled(value))

    @given(value=structures)
    def test_the_digest_follows_the_bytes(self, value: object) -> None:
        assert digest_of(value) == digest_of(shuffled(value))

    @given(value=structures)
    def test_serialising_is_stable_under_repetition(self, value: object) -> None:
        assert canonical_json(value) == canonical_json(value)

    @given(value=structures)
    def test_a_decimal_survives_the_round_trip(self, value: object) -> None:
        """Decimals carry every dimension on the drawing. A float creeping in
        anywhere here would make the last digit platform-dependent."""
        restored = load_json_decimal(canonical_json(value))
        assert canonical_json(restored) == canonical_json(value)

    @given(a=structures, b=structures)
    def test_different_content_gives_a_different_digest(self, a: object, b: object) -> None:
        if canonical_json(a) != canonical_json(b):
            assert digest_of(a) != digest_of(b)

    @given(value=structures, length=st.integers(min_value=4, max_value=32))
    def test_the_digest_length_is_honoured(self, value: object, length: int) -> None:
        assert len(digest_of(value, length=length)) == length

    @given(value=structures)
    def test_indentation_does_not_change_the_digest_input(self, value: object) -> None:
        """Pretty-printing is for humans; it must not be what is hashed."""
        assert digest_of(value) == digest_of(load_json_decimal(canonical_json(value, indent=2)))
