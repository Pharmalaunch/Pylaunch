"""Equipment Register rows collapsed to the machines the plant actually buys.

The register answers "what does this source record become", and lists a machine
shared between two drugs once per drug -- correctly. Cost, utility load and
qualification scope all answer a different question: *how many machines are
there*. Answering it from the register's row count buys the shared machine
twice, powers it twice and qualifies it twice, and on the tracked chain that
overstated the equipment line by a third of a billion rupees while every
document still read as consistent.

The collapse is on room, category and model -- the same basis room sizing
already uses, which is why the room holds one footprint where the register holds
two rows.
"""

from __future__ import annotations

from dataclasses import dataclass

from pharma_layout.model.engineering import EngineeringDetail
from pharma_layout.model.entities import Equipment, SourceRecord
from pharma_layout.model.fdm import FacilityDataModel
from pharma_layout.model.sortkeys import EQUIPMENT_ORDER, room_id_sort_value

__all__ = ["Machine", "collapse_to_machines"]


@dataclass(frozen=True, slots=True)
class Machine:
    """One physical machine, and every source record that named it.

    ``qty`` is the largest count any of those records states rather than their
    sum: the Stage-5 sizing formula already summed the demand of every drug the
    machine serves before dividing by its rate, so the number on each record is
    the count for the *group*. Adding them would size the plant against the same
    demand twice.
    """

    room_id: str
    category: str
    model: str | None
    name: str
    qty: int
    items: tuple[Equipment, ...]
    records: tuple[SourceRecord, ...]

    @property
    def sid(self) -> str:
        """The first source record's id, as the machine's stable identity."""
        return self.items[0].sid

    @property
    def sids(self) -> tuple[str, ...]:
        """Every source row this machine answers.

        From each item's own `sids` rather than its lead `sid`, for the reason
        `drugs` gives: §8e's plant-level reconciliation installs one machine
        where several rows describe the same requirement, so the rows a machine
        answers live on the item and reading the lead alone drops the rest.
        """
        return tuple(
            sid for item in self.items for sid in (item.sids or (item.sid,))
        )

    @property
    def drugs(self) -> tuple[str, ...]:
        """Every product this machine serves.

        From each item's own `drugs` rather than its lead `drug`. §8e's
        plant-level reconciliation installs one machine where several rows
        describe the same requirement, so a machine answering rows from two
        products is one item carrying both -- and reading the lead value alone
        reported that the second product had no equipment.
        """
        return tuple(
            sorted({d for item in self.items for d in (item.drugs or (item.drug,)) if d})
        )

    @property
    def detail(self) -> EngineeringDetail:
        """The first record that states a price, or the first record at all.

        Every record of one machine carries the same vendor row, so any of them
        answers -- but a run whose first record happened to be the one with a
        blank price would report a priced machine as unpriced.
        """
        for record in self.records:
            if record.detail.equipment_cost:
                return record.detail
        return self.records[0].detail if self.records else EngineeringDetail()


def collapse_to_machines(facility: FacilityDataModel) -> tuple[Machine, ...]:
    """Equipment Register rows to machines, on room, category and model.

    Sorted by that key so the order is the register's own and does not depend
    on which drug happened to reach the group first.
    """
    by_sid = {record.sid: record for record in facility.records}
    groups: dict[tuple[str, str, str], list[Equipment]] = {}
    for item in sorted(facility.equipment, key=EQUIPMENT_ORDER):
        groups.setdefault((item.room_id, item.category, item.model or ""), []).append(item)

    machines: list[Machine] = []
    for key in sorted(groups, key=lambda k: (room_id_sort_value(k[0]), k[1], k[2])):
        items = tuple(groups[key])
        records = tuple(by_sid[item.sid] for item in items if item.sid in by_sid)
        machines.append(
            Machine(
                room_id=key[0],
                category=key[1],
                model=key[2] or None,
                name=items[0].name,
                qty=max(item.qty for item in items),
                items=items,
                records=records,
            )
        )
    return tuple(machines)
