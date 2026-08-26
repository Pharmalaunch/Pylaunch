"""§16n's controlled reviewability views: the same model, less of it at a time.

The master plan carries every mandatory layer, and on a facility of any size
that means a reader auditing one thing -- where a grade changes, where product
goes, which rooms a utility serves -- is reading it through everything else. §16n
answers that with panels: filtered publication views of the identical approved
model, generated only where the master plan cannot be independently audited at
the legibility floor.

**They filter visibility and nothing else.** Never move, resize, regroup,
reclassify, simplify geometry, infer a missing object or alter a route. That is
enforced by construction rather than by care: a panel is the ordinary floor-plan
painters running over the ordinary model, on a canvas that has been told which
layers to drop. There is no second drawing path that could drift from the first.

**We publish the domains this model can actually answer, and no others.** §16n
lists seven; four of them -- separate ingress and egress chains, waste and
dirty-return egress, pairwise pressure relationships, and installed equipment
envelopes -- need model structure this build does not carry. A panel titled
"waste and dirty-return egress" that drew the personnel trace would be worse
than no panel: it would look like an audit and answer a different question.

**The catalogue lives in `model` and the layer arithmetic in `render`.** Which
panels exist and what each is for is a publication decision the sheet planner
has to know before anything is drawn; turning a panel's layer *names* into the
canvas ranks that drop them is a rendering detail. Splitting them is what keeps
`layout` from importing `render`, which the stage-order guard forbids and which
it caught the moment this was written the other way round.

**Panels are sheets here, not a strip below the legend.** §16c composes one
canvas that grows; this build has published a sheet *set* since it was written,
with a campus sheet and a legend index already in it. Appending panels to a
single tall canvas would mean retiring that, which is a composition decision
rather than a reviewability one.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Final

__all__ = ["PANELS", "PanelView", "panel"]

#: Layers that carry the plan itself. A panel that dropped these would be a
#: filter with nothing left to filter.
_ALWAYS: Final[frozenset[str]] = frozenset(
    {"SHEET", "BOUNDARY", "CORRIDOR", "CARD_SHADOW", "CARD_FILL", "CARD_CHROME", "TITLE"}
)


@dataclass(frozen=True, slots=True)
class PanelView:
    """One filtered view: what it is for, and what it lets through."""

    code: str
    title: str
    #: What a reader is meant to be able to check on this panel, printed on it.
    question: str
    #: Layers kept in addition to `_ALWAYS`.
    shows: frozenset[str] = field(default_factory=frozenset)

    @property
    def heading(self) -> str:
        return f"{self.code}  {self.title}"


#: The order is the order they publish in, and it runs from the classification a
#: reader establishes first to the services that depend on all of it.
PANELS: Final[tuple[PanelView, ...]] = (
    PanelView(
        code="V-01",
        title="GMP zoning, classification and transitions",
        question=(
            "Every room's background classification, its local critical zone where it has "
            "one, and the change rooms between grades -- with the flow traces removed."
        ),
        shows=frozenset({"CARD_TEXT", "CRITICAL", "LABEL", "DOOR", "LEGEND"}),
    ),
    PanelView(
        code="V-02",
        title="Material flow",
        question=(
            "Where material goes, leg by leg, against the rooms it passes through -- with "
            "the equipment watermarks and the personnel trace removed."
        ),
        shows=frozenset({"CARD_TEXT", "FLOW_MATERIAL", "DOOR", "LABEL", "LEGEND"}),
    ),
    PanelView(
        code="V-03",
        title="Personnel access",
        question=(
            "How people reach each room and which change room they pass through. Not yet "
            "separated into ingress and egress chains: this model carries one personnel "
            "trace, and a panel claiming two would be claiming a thing that was not proved."
        ),
        shows=frozenset({"CARD_TEXT", "FLOW_PERSONNEL", "DOOR", "LABEL", "LEGEND"}),
    ),
    PanelView(
        code="V-04",
        title="Access and openings",
        question=(
            "How equipment and people get in and out: every machine at its true "
            "footprint, every door with its approved clear width, the double leaves "
            "above the single-leaf maximum, and the exterior shutters. This panel is "
            "where a reader checks whether what is installed can actually be brought "
            "in, so it is the one that has to show both halves at one scale."
        ),
        shows=frozenset({
            "EQUIPMENT",
            "EQUIPMENT_LABEL",
            "WATERMARK",
            "CARD_TEXT",
            "DOOR",
            "SHUTTER",
            "LABEL",
            "LEGEND",
        }),
    ),
    PanelView(
        code="V-05",
        title="Site, vehicle and utility context",
        question=(
            "The site elements, the vehicle routes and the resolved utility row with the "
            "rooms each utility serves -- with the interior traces removed."
        ),
        shows=frozenset({"SITE", "ROUTE", "LABEL", "LEGEND"}),
    ),
)

_BY_CODE = {view.code: view for view in PANELS}


def panel(code: str) -> PanelView:
    try:
        return _BY_CODE[code]
    except KeyError:
        raise KeyError(f"{code!r} is not a panel; the set is {sorted(_BY_CODE)}") from None
