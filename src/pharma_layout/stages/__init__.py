"""The three artifact groups, each behind one entry point.

    matrix_stage   -> Equipment Matrix 1 and 2
    vendor_stage   -> Vendor List, the options report, the enriched matrices
    facility_stage -> the room and equipment registers, the plan, the schematics

Each exposes a single ``run(inputs, out_dir, config)``. Every optional knob lives
on the frozen inputs record, so a group growing a setting is a dataclass field
rather than a signature change rippling through the command line, the local app
and the chain.

**This package is the only one allowed to see all three groups.** The import
guard puts it last, which is what makes :mod:`~pharma_layout.stages.contracts`
able to assert a file against both of its independent readers at once -- and
what stops any group reaching sideways into another through here.
"""

from __future__ import annotations

from pharma_layout.stages import contracts, facility_stage, matrix_stage, vendor_stage

__all__ = ["contracts", "facility_stage", "matrix_stage", "vendor_stage"]
