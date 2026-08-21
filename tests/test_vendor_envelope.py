"""Step 3 §11 -- the facility-engineering physical envelope.

The failures this guards, in the order they cost floor area:

* **Flattening overhead into a face.** §11: "do not flatten it into an
  inaccurate generic clearance". 1.2 m of agitator withdrawal read as front
  clearance grows every room carrying that vessel by a metre it does not need.
* **Adding all four faces to both dimensions.** §11 says "opposing" zones:
  front+rear on length, left+right on width.
* **Multiplying the envelope by the quantity.** §11: "Keep one envelope per
  physical unit." The room needs two footprints, not one twice as wide.
* **Inventing a footprint for a racking system.** §11 forbids it by name.
"""

from __future__ import annotations

from decimal import Decimal

from pharma_layout.vendor.envelope import clearances_of, envelope_of
from pharma_layout.vendor.model import VendorModel


def _model(**overrides: object) -> VendorModel:
    return VendorModel.from_json(
        {
            "rank": 1,
            "equipment_model_name": "M-1",
            "manufacturer": "Maker",
            "approx_cost_inr": 1_000_000,
            "market_rating": 4.0,
            "rated_capacity_display": "500 vials/hour",
            "throughput_limited": False,
            **overrides,
        }
    )


class TestTheClearanceParse:
    def test_front_sides_rear_fills_all_four(self) -> None:
        found = clearances_of(_model(service_clearance="front 1.5 m, sides 1.0 m, rear 0.8 m"))
        assert found.determinable is True
        assert (found.front, found.rear) == (Decimal("1.5"), Decimal("0.8"))
        assert found.left == found.right == Decimal("1.0")

    def test_all_sides_fills_all_four_equally(self) -> None:
        found = clearances_of(_model(service_clearance="1.0 m all sides"))
        assert found.determinable is True
        assert found.front == found.rear == found.left == found.right == Decimal("1.0")

    def test_ends_are_left_and_right(self) -> None:
        found = clearances_of(_model(service_clearance="front 1.2 m, rear 1.0 m, ends 1.0 m"))
        assert found.left == found.right == Decimal("1.0")

    def test_a_parenthetical_reason_does_not_break_the_face(self) -> None:
        """A real string from the cache."""
        found = clearances_of(
            _model(service_clearance="front (manway/valve face) 1.5 m, sides 1.0 m, rear 0.8 m")
        )
        assert found.front == Decimal("1.5")

    def test_a_maintenance_access_reason_does_not_disqualify_the_face(self) -> None:
        """A real cached string: 'front 1.2 m (rotor/seal withdrawal), sides
        0.8 m, rear 0.5 m'. The 1.2 m *is* the front clearance -- its purpose
        is component removal, but it is still a stated horizontal figure, not
        the vertical/circulation content §11 says to keep off the four faces."""
        found = clearances_of(
            _model(service_clearance="front 1.2 m (rotor/seal withdrawal), sides 0.8 m, rear 0.5 m")
        )
        assert found.front == Decimal("1.2")
        assert found.rear == Decimal("0.5")
        assert found.left == found.right == Decimal("0.8")

    def test_an_undirected_number_is_not_determinable(self) -> None:
        """§11: normalize "only when direction is determinable"."""
        found = clearances_of(_model(service_clearance="allow about 1 m somewhere"))
        assert found.determinable is False

    def test_no_clearance_string_is_not_determinable(self) -> None:
        assert clearances_of(_model(service_clearance="")).determinable is False


class TestOverheadIsNotAFace:
    """§11: "overhead withdrawal... preserve that requirement in Transport /
    Installation Requirement... do not flatten it into an inaccurate generic
    clearance"."""

    def test_overhead_does_not_become_a_horizontal_clearance(self) -> None:
        found = clearances_of(
            _model(
                service_clearance="1.0 m all sides, plus 1.2 m overhead for agitator withdrawal"
            )
        )
        assert found.front == Decimal("1.0")
        assert all(v == Decimal("1.0") for v in (found.rear, found.left, found.right))

    def test_it_reaches_the_installation_requirement_instead(self) -> None:
        found = envelope_of(
            _model(
                service_clearance="1.0 m all sides, plus 1.2 m overhead for agitator withdrawal",
                length_m=2.0, width_m=1.0,
            )
        )
        assert found is not None
        assert "overhead" in found.installation.casefold()


