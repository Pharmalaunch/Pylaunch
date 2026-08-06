"""Step 6 -- the twelve-document conceptual and basic-engineering package.

Twelve modules, one per output, run in the order §4a fixes and separated by
barriers: a module is not begun until the previous one's file is written, closed
and present on disk. The engine below them holds §21's constants, the canonical
model of §8 and the shared writers; each module holds only its own document's
assembly, which is what keeps any one of them re-runnable on its own.
"""

from __future__ import annotations
