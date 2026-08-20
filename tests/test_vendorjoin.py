"""Matching a Vendor List row to the matrix line it prices."""

from __future__ import annotations

from pathlib import Path

import pytest

from pharma_layout.model.lineid import LINE_ID_HEADER, line_id
from pharma_layout.model.vendorjoin import JoinAmbiguous, build_vendor_index

_AT = {
    "Option (1/2/3)": 0, "Manufacturing Stage": 1, "Manufacturing Operation": 2,
    "Equipment Category": 3, "Equipment Name": 4, "Process Sequence Number": 5,
    LINE_ID_HEADER: 6,
}


def _combined(*lines: tuple[str, str, str, str, str, str]):
    return [(*line, line_id(line[0], line[1], line[2], line[3], line[4])) for line in lines]


def _vendor(  # noqa: PLR0917 - six fields mirror the Vendor List row shape under test
    seq: str, option: str, operation: str, category: str, choice: int,
    line: str | None = None,
) -> dict[str, str]:
    row = {
        "Sequence Number": seq, "Option": option, "Choice": str(choice),
        "Manufacturing Process Name": operation, "Equipment Category": category,
        "Equipment Model Name": f"model-{choice}",
    }
    if line is not None:
        row[LINE_ID_HEADER] = line
    return row


def _punctuated(row: dict[str, str]) -> dict[str, str]:
    """The same row with a stray mark on every header, as a real file carries."""
    return {f"{header},": value for header, value in row.items()}


_ONE = ("1", "Filling", "Aseptic Filling", "Filling Line", "FLC-2000", "10")
_TWO = ("1", "Packing", "Case Packing", "Case Packer", "CP-9", "20")
_THREE = ("1", "Coating", "Film Coating", "Coater", "CT-3", "30")

#: A second machine of _ONE's category, serving _ONE's operation at _ONE's
#: sequence. Everything §4.3 copies to the Vendor List is identical; only the
#: equipment name differs, and the Vendor List does not carry that.
_ONE_TWIN = ("1", "Filling", "Aseptic Filling", "Filling Line", "FLC-9000", "10")


