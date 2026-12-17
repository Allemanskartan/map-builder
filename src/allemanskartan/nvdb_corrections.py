"""Known errors in NVDB that the road network corrects when it reads an extract (#199).

Each correction drops one `net_extent` row that contradicts the legal source: the local
traffic regulation in Transportstyrelsen's register (RDT). A row is matched on sequence,
kind, direction, value and measures (to `TOLERANCE`), so a delivery where Trafikverket has
fixed the row – or changed it in any way – no longer matches, and the correction quietly
stops doing anything. Remove an entry once the current delivery no longer has the row.

Corrections are applied by `nvdb_network.read`, so a fix needs no new extract; changing the
list changes the roadnet output and is a tag-schema change (`tags.SCHEMA_VERSION`).
"""

from __future__ import annotations

from dataclasses import dataclass

TOLERANCE = 1e-6


@dataclass(frozen=True)
class Correction:
    seq: str
    m0: float
    m1: float
    kind: str
    dir: str
    value: str
    issue: int
    source: str  # the regulation that contradicts the row
    why: str

    def matches(self, seq: str, row: tuple[float, float, str, str, str]) -> bool:
        m0, m1, kind, dir_, value = row
        return (
            seq == self.seq
            and kind == self.kind
            and dir_ == self.dir
            and value == self.value
            and abs(m0 - self.m0) <= TOLERANCE
            and abs(m1 - self.m1) <= TOLERANCE
        )


CORRECTIONS: tuple[Correction, ...] = (
    Correction(
        seq="1000:90497",
        m0=0.568261182015674,
        m1=1.0,
        kind="throughban",
        dir="Med och mot",
        value="motordrivna fordon",
        issue=199,
        source="RDT 0114 2013:00023 (Upplands Väsby, Sandavägen)",
        why="The regulation bans through traffic by heavy trucks only (tung lastbil); NVDB "
        "row 1547 of ForbudTrafik (2026-11-17) says all motor vehicles.",
    ),
)


def apply(
    extents: dict[str, list], corrections: tuple[Correction, ...] = CORRECTIONS
) -> list[Correction]:
    """Drop every extent a correction matches, in place; the corrections that matched."""
    used = []
    for c in corrections:
        rows = extents.get(c.seq)
        if not rows:
            continue
        keep = [row for row in rows if not c.matches(c.seq, row)]
        if len(keep) < len(rows):
            rows[:] = keep
            used.append(c)
    return used
