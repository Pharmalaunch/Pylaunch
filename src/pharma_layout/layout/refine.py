"""Phase 2: bounded local refinement.

**Off by default under SPEC-v2**, which describes a purely deterministic packing
with no optimization step; ``layout.phase2_passes`` is ``0`` unless a project
turns it up, and everything below describes what happens when it does. It was a
SPEC-v1 feature (§14-15) and is kept, configurable, rather than deleted.

``layout.phase2_passes`` passes. In each, every room is considered for a swap
with every other room in its own zone; the single best-improving swap is
applied, with ascending Room_ID as the tie-break; the loop stops when the passes
run out or when no swap improves the score.

**Swaps are restricted to within one Room Row.** The spec was written for
uniform cells, where a swap is a local move. With cards sized from their own
room dimensions it is not: exchanging a 181-unit card for a 359-unit one changes
where the row wraps, which changes the row count, the corridor count, every
coordinate and every Room_ID. Each candidate would cost a full re-layout and the
objective would be scoring a different building each time. Restricting to one
row keeps the set of cells in that row fixed, so the wrap is preserved and each
pass stays linear. It explores less than the literal reading implies, and that
limitation is registered rather than hidden.

**The objective is evaluated locally, and exactly.** A within-row swap can only
change two things: how fragmented that row's zones are, and the length of the
material-flow legs with an endpoint in that row. Everything else is provably
unchanged -- the row's height is the tallest of an unchanged set of cells, and no
card outside the row moves. So the delta is computed from those two terms alone.
That is not an approximation for speed; it is the whole difference, and it keeps
a pass proportional to the row rather than to the facility.

**Only one of those two terms can actually move, and it is the one weighted 1.**
Read this before tuning ``layout.phase2_weights``. A swap is legal only between
two cards of the same zone, so the sequence of zones along the row is identical
before and after it, and :func:`_fragmentation` counts exactly that sequence --
it is invariant under every move the spec permits. Measured on
``tests/fixtures/calibration.xlsx``: **17 legal swaps offered, 0 of them change
the term.** So ``zone_fragmentation`` at 250 contributes a constant to every
candidate and ``material_travel`` at 1 decides all of them. Raising the 250 does
nothing.

Both numbers here are asserted against a live run by
``TestTheProseMatchesTheMeasurement``, not maintained by hand. The travel figures
below drifted silently once already -- a footprint added to the lookup table
moved them and nothing complained, because only the swap count was pinned.

Both restrictions are the spec's -- §8g permits a swap within a zone, and one
best-improving swap per pass -- so this is documented rather than widened. What
it means in practice is that Phase 2's ceiling is ``layout.phase2_passes``
swaps for a facility of any size, and that Phase 1's zone clustering is what
determines the layout. With the passes turned up on
``tests/fixtures/calibration.xlsx``, Phase 2 applies **no swap at all**, taking
material travel from 7,017 units to 7,017.

**That is a change worth reading, not a figure to update.** It applied one swap
taking travel from 10,052 to 9,579, on a facility of twenty-five rooms derived
one-per-operation. §8b's grouping made it sixteen rooms and the swap population
fell from 29 to 22; §8d's material airlocks took it to 17. None of them improves
travel. Phase 1's zone clustering
already places sixteen rooms as well as an in-row exchange could -- which is the
sentence above, that "Phase 1's zone clustering is what determines the layout",
now true to the point of leaving Phase 2 nothing to do on this input.

A refiner that never fires is a refiner that cannot be seen to work, so this is
the figure to watch: if a larger facility also offers no improving swap, the
question is whether the cost function still discriminates, not whether the
layout is already optimal.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from decimal import Decimal
from itertools import pairwise

from pharma_layout.config.resolved import ResolvedConfig
from pharma_layout.layout.cells import Cell
from pharma_layout.layout.rows import GapRule, PlannedRow
from pharma_layout.model.entities import Room
from pharma_layout.model.units import Units

__all__ = ["RefinementReport", "Refiner", "material_sequence"]


@dataclass(frozen=True, slots=True)
class RefinementReport:
    """What the refinement actually did, for Appendix D and the run summary."""

    passes_run: int
    swaps_applied: tuple[tuple[str, str], ...]
    initial_cost: Decimal
    final_cost: Decimal

    @property
    def improved(self) -> bool:
        return self.final_cost < self.initial_cost


@dataclass(frozen=True, slots=True)
class Refiner:
    """Applies the bounded swap passes to planned rows."""

    passes: int
    within_row_only: bool
    usable_width: Units
    gap: GapRule
    travel_weight: Decimal
    fragmentation_weight: Decimal

    @classmethod
    def from_config(cls, config: ResolvedConfig) -> Refiner:
        return cls(
            passes=config.integer("layout.phase2_passes"),
            within_row_only=config.text("layout.phase2_swap_scope") == "within_row",
            usable_width=Units(config.decimal("layout.usable_row_width_units")),
            gap=GapRule.from_config(config),
            travel_weight=config.decimal("layout.phase2_weights.material_travel"),
            fragmentation_weight=config.decimal("layout.phase2_weights.zone_fragmentation"),
        )

    def refine(
        self, rows: Sequence[PlannedRow], sequence: Mapping[str, int]
    ) -> tuple[tuple[PlannedRow, ...], RefinementReport]:
        """Run the passes, returning the improved rows and what changed.

        ``sequence`` maps room id to its material-flow ordinal; rooms absent from
        it -- support and utility rooms, which no process sequence reaches -- do
        not contribute travel and are still eligible to move for zone cohesion.
        """
        current = list(rows)
        initial = self._total_cost(current, sequence)
        applied: list[tuple[str, str]] = []
        passes_run = 0

        for _ in range(self.passes):
            passes_run += 1
            best = self._best_swap(current, sequence)
            if best is None:
                break
            row_index, i, j = best
            applied.append(
                (current[row_index].cells[i].room_id, current[row_index].cells[j].room_id)
            )
            current[row_index] = _swapped(current[row_index], i, j)

        return tuple(current), RefinementReport(
            passes_run=passes_run,
            swaps_applied=tuple(applied),
            initial_cost=initial,
            final_cost=self._total_cost(current, sequence),
        )

    # ----------------------------------------------------------------- private

    def _best_swap(
        self, rows: Sequence[PlannedRow], sequence: Mapping[str, int]
    ) -> tuple[int, int, int] | None:
        """The single best-improving swap across every row, or None.

        Ties break on ascending Room_ID, which is the spec's rule and was not
        what the code did: taking the first candidate in loop order breaks ties
        by *position*, and after the first pass a row's positions are no longer
        in id order. The two agreed only until a swap had been applied.
        """
        best: tuple[int, int, int] | None = None
        best_gain = Decimal(0)
        best_key: tuple[str, str] | None = None

        for row_index, row in enumerate(rows):
            base = self._row_cost(row, sequence)
            for i in range(len(row.cells)):
                for j in range(i + 1, len(row.cells)):
                    if not self._eligible(row, i, j):
                        continue
                    candidate = _swapped(row, i, j)
                    gain = base - self._row_cost(candidate, sequence)
                    if gain <= 0:
                        continue
                    left, right = row.cells[i].room_id, row.cells[j].room_id
                    key = (min(left, right), max(left, right))
                    if gain > best_gain or (
                        gain == best_gain and (best_key is None or key < best_key)
                    ):
                        best, best_gain, best_key = (row_index, i, j), gain, key

        return best

    def _eligible(self, row: PlannedRow, i: int, j: int) -> bool:
        """Same zone, and the row still fits after the exchange.

        The width check is not redundant: the two-tier gap means swapping two
        cards can change where a zone boundary falls in the row, and therefore
        the row's total width.
        """
        left, right = row.cells[i], row.cells[j]
        if left.zone != right.zone:
            return False
        candidate = _swapped(row, i, j)
        return self.gap.run_width(candidate.cells).value <= self.usable_width.value

    def _row_cost(self, row: PlannedRow, sequence: Mapping[str, int]) -> Decimal:
        """Cost attributable to one row's internal ordering."""
        return self.fragmentation_weight * _fragmentation(
            row.cells
        ) + self.travel_weight * self._travel(row, sequence)

    def _travel(self, row: PlannedRow, sequence: Mapping[str, int]) -> Decimal:
        """Horizontal distance between consecutive process steps inside the row.

        Only the legs whose both endpoints sit in this row respond to a within-row
        swap; a leg leaving the row keeps whichever door it left from, and the
        card at the other end does not move.
        """
        centres = _centres(row, self.gap)
        ordered = sorted(sequence[c.room_id] for c in row.cells if c.room_id in sequence)
        by_ordinal = {
            sequence[c.room_id]: centres[c.room_id] for c in row.cells if c.room_id in sequence
        }
        total = Decimal(0)
        for first, second in pairwise(ordered):
            total += abs(by_ordinal[second] - by_ordinal[first])
        return total

    def _total_cost(self, rows: Sequence[PlannedRow], sequence: Mapping[str, int]) -> Decimal:
        return sum((self._row_cost(r, sequence) for r in rows), Decimal(0))