class TestJoiningByLineId:
    def test_a_row_reaches_its_line(self) -> None:
        rows = _combined(_ONE, _TWO)
        ids = [r[_AT[LINE_ID_HEADER]] for r in rows]
        index = build_vendor_index(
            [_vendor("10", "1", "Aseptic Filling", "Filling Line", 1, ids[0]),
             _vendor("10", "1", "Aseptic Filling", "Filling Line", 2, ids[0]),
             _vendor("20", "1", "Case Packing", "Case Packer", 1, ids[1]),
             _vendor("20", "1", "Case Packing", "Case Packer", 2, ids[1])],
            rows, combined_at=_AT,
        )
        assert index.route == "line id"
        assert index.for_record(*_ONE[:5], choice=1)["Equipment Model Name"] == "model-1"
        assert index.for_record(*_TWO[:5], choice=2)["Equipment Model Name"] == "model-2"

    def test_a_shared_machine_is_reached_from_any_of_its_members(self) -> None:
        """The defect this design exists to prevent. Every member computes the
        same five key values, so all of them arrive at one vendor row -- where
        a sequence-number join would have reached only the first."""
        rows = _combined(_ONE)
        line = rows[0][_AT[LINE_ID_HEADER]]
        index = build_vendor_index(
            [_vendor("10", "1", "Aseptic Filling", "Filling Line", 1, line),
             _vendor("10", "1", "Aseptic Filling", "Filling Line", 2, line)],
            rows, combined_at=_AT,
        )
        assert index.for_record(*_ONE[:5], choice=1) is not None

    def test_an_unsorted_file_still_joins(self) -> None:
        """The reason the identity is carried rather than re-derived."""
        rows = _combined(_ONE, _TWO)
        ids = [r[_AT[LINE_ID_HEADER]] for r in rows]
        shuffled = [
            _vendor("20", "1", "Case Packing", "Case Packer", 2, ids[1]),
            _vendor("10", "1", "Aseptic Filling", "Filling Line", 1, ids[0]),
            _vendor("20", "1", "Case Packing", "Case Packer", 1, ids[1]),
            _vendor("10", "1", "Aseptic Filling", "Filling Line", 2, ids[0]),
        ]
        index = build_vendor_index(shuffled, rows, combined_at=_AT)
        assert index.for_record(*_ONE[:5], choice=1)["Equipment Model Name"] == "model-1"

    def test_two_rows_pricing_one_line_at_one_choice_are_refused(self) -> None:
        """Keeping either would pick a price by file order and report it as the
        only one the file held."""
        rows = _combined(_ONE)
        line = rows[0][_AT[LINE_ID_HEADER]]
        with pytest.raises(JoinAmbiguous) as caught:
            build_vendor_index(
                [_vendor("10", "1", "Aseptic Filling", "Filling Line", 1, line),
                 _vendor("10", "1", "Aseptic Filling", "Filling Line", 1, line)],
                rows, combined_at=_AT,
            )
        assert caught.value.code == "E-JOIN-004"
        assert line in caught.value.message
        assert "2 and 3" in caught.value.message

    def test_one_line_at_both_choices_is_not_a_duplicate(self) -> None:
        """The ordinary case, guarded because the refusal above sits next to it:
        §5 writes a choice-1 and a choice-2 row for every line."""
        rows = _combined(_ONE)
        line = rows[0][_AT[LINE_ID_HEADER]]
        index = build_vendor_index(
            [_vendor("10", "1", "Aseptic Filling", "Filling Line", 1, line),
             _vendor("10", "1", "Aseptic Filling", "Filling Line", 2, line)],
            rows, combined_at=_AT,
        )
        assert index.for_record(*_ONE[:5], choice=1)["Equipment Model Name"] == "model-1"
        assert index.for_record(*_ONE[:5], choice=2)["Equipment Model Name"] == "model-2"

    def test_a_line_priced_at_one_choice_and_not_the_other_is_refused(self) -> None:
        """Otherwise `for_record(line, choice=2)` answers `None` for a line that
        *does* have a vendor row -- the one thing `None` may not mean. Row order
        cannot say it here the way it does on the position route, so §5's
        pairing is checked directly.

        This is also the shape a row count would have caught -- four rows
        against three lines -- and it names the line rather than the total."""
        rows = _combined(_ONE, _TWO, _THREE)
        ids = [r[_AT[LINE_ID_HEADER]] for r in rows]
        with pytest.raises(JoinAmbiguous) as caught:
            build_vendor_index(
                [_vendor("10", "1", "Aseptic Filling", "Filling Line", 1, ids[0]),
                 _vendor("10", "1", "Aseptic Filling", "Filling Line", 2, ids[0]),
                 _vendor("20", "1", "Case Packing", "Case Packer", 1, ids[1]),
                 _vendor("30", "1", "Film Coating", "Coater", 1, ids[2])],
                rows, combined_at=_AT,
            )
        assert caught.value.code == "E-JOIN-010"
        assert ids[1] in caught.value.message
        assert caught.value.context["missing"] == 2

    def test_a_line_the_file_never_prices_is_the_absence_none_means(self) -> None:
        """The pairing check refuses a *half*-priced line, not an unpriced one.
        A line no row mentions is exactly what `for_record` answers `None` for,
        and refusing it would make `None` unreachable rather than unambiguous."""
        rows = _combined(_ONE, _TWO)
        ids = [r[_AT[LINE_ID_HEADER]] for r in rows]
        index = build_vendor_index(
            [_vendor("10", "1", "Aseptic Filling", "Filling Line", 1, ids[0]),
             _vendor("10", "1", "Aseptic Filling", "Filling Line", 2, ids[0])],
            rows, combined_at=_AT,
        )
        assert index.for_record(*_ONE[:5], choice=1)["Equipment Model Name"] == "model-1"
        assert index.for_record(*_TWO[:5], choice=1) is None

    def test_a_choice_a_workbook_round_tripped_still_reads(self) -> None:
        """Step 3 writes the integer 1; a round-trip through Excel hands back
        "1.0". Dropping that row would report a priced machine as one the
        Vendor List never mentioned."""
        rows = _combined(_ONE)
        line = rows[0][_AT[LINE_ID_HEADER]]
        first = _vendor("10", "1", "Aseptic Filling", "Filling Line", 1, line)
        second = _vendor("10", "1", "Aseptic Filling", "Filling Line", 2, line)
        index = build_vendor_index(
            [{**first, "Choice": "1.0"}, {**second, "Choice": " 2 "}],
            rows, combined_at=_AT,
        )
        assert index.for_record(*_ONE[:5], choice=1)["Equipment Model Name"] == "model-1"
        assert index.for_record(*_ONE[:5], choice=2)["Equipment Model Name"] == "model-2"

    @pytest.mark.parametrize("stated", ["", "   ", "3", "0", "one", "1.5"])
    def test_a_choice_that_is_neither_one_nor_two_is_refused(self, stated: str) -> None:
        """Passing the row over files it where no caller will ask for it, and
        the machine it priced then reads exactly like one the file never held."""
        rows = _combined(_ONE)
        line = rows[0][_AT[LINE_ID_HEADER]]
        first = _vendor("10", "1", "Aseptic Filling", "Filling Line", 1, line)
        with pytest.raises(JoinAmbiguous) as caught:
            build_vendor_index(
                [{**first, "Choice": stated},
                 _vendor("10", "1", "Aseptic Filling", "Filling Line", 2, line)],
                rows, combined_at=_AT,
            )
        assert caught.value.code == "E-JOIN-005"
        assert repr(stated.strip()) in caught.value.message

    def test_ids_naming_another_matrix_are_refused(self) -> None:
        """Unchecked, a Vendor List priced against a different matrix indexes
        cleanly and then misses every lookup -- which reaches a caller as the
        same `None` an absent machine gives."""
        rows = _combined(_ONE)
        foreign = line_id("2", "Blending", "Dry Blending", "Blender", "BL-1")
        with pytest.raises(JoinAmbiguous) as caught:
            build_vendor_index(
                [_vendor("10", "1", "Aseptic Filling", "Filling Line", 1, foreign),
                 _vendor("10", "1", "Aseptic Filling", "Filling Line", 2, foreign)],
                rows, combined_at=_AT,
            )
        assert caught.value.code == "E-JOIN-008"
        assert foreign in caught.value.message

    def test_a_vendor_header_with_a_stray_mark_still_resolves(self) -> None:
        """§3.3's tolerance is not the matrix side's alone -- a supplied file
        carries `Equipment Model Name,` with a trailing comma. A `Choice,`
        spelled that way must not read as a Choice the row does not state."""
        rows = _combined(_ONE)
        line = rows[0][_AT[LINE_ID_HEADER]]
        index = build_vendor_index(
            [_punctuated(_vendor("10", "1", "Aseptic Filling", "Filling Line", 1, line)),
             _punctuated(_vendor("10", "1", "Aseptic Filling", "Filling Line", 2, line))],
            rows, combined_at=_AT,
        )
        assert index.route == "line id"
        assert index.for_record(*_ONE[:5], choice=1)["Equipment Model Name,"] == "model-1"


