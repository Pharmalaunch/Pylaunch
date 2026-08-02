"""Door dimensions: one ingress rule, sized from the room's equipment.

The sizer is the door's single source, the way ``DimFormatter`` is the room's:
the Room Register cell, the rich card's line and the drawing's leaf all read
what it returns, so there is no second path for them to disagree on.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from pharma_layout.config.loader import load_config
from pharma_layout.derive.doors import DoorSizer
from pharma_layout.model.dim import Dim
from pharma_layout.model.entities import Equipment
from pharma_layout.model.enums import Confidence
from pharma_layout.model.units import Metres


def _equip(length: str, width: str) -> Equipment:
    return Equipment(
        sid="E",
        room_id="R-01",
        name="x",
        model=None,
        category="c",
        qty=1,
        qty_confidence=Confidence.DERIVED,
        dims=Dim(Metres(Decimal(length)), Metres(Decimal(width))),
        dims_confidence=Confidence.DERIVED,
        footprint_rule_id="rule",
        drug="d",
    )


def _m(value: str) -> Metres:
    return Metres(Decimal(value))


@pytest.fixture
def sizer() -> DoorSizer:
    return DoorSizer.from_config(load_config())


class TestDoorSizer:
    def test_a_room_with_no_equipment_takes_the_personnel_door(self, sizer: DoorSizer) -> None:
        assert sizer.dim(()) == Dim(_m("1.0"), _m("2.1"))

    def test_an_equipped_door_is_the_widest_footprint_plus_clearance(
        self, sizer: DoorSizer
    ) -> None:
        assert sizer.dim([_equip("2.5", "1.8")]) == Dim(_m("3.1"), _m("2.4"))

    def test_the_longer_side_governs_whichever_field_holds_it(self, sizer: DoorSizer) -> None:
        """Ingress is edge-on: the wider of length and width is what has to fit."""
        assert sizer.dim([_equip("1.2", "3.4")]).length == _m("4.0")

    def test_the_widest_of_several_items_sets_the_door(self, sizer: DoorSizer) -> None:
        items = [_equip("1.0", "1.0"), _equip("2.6", "1.9"), _equip("1.5", "1.5")]
        assert sizer.dim(items).length == _m("3.2")

    def test_the_opening_never_falls_below_the_minimum(self, sizer: DoorSizer) -> None:
        """Equipment small enough that even with clearance it stays under the
        floor: 0.3 + 0.6 = 0.9, so the door is the 1.0 minimum, not narrower."""
        assert sizer.dim([_equip("0.3", "0.2")]).length == _m("1.0")

    def test_an_equipped_door_stands_at_the_material_height(self, sizer: DoorSizer) -> None:
        assert sizer.dim([_equip("2.0", "1.5")]).width == _m("2.4")