class TestACompoundWordDoesNotStealTheNextClausesFigure:
    """A real cached string: 'rear flue 0.10 m between back-to-back runs,
    sides 0.5 m'. A face-word regex with an unbounded gap reads `back` inside
    `back-to-back`, then keeps searching past the clause boundary and finds
    `sides 0.5 m`'s number first -- overwriting the real rear figure (0.10)
    with the sides figure (0.5) and leaving sides itself unreported. This
    class pins the correct, uncorrupted reading."""

    def test_rear_keeps_its_own_figure_not_the_next_clauses(self) -> None:
        found = clearances_of(
            _model(
                service_clearance=(
                    "front (aisle) 3.2 m for reach truck, rear flue 0.10 m "
                    "between back-to-back runs, sides 0.5 m, 0.5 m clear "
                    "below sprinkler/ceiling"
                )
            )
        )
        assert found.rear == Decimal("0.10")

    def test_sides_is_not_swallowed_by_the_compound_words_gap(self) -> None:
        found = clearances_of(
            _model(
                service_clearance=(
                    "front (aisle) 3.2 m for reach truck, rear flue 0.10 m "
                    "between back-to-back runs, sides 0.5 m, 0.5 m clear "
                    "below sprinkler/ceiling"
                )
            )
        )
        assert found.left == found.right == Decimal("0.5")


class TestACirculationAisleIsNotAFace:
    """§11: preserve 'trolley/loading aisle... MHE maneuvering' in Transport /
    Installation Requirement, not a horizontal face. A racking model's front
    clearance is often *stated* as the reach-truck aisle that services it --
    "front (aisle) 3.2 m for reach truck" -- and that aisle is travel space
    the site provides, not this one bay's own service clearance."""

    def test_the_aisle_width_does_not_become_the_front_clearance(self) -> None:
        found = clearances_of(
            _model(
                service_clearance=(
                    "front (aisle) 3.2 m for reach truck, rear flue 0.10 m "
                    "between back-to-back runs, sides 0.5 m"
                )
            )
        )
        assert found.front is None

    def test_the_other_three_faces_still_come_through(self) -> None:
        """Excluding the aisle clause must not also lose the real figures
        stated in the clauses beside it."""
        found = clearances_of(
            _model(
                service_clearance=(
                    "front (aisle) 3.2 m for reach truck, rear flue 0.10 m "
                    "between back-to-back runs, sides 0.5 m"
                )
            )
        )
        assert found.rear == Decimal("0.10")
        assert found.left == found.right == Decimal("0.5")
        assert found.determinable is True


class TestTheInstalledEnvelope:
    def test_length_adds_the_opposing_front_and_rear(self) -> None:
        found = envelope_of(
            _model(service_clearance="front 1.5 m, sides 1.0 m, rear 0.5 m",
                   length_m=3.0, width_m=2.0)
        )
        assert found is not None
        assert found.length_m == Decimal("5.0")  # 3.0 + 1.5 + 0.5

    def test_width_adds_the_opposing_left_and_right(self) -> None:
        found = envelope_of(
            _model(service_clearance="front 1.5 m, sides 1.0 m, rear 0.5 m",
                   length_m=3.0, width_m=2.0)
        )
        assert found is not None
        assert found.width_m == Decimal("4.0")  # 2.0 + 1.0 + 1.0

    def test_the_area_is_the_product_of_the_two(self) -> None:
        found = envelope_of(
            _model(service_clearance="1.0 m all sides", length_m=2.0, width_m=1.0)
        )
        assert found is not None
        assert found.area_m2 == Decimal("12.0")  # 4.0 x 3.0

    def test_it_is_one_unit_not_the_whole_quantity(self) -> None:
        """§11: "Keep one envelope per physical unit. Never merge multiple
        machines into one fictitious block." `envelope_of` takes no quantity,
        which is how that stays true."""
        import inspect  # noqa: PLC0415

        assert "units" not in inspect.signature(envelope_of).parameters
        assert "quantity" not in inspect.signature(envelope_of).parameters

    def test_an_undeterminable_clearance_yields_no_envelope(self) -> None:
        """A body plus an unknown zone is not a number, and a room sized from
        the body alone would be too small."""
        assert envelope_of(
            _model(service_clearance="", length_m=2.0, width_m=1.0)
        ) is None

    def test_a_model_with_no_body_yields_no_envelope(self) -> None:
        assert envelope_of(
            _model(service_clearance="1.0 m all sides", length_m=None, width_m=None)
        ) is None