class TestTheFallback:
    def test_a_file_without_the_column_joins_positionally(self) -> None:
        """The supplied files take this route today."""
        rows = _combined(_ONE, _TWO)
        index = build_vendor_index(
            [_vendor("10", "1", "Aseptic Filling", "Filling Line", 1),
             _vendor("10", "1", "Aseptic Filling", "Filling Line", 2),
             _vendor("20", "1", "Case Packing", "Case Packer", 1),
             _vendor("20", "1", "Case Packing", "Case Packer", 2)],
            rows, combined_at=_AT,
        )
        assert index.route == "position"
        assert index.for_record(*_TWO[:5], choice=1)["Equipment Model Name"] == "model-1"

    def test_a_wrong_row_count_is_refused(self) -> None:
        """Section 4.1: exactly twice the combined rows. Anything else means
        the two files are not of each other."""
        rows = _combined(_ONE, _TWO)
        with pytest.raises(JoinAmbiguous) as caught:
            build_vendor_index(
                [_vendor("10", "1", "Aseptic Filling", "Filling Line", 1)],
                rows, combined_at=_AT,
            )
        assert caught.value.code == "E-JOIN-001"

    def test_an_empty_vendor_list_is_counted_rather_than_indexed(self) -> None:
        """`all` over an empty sequence is True, so an empty file would take
        the line-id route, build an empty index and answer `None` to every
        lookup -- the plainest pair of files that are not of each other,
        reported as a matrix of unpriced machines."""
        rows = _combined(_ONE, _TWO)
        with pytest.raises(JoinAmbiguous) as caught:
            build_vendor_index([], rows, combined_at=_AT)
        assert caught.value.code == "E-JOIN-001"
        assert "0 row(s)" in caught.value.message

    def test_content_contradicting_position_is_refused(self) -> None:
        """A re-sorted file with no identity cannot be joined, and saying so is
        the only safe answer: matching it anyway prices one machine as another.

        The message carries `fallback_key`'s own tuple, which is folded."""
        rows = _combined(_ONE, _TWO)
        with pytest.raises(JoinAmbiguous) as caught:
            build_vendor_index(
                [_vendor("20", "1", "Case Packing", "Case Packer", 1),
                 _vendor("20", "1", "Case Packing", "Case Packer", 2),
                 _vendor("10", "1", "Aseptic Filling", "Filling Line", 1),
                 _vendor("10", "1", "Aseptic Filling", "Filling Line", 2)],
                rows, combined_at=_AT,
            )
        assert caught.value.code == "E-JOIN-002"
        assert "case packing" in caught.value.message

    def test_choices_that_do_not_alternate_are_refused(self) -> None:
        rows = _combined(_ONE)
        with pytest.raises(JoinAmbiguous) as caught:
            build_vendor_index(
                [_vendor("10", "1", "Aseptic Filling", "Filling Line", 1),
                 _vendor("10", "1", "Aseptic Filling", "Filling Line", 1)],
                rows, combined_at=_AT,
            )
        assert caught.value.code == "E-JOIN-003"

    def test_lines_the_cross_check_cannot_tell_apart_are_refused(self) -> None:
        """Two machines of one category serving one operation at one sequence
        is an ordinary layout. The four fields §4.3 copies are the same for
        both, so a file that swapped their pairs passes every check -- and
        position cannot corroborate itself."""
        rows = _combined(_ONE, _ONE_TWIN)
        with pytest.raises(JoinAmbiguous) as caught:
            build_vendor_index(
                [_vendor("10", "1", "Aseptic Filling", "Filling Line", 1),
                 _vendor("10", "1", "Aseptic Filling", "Filling Line", 2),
                 _vendor("10", "1", "Aseptic Filling", "Filling Line", 1),
                 _vendor("10", "1", "Aseptic Filling", "Filling Line", 2)],
                rows, combined_at=_AT,
            )
        assert caught.value.code == "E-JOIN-007"
        assert "aseptic filling" in caught.value.message
        assert "lines 2, 3" in caught.value.message
        assert caught.value.context["count"] == 2

    def test_a_column_the_matrix_does_not_carry_is_refused(self) -> None:
        """A cross-check that cannot read its column is not a cross-check: both
        sides read blank, so it passes for every row of a file it never
        examined, and every combined line computes the one same identity."""
        rows = _combined(_ONE, _TWO)
        without = {name: at for name, at in _AT.items() if name != "Equipment Name"}
        with pytest.raises(JoinAmbiguous) as caught:
            build_vendor_index(
                [_vendor("10", "1", "Aseptic Filling", "Filling Line", 1),
                 _vendor("10", "1", "Aseptic Filling", "Filling Line", 2),
                 _vendor("20", "1", "Case Packing", "Case Packer", 1),
                 _vendor("20", "1", "Case Packing", "Case Packer", 2)],
                rows, combined_at=without,
            )
        assert caught.value.code == "E-JOIN-006"
        assert "Equipment Name" in caught.value.message

    def test_a_matrix_header_with_a_stray_mark_still_resolves(self) -> None:
        """Refusing an unresolvable header only helps if resolvable ones still
        resolve: §3.3's tolerance is what stands between the two."""
        rows = _combined(_ONE, _TWO)
        index = build_vendor_index(
            [_vendor("10", "1", "Aseptic Filling", "Filling Line", 1),
             _vendor("10", "1", "Aseptic Filling", "Filling Line", 2),
             _vendor("20", "1", "Case Packing", "Case Packer", 1),
             _vendor("20", "1", "Case Packing", "Case Packer", 2)],
            rows, combined_at={f"{name}:": at for name, at in _AT.items()},
        )
        assert index.route == "position"
        assert index.for_record(*_TWO[:5], choice=1)["Equipment Model Name"] == "model-1"

    def test_a_vendor_column_that_is_absent_is_not_a_blank_cell(self) -> None:
        """The matrix side refuses a column it cannot resolve; the vendor side
        has to say the same thing the same way. Told the cell is blank, a
        reader goes looking for a blank cell -- and the supplied Vendor List
        carries no `Sequence Number` column at all."""
        rows = _combined(_ONE)
        without = [
            {header: value
             for header, value in _vendor("10", "1", "Aseptic Filling",
                                          "Filling Line", choice).items()
             if header != "Sequence Number"}
            for choice in (1, 2)
        ]
        with pytest.raises(JoinAmbiguous) as caught:
            build_vendor_index(without, rows, combined_at=_AT)
        assert caught.value.code == "E-JOIN-012"
        assert "Sequence Number" in caught.value.message

    def test_columns_of_one_name_that_disagree_are_refused(self) -> None:
        """The supplied Vendor List really does carry both `Option` and
        `Option `. Tolerant matching makes them one column, and reading
        whichever came first would settle that by a file order nobody chose."""
        rows = _combined(_ONE)
        with pytest.raises(JoinAmbiguous) as caught:
            build_vendor_index(
                [{**_vendor("10", "1", "Aseptic Filling", "Filling Line", choice),
                  "Option ": "2"} for choice in (1, 2)],
                rows, combined_at=_AT,
            )
        assert caught.value.code == "E-JOIN-013"
        assert "Option" in caught.value.message
        assert "'1'" in caught.value.message
        assert "'2'" in caught.value.message

    def test_columns_of_one_name_that_agree_still_resolve(self) -> None:
        """Refusing every collision would refuse a file that works today: the
        supplied Vendor List's two `Option` columns agree on all 188 rows, and
        reading either is right."""
        rows = _combined(_ONE)
        index = build_vendor_index(
            [{**_vendor("10", "1", "Aseptic Filling", "Filling Line", choice),
              "Option ": "1"} for choice in (1, 2)],
            rows, combined_at=_AT,
        )
        assert index.route == "position"
        assert index.for_record(*_ONE[:5], choice=2)["Equipment Model Name"] == "model-2"

    def test_a_combined_line_too_short_for_its_columns_is_refused(self) -> None:
        """A line that stops before the column layout does cannot be read, and
        reading its absent cells as blank is what makes two machines one.

        Which absent column gets named is not the fact under test -- this row
        is short of several. It is the five identity columns that are read
        first, because the line list is collapsed to distinct identities before
        either route runs; before that it was the fallback's own cross-check
        key, and the column named in the message moved with it.
        """
        with pytest.raises(JoinAmbiguous) as caught:
            build_vendor_index(
                [_vendor("10", "1", "Aseptic Filling", "Filling Line", 1),
                 _vendor("10", "1", "Aseptic Filling", "Filling Line", 2)],
                [("1", "Filling", "Aseptic Filling")], combined_at=_AT,
            )
        assert caught.value.code == "E-JOIN-009"
        assert "3 cell(s)" in caught.value.message
        assert "Equipment Name" in caught.value.message


