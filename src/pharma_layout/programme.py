"""The facility area programme, and the plot it has to fit on (§17a-§17c).

An area figure is worth exactly as much as the arithmetic behind it, so none of
this returns a number on its own. Every line carries the sum that produced it,
and the check that the lines add up to the total is a gate rather than a
comment.

**Bottom-up, never a bounding-box remainder.** §17a names five categories and
they are computed in that order: the rooms, the gowning airlocks called out
separately because a change room is a different functional class from a process
room, the corridors measured from the layout that was actually built, and then
the two allowances for the things a room schedule cannot see -- the partitions
between the rooms, and the plant that conditions them. A building whose area was
taken from its outline would state the same total and be unable to say what any
of it was for.

**Two totals that are never one.** §17b: the Building Gross Area is the enclosed
conditioned building; the Site Development Area is the yard around it -- truck
courts, gate, utility yard, ETP, fire water. Adding them produces the Total Site
Parcel and nothing else, and no site element is ever counted into the building.

**Metres, from sheet space, said out loud.** The rooms are metric already. The
corridors and the site strips exist only as placed geometry, so they cross back
through :meth:`Scale.to_metres` -- the one named crossing, used here because a
programme is a derived report by definition and says so on its face.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Final

from pharma_layout.config.resolved import ResolvedConfig
from pharma_layout.model.entities import SiteElement
from pharma_layout.model.enums import RoomKind
from pharma_layout.model.fdm import FacilityDataModel
from pharma_layout.model.geometry import Rect
from pharma_layout.model.units import Metres, Scale, SquareMetres, Units

__all__ = ["AreaLine", "Programme", "Span", "build_programme"]

#: Reported to this many decimals. Areas are square metres of building; a
#: hundredth of one is below the precision of every input that produced it.
_AREA_DP: Final = Decimal("0.01")
_LENGTH_DP: Final = Decimal("0.01")
_ZERO: Final = SquareMetres(Decimal(0))


@dataclass(frozen=True, slots=True)
class AreaLine:
    """One named category, its area, and the sum that produced it."""

    name: str
    area: SquareMetres
    #: The arithmetic, in words. §17a requires the figure be auditable, and a
    #: line that states only a total cannot be audited without the source.
    arithmetic: str


@dataclass(frozen=True, slots=True)
class Span:
    """One component of a plot dimension, with the running total after it."""

    name: str
    length: Metres
    running: Metres


@dataclass(frozen=True, slots=True)
class Programme:
    """§17a-§17c: what the building costs in area, and what plot holds it."""

    lines: tuple[AreaLine, ...]
    #: The five §17a categories summed: a *programmed* area, built bottom-up.
    building_gross: SquareMetres
    #: Net room area over Building Gross Area -- the number a reviewer checks
    #: against sterile-facility norms.
    net_to_gross: Decimal
    #: The building block as drawn: the envelope the rooms and corridors
    #: occupy. Not the same quantity as the gross area and never added to it --
    #: one is programmed from categories, the other is measured off the plan.
    building_footprint: SquareMetres
    site_development: SquareMetres
    total_parcel: SquareMetres
    breadth: tuple[Span, ...]
    length: tuple[Span, ...]

    @property
    def plot_breadth(self) -> Metres:
        return self.breadth[-1].running if self.breadth else Metres(Decimal(0))

    @property
    def plot_length(self) -> Metres:
        return self.length[-1].running if self.length else Metres(Decimal(0))

    @property
    def net_room_area(self) -> SquareMetres:
        return self.lines[0].area


def build_programme(
    model: FacilityDataModel, config: ResolvedConfig, scale: Scale
) -> Programme:
    """Compute the programme for a placed model.

    Pure: the same model, config and scale give the same figures, which is what
    lets a gate recompute it and compare rather than trusting a stored total.
    """
    wall = config.decimal("programme.wall_partition_fraction")
    grey = config.decimal("programme.technical_space_fraction")

    change = [r for r in model.rooms if r.kind is RoomKind.CHANGE]
    others = [r for r in model.rooms if r.kind is not RoomKind.CHANGE]
    net = _sum_areas(r.dims.area for r in others)
    airlocks = _sum_areas(r.dims.area for r in change)
    corridors = _sum_areas(
        _rect_area(band.band, scale) for b in model.buildings for band in b.corridors
    )

    # §17a(4): "applied to the sum of the preceding categories". The three
    # physical categories are that sum, and §17a(5) is applied to the same base
    # -- see `programme.gross_up_basis`, which is where that reading is recorded.
    base = SquareMetres(net.value + airlocks.value + corridors.value)
    partitions = SquareMetres(base.value * wall)
    technical = SquareMetres(base.value * grey)

    lines = (
        AreaLine(
            "Net room area",
            net,
            f"sum of {len(others)} process and support room footprints, "
            "change rooms excluded",
        ),
        AreaLine(
            "Airlocks and gowning (PAL/MAL)",
            airlocks,
            f"sum of {len(change)} change-room footprints",
        ),
        AreaLine(
            "Primary circulation",
            corridors,
            f"{sum(len(b.corridors) for b in model.buildings)} corridor band(s) "
            "measured from the placed layout",
        ),
        AreaLine(
            "Wall and partition allowance",
            partitions,
            f"{_pct(wall)} of {_m2(base)} (the three preceding categories)",
        ),
        AreaLine(
            "Mechanical / HVAC technical space",
            technical,
            f"{_pct(grey)} of {_m2(base)} (the three preceding categories)",
        ),
    )
    gross = _sum_areas(line.area for line in lines)

    # §17b, measured rather than assembled. The parcel is the site boundary the
    # layout drew; the footprint is the building envelope standing on it; the
    # development area is what is left, which is the yard. Summing the site
    # *pictograms* instead would report 173 m2 of truck court, gate, ETP and
    # fire-water tank -- those boxes are a legend strip, not scaled ground.
    footprint = _round_area(
        _rect_area(model.buildings[0].envelope, scale) if model.buildings else _ZERO
    )
    parcel = _round_area(_boundary_area(model, scale) or SquareMetres(footprint.value))
    # Subtracted from the rounded pair, not rounded after subtracting: §17b's one
    # defined sum is parcel = footprint + development, and it has to hold for the
    # three figures as printed or the reader checking it finds a stray centimetre.
    development = SquareMetres(max(Decimal(0), parcel.value - footprint.value))

    return Programme(
        lines=lines,
        building_gross=_round_area(gross),
        net_to_gross=(
            (net.value / gross.value).quantize(Decimal("0.001"))
            if gross.value > 0
            else Decimal(0)
        ),
        building_footprint=footprint,
        site_development=development,
        total_parcel=parcel,
        breadth=_breadth(model, scale),
        length=_length(model, scale),
    )


def _boundary_area(model: FacilityDataModel, scale: Scale) -> SquareMetres | None:
    """The plot, from the site boundary the layout drew, or None where none was."""
    boundary = model.site_boundary
    if boundary is None or not boundary.points:
        return None
    xs = [p.x.value for p in boundary.points]
    ys = [p.y.value for p in boundary.points]
    width = scale.to_metres(Units(max(xs) - min(xs)))
    height = scale.to_metres(Units(max(ys) - min(ys)))
    return width.by(height)


# ------------------------------------------------------------------ §17c


def _breadth(model: FacilityDataModel, scale: Scale) -> tuple[Span, ...]:
    """Across the plot: the widest row, its gaps, then the two side strips.

    Every term measured off the placement, none re-derived. The packer decides
    which row is widest and where the gaps fall, and the side margins are not
    symmetric in practice -- 100 units left against 139 right on the tracked
    matrix -- so taking the margin constant twice would state a plot the layout
    did not draw. §17c wants a derivation the reader can trace, which means it
    has to trace to what was built.

    Two totals, as §17c requires: the building block, then the site parcel.
    """
    if not model.buildings:
        return ()
    building = model.buildings[0]
    at = {p.room_id: p for p in building.placements}
    widest = max(
        (row for row in building.rows if row.room_ids),
        key=lambda row: sum(at[r].rect.width.value for r in row.room_ids if r in at),
        default=None,
    )
    if widest is None:
        return ()
    placed = [at[r] for r in widest.room_ids if r in at]
    rooms = scale.to_metres(_units_sum(p.rect.width for p in placed))
    block = scale.to_metres(building.envelope.width)

    items: list[tuple[str, Metres]] = [
        (f"Room Row {widest.number}: {len(placed)} room length(s)", rooms),
        (f"Inter-room gaps and margins in Row {widest.number}", block - rooms),
    ]
    left, right = _side_margins(model, scale)
    if left.value or right.value:
        items.append(("Site strip, left", left))
        items.append(("Site strip, right", right))
    return _running(*items)


def _length(model: FacilityDataModel, scale: Scale) -> tuple[Span, ...]:
    """Down the plot: every row and corridor in order, the gaps, the strips.

    Stacked in physical order rather than grouped by kind, because that is the
    order somebody walks the building in and the order §17c asks for. The
    separation gaps are the remainder of the envelope after the bands, which is
    exactly what they are, and closes the block dimension to the digit.

    The top and bottom site strips are the plot margins -- the context strip is
    drawn *inside* the top margin, not above it, so counting the strip and the
    margin separately would add the same ground twice.
    """
    if not model.buildings:
        return ()
    building = model.buildings[0]
    at = {p.room_id: p for p in building.placements}

    bands: list[tuple[Decimal, str, Metres]] = []
    for row in building.rows:
        placed = [at[r] for r in row.room_ids if r in at]
        if not placed:
            continue
        bands.append(
            (
                min(p.rect.y.value for p in placed),
                f"Room Row {row.number}",
                scale.to_metres(_u(max(p.rect.bottom.value for p in placed)
                                   - min(p.rect.y.value for p in placed))),
            )
        )
    bands.extend(
        (band.band.y.value, f"Corridor {band.number}", scale.to_metres(band.band.height))
        for band in building.corridors
    )
    ordered = sorted(bands, key=lambda b: b[0])
    items: list[tuple[str, Metres]] = [(name, size) for _, name, size in ordered]
    stacked = Metres(sum((size.value for _, _, size in ordered), Decimal(0)))
    block = scale.to_metres(building.envelope.height)
    items.append(("Row and corridor separation gaps", block - stacked))

    top, bottom = _end_margins(model, scale)
    if top.value:
        items.append(("Top site-context strip", top))
    if bottom.value:
        items.append(("Bottom utility row", bottom))
    return _running(*items)


def _side_margins(model: FacilityDataModel, scale: Scale) -> tuple[Metres, Metres]:
    """Plot edge to building edge, left and right, as drawn."""
    return _margins(model, scale, horizontal=True)


def _end_margins(model: FacilityDataModel, scale: Scale) -> tuple[Metres, Metres]:
    """Plot edge to building edge, top and bottom, as drawn."""
    return _margins(model, scale, horizontal=False)


def _margins(
    model: FacilityDataModel, scale: Scale, *, horizontal: bool
) -> tuple[Metres, Metres]:
    boundary = model.site_boundary
    if boundary is None or not boundary.points or not model.buildings:
        return Metres(Decimal(0)), Metres(Decimal(0))
    envelope = model.buildings[0].envelope
    if horizontal:
        edge = [p.x.value for p in boundary.points]
        near, far = envelope.x.value, envelope.right.value
    else:
        edge = [p.y.value for p in boundary.points]
        near, far = envelope.y.value, envelope.bottom.value
    return (
        scale.to_metres(_u(max(Decimal(0), near - min(edge)))),
        scale.to_metres(_u(max(Decimal(0), max(edge) - far))),
    )


# --------------------------------------------------------------- arithmetic


def _running(*items: tuple[str, Metres]) -> tuple[Span, ...]:
    """Turn components into rows carrying the total so far.

    The running total accumulates the *rounded* component, not the exact one.
    §17c offers this matrix so "the reader can trace how each dimension was
    formed", and a reader traces it by adding the printed column: a total
    carried at full precision and rounded only at the end drifts a centimetre
    off that sum and makes the table look wrong when it is the rounding that
    moved. Better that the printed figures add up.
    """
    total = Decimal(0)
    out: list[Span] = []
    for name, length in items:
        shown = length.value.quantize(_LENGTH_DP)
        total += shown
        out.append(Span(name, Metres(shown), Metres(total)))
    return tuple(out)


def _rect_area(rect: Rect, scale: Scale) -> SquareMetres:
    return scale.to_metres(rect.width).by(scale.to_metres(rect.height))


def _sum_areas(areas: Iterable[SquareMetres]) -> SquareMetres:
    return SquareMetres(sum((a.value for a in areas), Decimal(0)))


def _units_sum(lengths: Iterable[Units]) -> Units:
    return Units(sum((length.value for length in lengths), Decimal(0)))


def _tallest(elements: Sequence[SiteElement]) -> Units:
    return Units(max(e.rect.height.value for e in elements))


def _u(value: Decimal) -> Units:
    return Units(value)


def _round_area(area: SquareMetres) -> SquareMetres:
    return SquareMetres(area.value.quantize(_AREA_DP))


def _m2(area: SquareMetres) -> str:
    return f"{area.value.quantize(_AREA_DP)} m2"


def _pct(fraction: Decimal) -> str:
    return f"{(fraction * 100).quantize(Decimal('0.1'))}%"
