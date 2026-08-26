"""Turning a panel's layer names into the canvas ranks that drop them.

The catalogue -- which views exist and what each is for -- lives in
:mod:`pharma_layout.model.panels`, because the sheet planner has to know it
before anything is drawn and `layout` may not import `render`. What is left here
is the arithmetic that only the canvas can do.
"""

from __future__ import annotations

from pharma_layout.model.panels import PanelView
from pharma_layout.render.canvas import LAYER

__all__ = ["layers_for"]

#: Layers that carry the plan itself. A panel that dropped these would be a
#: filter with nothing left to filter.
_ALWAYS: frozenset[str] = frozenset(
    {"SHEET", "BOUNDARY", "CORRIDOR", "CARD_SHADOW", "CARD_FILL", "CARD_CHROME", "TITLE"}
)


def layers_for(view: PanelView) -> frozenset[int]:
    """The numeric layers this panel drops.

    Expressed as what is *dropped* because that is what the canvas needs, and
    derived from what the panel keeps because that is what a reader of the
    catalogue is thinking about.
    """
    kept = _ALWAYS | view.shows
    unknown = kept - set(LAYER)
    if unknown:
        raise KeyError(f"{view.code} names layers that do not exist: {sorted(unknown)}")
    return frozenset(rank for name, rank in LAYER.items() if name not in kept)