def test_an_unmatched_record_answers_none_rather_than_guessing() -> None:
    rows = _combined(_ONE)
    line = rows[0][_AT[LINE_ID_HEADER]]
    index = build_vendor_index(
        [_vendor("10", "1", "Aseptic Filling", "Filling Line", 1, line),
         _vendor("10", "1", "Aseptic Filling", "Filling Line", 2, line)],
        rows, combined_at=_AT,
    )
    assert index.for_record("9", "Nowhere", "Nothing", "None", "Nil", choice=1) is None


@pytest.mark.parametrize("choice", [0, 3, -1])
def test_a_rank_that_does_not_exist_raises_rather_than_answering_none(choice: int) -> None:
    """`None` says the Vendor List holds no row for this line. For a rank §5
    never writes it would be saying something else entirely in the same word,
    and a caller reading `None` cannot tell which was meant."""
    rows = _combined(_ONE)
    line = rows[0][_AT[LINE_ID_HEADER]]
    index = build_vendor_index(
        [_vendor("10", "1", "Aseptic Filling", "Filling Line", 1, line),
         _vendor("10", "1", "Aseptic Filling", "Filling Line", 2, line)],
        rows, combined_at=_AT,
    )
    with pytest.raises(JoinAmbiguous) as caught:
        index.for_record(*_ONE[:5], choice=choice)
    assert caught.value.code == "E-JOIN-011"
    assert repr(choice) in caught.value.message


