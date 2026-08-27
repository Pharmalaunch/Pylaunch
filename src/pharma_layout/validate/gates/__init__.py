"""Gate implementations.

Importing this package registers every gate. Modules are imported for their
side effect, which is why the imports look unused.

Gates are brought up alongside the stages they check, most-valuable first: the
handful that catch real geometry defects before the many that pass by
construction. A suite of checks that has never failed is exactly the state this
layer exists to escape.
"""

from __future__ import annotations

from pharma_layout.validate.gates import equipment, presentation, raster, structure

__all__ = ["equipment", "presentation", "raster", "structure"]