def _swapped(row: PlannedRow, i: int, j: int) -> PlannedRow:
    cells = list(row.cells)
    cells[i], cells[j] = cells[j], cells[i]
    return replace(row, cells=tuple(cells))


def _fragmentation(cells: Sequence[Cell]) -> Decimal:
    """Adjacent pairs in a row whose functional zones differ.

    A proxy for cluster cohesion: the fewer boundaries a row crosses, the closer
    the packing is to the zone-clustered arrangement Phase 1 aims at.
    """
    return Decimal(sum(1 for a, b in pairwise(cells) if a.zone != b.zone))


def _centres(row: PlannedRow, gap: GapRule) -> dict[str, Decimal]:
    """Card centre offsets within the row, in units from the row's left edge."""
    out: dict[str, Decimal] = {}
    x = Decimal(0)
    for index, cell in enumerate(row.cells):
        if index:
            x += gap.between(row.cells[index - 1], cell).value
        out[cell.room_id] = x + cell.width.value / 2
        x += cell.width.value
    return out


def material_sequence(rooms: Sequence[Room]) -> Mapping[str, int]:
    """Room id to material-flow ordinal, by ascending process sequence.

    A shared room takes the lowest process sequence among its source rows, which
    derive already resolved into ``lead_process_seq``.
    """
    ordered = sorted(
        (r for r in rooms if r.lead_process_seq is not None),
        key=lambda r: (r.lead_process_seq or 0, r.room_id),
    )
    return {room.room_id: index for index, room in enumerate(ordered)}