def test_the_index_cannot_be_edited_once_it_is_built() -> None:
    """`frozen=True` freezes the attribute, not what it points at. An index a
    caller can add a line to after the refusals have run is an index whose
    refusals mean nothing."""
    rows = _combined(_ONE)
    line = rows[0][_AT[LINE_ID_HEADER]]
    index = build_vendor_index(
        [_vendor("10", "1", "Aseptic Filling", "Filling Line", 1, line),
         _vendor("10", "1", "Aseptic Filling", "Filling Line", 2, line)],
        rows, combined_at=_AT,
    )
    with pytest.raises(TypeError):
        index.by_line["anything"] = {}
    with pytest.raises(TypeError):
        index.by_line[line][3] = {}


@pytest.fixture
def vendor_rows(tracked_matrix: Path, tmp_path: Path) -> list[dict[str, str]]:
    """Vendor Options rows as the join reads them: one dict per row.

    Built by running the stage rather than hand-authored, so a change to §15's
    columns reaches this fixture instead of leaving it agreeing with a shape
    nothing writes any more.
    """
    from pharma_layout.matrix.combine import combine  # noqa: PLC0415
    from pharma_layout.matrix.plantsource import read_plant  # noqa: PLC0415
    from pharma_layout.matrix.release import write_release  # noqa: PLC0415
    from pharma_layout.vendor.options import OPTION_COLUMNS, option_rows  # noqa: PLC0415
    from pharma_layout.vendor.vendors import VendorCache  # noqa: PLC0415

    rules = {"sip": {"cycle_equipment": []}, "em": {"grade_a_prefixes": []}}
    em2 = write_release(combine(tracked_matrix), tmp_path / "em2.xlsx", rules=rules).path
    source = read_plant(em2)
    return [
        dict(zip(OPTION_COLUMNS, (str(cell) for cell in row), strict=True))
        for row in option_rows(source, VendorCache(), config=None)
    ]


