"""Fields kept from a public roster page.

A sighting is one name as a server's own site displayed it: job, rank, and
nation. Zone, linkshell, search comment, avatar, and equipment are not part
of this record.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Sighting:
    name: str
    job: str | None
    rank: str | None
    nation: str | None
    online: bool

    def as_tuple(self) -> tuple[str, str | None, str | None, str | None, bool]:
        return (self.name, self.job, self.rank, self.nation, self.online)
