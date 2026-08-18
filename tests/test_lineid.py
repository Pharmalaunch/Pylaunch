"""The identity a combined-matrix line carries, and how it is derived."""

from __future__ import annotations

from pharma_layout.model.lineid import LINE_ID_HEADER, fallback_key, line_id

_LINE = ("1 - Premium", "Filling", "Aseptic Filling", "Filling Line", "FLC-2000")


class TestTheLineId:
    def test_the_same_five_fields_give_the_same_id(self) -> None:
        """The property the whole join rests on: every member of a shared
        machine computes the key from the same five values, so all of them
        reach the one vendor row that prices it."""
        assert line_id(*_LINE) == line_id(*_LINE)

    def test_it_is_twelve_lowercase_hex(self) -> None:
        value = line_id(*_LINE)
        assert len(value) == 12
        assert all(c in "0123456789abcdef" for c in value)

    def test_surrounding_space_does_not_change_it(self) -> None:
        """§5 compares group keys trimmed, so a cell padded in Excel is the
        same line as one that is not."""
        assert line_id("  1 - Premium  ", "Filling", "Aseptic Filling",
                       "Filling Line", "FLC-2000 ") == line_id(*_LINE)

    def test_inner_space_does_not_change_it_either(self) -> None:
        """The id used to be computed from whatever text each caller happened
        to hand over -- `matrix.combine` stamped it from stripped cells, the
        facility's reader recomputed it from normalised ones -- so one double
        space anywhere in the five gave a line two ids, and the Vendor List
        built from the stamp was refused as priced against another file."""
        assert line_id("1 - Premium", "Filling", "Aseptic  Filling",
                       "Filling Line", "FLC-2000") == line_id(*_LINE)

    def test_a_non_breaking_space_is_a_space(self) -> None:
        """The same fault wearing a character nobody can see in a diff."""
        assert line_id("1 - Premium", "Filling", "Aseptic\u00a0Filling",
                       "Filling Line", "FLC-2000") == line_id(*_LINE)

    def test_case_does_change_it(self) -> None:
        """§5 is case-sensitive after trimming. Folding here would merge two
        lines the grouping rule keeps apart, and the id would then name a
        group that does not exist."""
        assert line_id("1 - premium", *_LINE[1:]) != line_id(*_LINE)

    def test_a_different_field_gives_a_different_id(self) -> None:
        for position in range(5):
            changed = list(_LINE)
            changed[position] = "something else"
            assert line_id(*changed) != line_id(*_LINE), position

    def test_absent_fields_are_empty_rather_than_the_word_none(self) -> None:
        """`None` reaches here from an empty spreadsheet cell. Rendering it as
        "None" would make a blank category hash as though somebody had typed
        the word."""
        assert line_id(None, "s", "o", "c", "e") == line_id("", "s", "o", "c", "e")

    def test_the_fields_cannot_be_confused_for_one_another(self) -> None:
        """A join of the five values would make ("a|b", "c") and ("a", "b|c")
        the same line. They are not."""
        assert line_id("a", "b", "c", "d", "e") != line_id("a|b", "", "c", "d", "e")


class TestTheFallbackKey:
    def test_it_folds_case_and_space(self) -> None:
        """Unlike the id, the fallback compares the way the existing vendor
        readers compare -- trimmed and folded -- because it is matching text
        two different tools wrote."""
        assert fallback_key(" 10 ", "1 - Premium", "Filling", "Line") == (
            fallback_key("10", "1 - premium", "filling", "line")
        )

    def test_it_keeps_the_four_fields_distinct(self) -> None:
        assert fallback_key("10", "1", "a", "b") != fallback_key("10", "1", "b", "a")


def test_the_header_is_spelled_exactly() -> None:
    assert LINE_ID_HEADER == "Line ID"
