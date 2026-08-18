"""The identity one combined-matrix line carries from Step 2 to Step 3.

Step 3's output names no drug -- §4.3 reads Drug Name and Ingredient off the
matrix to size a shared machine and does not emit them -- so a vendor row can
no longer be matched back to a matrix record by the drug it belongs to. This is
what replaces that.

**Derived, not counted.** The id is a digest of the five columns §4 uses to say
"one machine". A counter would renumber every line below an insertion, which is
exactly what makes a sequence number unusable as identity: §6.3 gives a
combined row its *first member's* sequence, so the other members of a shared
machine carry different ones and would never find their own row.

Because it is derived, any row carrying the five fields recomputes the same
value. That is the property the join rests on -- every member of a shared
machine arrives at one id, and therefore at the one vendor row that prices the
machine they share.

Lives in `model` rather than beside the grouping rule in `matrix` because the
facility's reader sits earlier in the import order than `matrix` does and needs
this too.
"""

from __future__ import annotations

from typing import Final

from pharma_layout.digest import digest_of
from pharma_layout.text import norm

__all__ = ["LINE_ID_HEADER", "LINE_ID_LENGTH", "canonical", "fallback_key", "line_id"]

#: The column both files carry it in, spelled exactly.
LINE_ID_HEADER: Final = "Line ID"

#: Twelve hex characters. Long enough that a collision across a few thousand
#: lines is not a thing that happens, short enough to read in a cell.
LINE_ID_LENGTH: Final = 12


def canonical(value: object) -> str:
    """One key cell reduced to the spelling the identity reads it as.

    Exported, and the *only* way to spell a key cell for identity purposes.
    The id was previously computed from whatever text each caller happened to
    hand over: `matrix.combine` stamped it from stripped cells while the
    facility's reader recomputed it from normalised ones, so a single double
    space or non-breaking space in any of the five columns produced two ids for
    one line -- and the Vendor List built from the stamp was then refused as
    "priced against another file", on a pair that was perfectly self-consistent.
    Two callers agreeing by convention is what caused that, so the
    canonicalisation lives here and no caller can compute a different answer
    from the same cell.

    :func:`~pharma_layout.text.norm` is what does it: NFKC, the invisible and
    non-breaking spaces mapped to ordinary ones, runs of whitespace collapsed,
    ends trimmed. Not case, which stays significant -- see :func:`line_id`.

    The same function spells §4's grouping key in `matrix.combine`, because
    grouping and identity have to answer alike: a form that grouped two rows
    together but gave them different ids, or kept two rows apart under one id,
    would name a group that does not exist either way.
    """
    return norm(value)


def line_id(
    option: str | None,
    stage: str | None,
    operation: str | None,
    category: str | None,
    equipment_name: str | None,
) -> str:
    """The identity of the combined line these five values define.

    :func:`canonical` spells each of the five first -- so ``"Filling  Line"``
    and ``"Filling Line"`` are one line, as §4's grouping key also now says
    they are.

    Canonically spelled but *not* folded. Case stays significant, matching §5's
    own comparison: the grouping rule is case-sensitive, and folding here would
    give one id to two lines the rule keeps apart -- an id naming a group that
    does not exist.

    The five are digested as a list rather than a joined string, so no
    arrangement of delimiters inside the values can make two different lines
    collide.
    """
    return digest_of(
        [canonical(option), canonical(stage), canonical(operation),
         canonical(category), canonical(equipment_name)],
        length=LINE_ID_LENGTH,
    )


def fallback_key(
    sequence: str | None,
    option: str | None,
    operation: str | None,
    category: str | None,
) -> tuple[str, str, str, str]:
    """What a Vendor List with no :data:`LINE_ID_HEADER` is matched on instead.

    Folded as well as canonically spelled, unlike :func:`line_id`: this
    compares text two different tools wrote, where one may have title-cased
    what the other did not, and the existing vendor readers have always
    compared that way.

    Not unique by construction -- two combined rows differing only in stage or
    equipment name would collide -- which is why the caller cross-checks it
    against row position and refuses where they disagree.
    """
    return (
        _folded(sequence), _folded(option), _folded(operation), _folded(category),
    )


def _folded(value: str | None) -> str:
    return canonical(value).casefold()
