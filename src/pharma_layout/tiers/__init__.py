"""The joined read of the Step 2 workbook and the Vendor List, for all three tiers.

    source   the two inputs, read once and joined on drug + ingredient + operation
    model    what that join means: products, per-option plans, equipment lines
    sharing  which machines two products may share
    maco     the cleaning-validation arithmetic that sharing decision rests on

**A shared kernel, and deliberately named as one.** Two deliverables read this:
the Consolidated Equipment Options Report, which compares the three equipment
tiers, and the SOP set, which is written against one of them. The model class
said so itself long before this package existed -- "both deliverables' single
source". While it lived in :mod:`pharma_layout.sop` the options report could not
leave that package without dragging the SOP set behind it.

**It reads and writes nothing.** No workbook, no document, no path returned.
That is the whole licence for two groups to depend on one module: a shared
*reader* cannot make two deliverables disagree, where a shared *writer* would be
a second answer to a question one of them had already answered.

**All three option tiers are read, on purpose.** Every stage before this takes a
single ``--option`` and refuses a stacked matrix by name, because choosing
changes the equipment set and therefore every coordinate on the drawing. The
options report exists to compare the three, so reading all of them here is the
requirement rather than an oversight.
"""

from __future__ import annotations

__all__: list[str] = []