class TestSectionEighteensJoinKey:
    """§18: "joined by Equipment Requirement ID + Option + Configuration Variant
    + Choice. Do not use Drug Name as the vendor-matching key."

    The `Line ID` digest this replaces was the *superseded* revision's answer to
    a Vendor List whose rows named no drug. It worked, and it is no longer the
    key the specification names -- and a join that is right by accident stops
    being right the first time the two files disagree about anything else.
    """

    def test_a_requirement_reaches_its_vendor_row(self, vendor_rows) -> None:
        from pharma_layout.model.vendorjoin import for_requirement  # noqa: PLC0415

        wanted = vendor_rows[0]
        found = for_requirement(
            vendor_rows,
            wanted["Equipment Requirement ID"],
            wanted["Option"],
            wanted["Configuration Variant"],
            choice=int(wanted["Choice"]),
        )
        assert found is not None
        assert found["Equipment Requirement ID"] == wanted["Equipment Requirement ID"]
        assert found["Choice"] == wanted["Choice"]

    def test_an_unknown_requirement_answers_none(self, vendor_rows) -> None:
        """A requirement nobody priced is a requirement nobody priced. That is a
        legitimate answer and a different one from an ambiguous file."""
        from pharma_layout.model.vendorjoin import for_requirement  # noqa: PLC0415

        option = vendor_rows[0]["Option"]
        assert for_requirement(vendor_rows, "ER-9999", option, "MAIN", choice=1) is None

    def test_two_rows_sharing_the_key_are_refused(self, vendor_rows) -> None:
        """A16 catches this on the way out; the join catches it on the way in,
        because a Vendor Options file may not have come from this tool."""
        from pharma_layout.model.vendorjoin import JoinAmbiguous, for_requirement  # noqa: PLC0415

        wanted = vendor_rows[0]
        with pytest.raises(JoinAmbiguous) as caught:
            for_requirement(
                [*vendor_rows, wanted],
                wanted["Equipment Requirement ID"],
                wanted["Option"],
                wanted["Configuration Variant"],
                choice=int(wanted["Choice"]),
            )
        assert caught.value.code == "E-JOIN-012"
