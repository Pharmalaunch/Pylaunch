"""Matching a Vendor List row to the matrix line it prices."""

from __future__ import annotations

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


_ONE = ("1", "Filling", "Aseptic Filling", "Filling Line", "FLC-2000", "10")
_TWO = ("1", "Packing", "Case Packing", "Case Packer", "CP-9", "20")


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

    def test_content_contradicting_position_is_refused(self) -> None:
        """A re-sorted file with no identity cannot be joined, and saying so is
        the only safe answer: matching it anyway prices one machine as another."""
        rows = _combined(_ONE, _TWO)
        with pytest.raises(JoinAmbiguous) as caught:
            build_vendor_index(
                [_vendor("20", "1", "Case Packing", "Case Packer", 1),
                 _vendor("20", "1", "Case Packing", "Case Packer", 2),
                 _vendor("10", "1", "Aseptic Filling", "Filling Line", 1),
                 _vendor("10", "1", "Aseptic Filling", "Filling Line", 2)],
                rows, combined_at=_AT,
            )
        assert "20" in caught.value.message or "Case Packing" in caught.value.message

    def test_choices_that_do_not_alternate_are_refused(self) -> None:
        rows = _combined(_ONE)
        with pytest.raises(JoinAmbiguous):
            build_vendor_index(
                [_vendor("10", "1", "Aseptic Filling", "Filling Line", 1),
                 _vendor("10", "1", "Aseptic Filling", "Filling Line", 1)],
                rows, combined_at=_AT,
            )


def test_an_unmatched_record_answers_none_rather_than_guessing() -> None:
    rows = _combined(_ONE)
    line = rows[0][_AT[LINE_ID_HEADER]]
    index = build_vendor_index(
        [_vendor("10", "1", "Aseptic Filling", "Filling Line", 1, line),
         _vendor("10", "1", "Aseptic Filling", "Filling Line", 2, line)],
        rows, combined_at=_AT,
    )
    assert index.for_record("9", "Nowhere", "Nothing", "None", "Nil", choice=1) is None
