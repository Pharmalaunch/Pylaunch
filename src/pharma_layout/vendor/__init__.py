"""Group 2 -- the Vendor List, its lookup cache, and the copies it enriches.

    vendors  the sizing formula, the ranked picks, the cache these are read from
    filler   the lookup transport, and the only place this package reaches a
             network
    overlay  vendor-enriched copies of both matrices, written beside them

These three lived in :mod:`pharma_layout.matrix` because that is where the first
one was written. It made group 2 impossible to rewrite without editing group 1's
folder, which is the coupling the split exists to remove. Group 1 now imports
nothing from here, and the stage guard enforces it.

**What this group reads is a file, not a model.** It takes the path of a Step 2
workbook and returns the path of a Vendor List. Anything replacing it has one
obligation: produce a workbook ``stages.contracts.assert_vendor_list`` accepts,
because two independent readers downstream both depend on that shape.
"""

from __future__ import annotations

__all__: list[str] = []
