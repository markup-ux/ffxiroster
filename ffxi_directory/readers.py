"""Readers for public roster pages.

Each reader hits only the list the server already posts. Profile, equipment,
bazaar, and auction endpoints are intentionally not requested.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import quote

from ffxi_directory.fields import (
    HORIZON_NATIONS,
    accept_name,
    clean_job,
    clean_nation,
    clean_rank,
    nation_from_image,
)
from ffxi_directory.htmlparse import Cell, parse_tables
from ffxi_directory.model import Sighting

log = logging.getLogger(__name__)

Fetch = Callable[[str], str]

EDEN_PAGE = 50
HORIZON_PAGE = 50
MAX_ONLINE = 3000


class ParseError(Exception):
    """The public page was reachable but did not have the expected list."""


@dataclass(frozen=True)
class Source:
    id: str
    name: str
    kind: str
    list_url: str
    note: str
    read: Callable[[Fetch], list[Sighting]]
    profile_url: Callable[[str], str]


def _name_from_anchors(cells: list[Cell]) -> str | None:
    for cell in cells:
        for anchor in cell.anchors:
            name = accept_name(anchor)
            if name:
                return name
    return None


def _loads(text: str, label: str) -> object:
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise ParseError(f"{label} response was not JSON") from exc


def _require_object(payload: object, label: str) -> dict:
    if not isinstance(payload, dict) or "chars" not in payload:
        raise ParseError(f"{label} response did not contain a character list")
    return payload


def _char_rows(payload: dict) -> list[dict]:
    chars = payload.get("chars")
    if isinstance(chars, dict):
        chars = list(chars.values())
    if not isinstance(chars, list):
        raise ParseError("character list was not a list")
    return [row for row in chars if isinstance(row, dict)]


def read_eden(fetch: Fetch) -> list[Sighting]:
    status_text = fetch("https://www.edenxi.com/api/v1/misc/status").strip()
    if not status_text.isdigit():
        raise ParseError("Eden status was not a count")
    reported = int(status_text)
    if reported > MAX_ONLINE:
        raise ParseError(f"Eden online count {reported} is above the capture cap")
    if reported == 0:
        return []

    sightings: list[Sighting] = []
    offset = 0
    while offset < reported and len(sightings) < MAX_ONLINE:
        payload = _require_object(
            _loads(
                fetch(
                    "https://www.edenxi.com/api/v1/chars"
                    f"?online=true&limit={EDEN_PAGE}&offset={offset}"
                ),
                "Eden",
            ),
            "Eden",
        )
        rows = _char_rows(payload)
        if not rows:
            break
        for row in rows:
            name = accept_name(str(row.get("charname") or ""))
            if name is None:
                log.info("eden skipped name %r", str(row.get("charname") or "")[:40])
                continue
            sightings.append(
                Sighting(
                    name=name,
                    job=clean_job(row.get("jobString") if isinstance(row.get("jobString"), str) else None),
                    rank=None,
                    nation=None,
                    online=True,
                )
            )
        offset += len(rows)
        if len(rows) < EDEN_PAGE:
            break
    return sightings


def read_horizon(fetch: Fetch) -> list[Sighting]:
    sightings: list[Sighting] = []
    page = 1
    while page <= (MAX_ONLINE // HORIZON_PAGE) + 1:
        payload = _require_object(
            _loads(
                fetch(
                    "https://api.horizonxi.com/api/v1/chars"
                    f"?search=&page={page}&limit={HORIZON_PAGE}"
                ),
                "Horizon",
            ),
            "Horizon",
        )
        rows = _char_rows(payload)
        if not rows:
            break
        for row in rows:
            if row.get("isOnline") is not True:
                continue
            name = accept_name(str(row.get("charname") or ""))
            if name is None:
                log.info("horizon skipped name %r", str(row.get("charname") or "")[:40])
                continue
            nation = row.get("nation")
            sightings.append(
                Sighting(
                    name=name,
                    job=clean_job(row.get("jobString") if isinstance(row.get("jobString"), str) else None),
                    rank=clean_rank(row.get("rank") if isinstance(row.get("rank"), str) else None),
                    nation=HORIZON_NATIONS.get(nation) if isinstance(nation, int) else None,
                    online=True,
                )
            )
        if len(rows) < HORIZON_PAGE:
            return sightings
        page += 1
    raise ParseError("Horizon result exceeded the online-list page cap")


def read_dawn(fetch: Fetch) -> list[Sighting]:
    return parse_dawn(fetch("https://dawnxi.net/players"))


def read_gaia(fetch: Fetch) -> list[Sighting]:
    return parse_gaia(fetch("https://gaiaxi.com/?mode=1"))


def parse_dawn(html: str) -> list[Sighting]:
    table = next(
        (
            candidate
            for candidate in parse_tables(html)
            if {header.casefold() for header in candidate.headers} >= {"character", "job", "rank"}
        ),
        None,
    )
    if table is None:
        raise ParseError("Dawn player table not found")
    indexes = {header.casefold(): index for index, header in enumerate(table.headers)}
    sightings: list[Sighting] = []
    for cells, online in table.rows:
        name = _name_from_anchors(cells)
        if name is None:
            continue
        sightings.append(
            Sighting(
                name=name,
                job=_cell_text(cells, indexes.get("job"), clean_job),
                rank=_cell_text(cells, indexes.get("rank"), clean_rank),
                nation=_cell_text(cells, indexes.get("nation"), clean_nation),
                online=online,
            )
        )
    return sightings


def parse_gaia(html: str) -> list[Sighting]:
    if "Players Online" not in html:
        raise ParseError("Gaia online list not found")
    sightings: list[Sighting] = []
    for table in parse_tables(html):
        for cells, online in table.rows:
            if not online:
                continue
            visible = [cell for cell in cells if not cell.hidden]
            name = _name_from_anchors(visible)
            if name is None:
                continue
            job = clean_job(visible[1].text) if len(visible) > 1 else None
            rank = None
            nation = None
            if len(visible) > 2:
                rank = clean_rank(visible[2].text)
                for src in visible[2].imgs:
                    nation = nation_from_image(src)
                    if nation:
                        break
            sightings.append(Sighting(name=name, job=job, rank=rank, nation=nation, online=True))
    return sightings


def _cell_text(cells: list[Cell], index: int | None, clean):
    if index is None or index >= len(cells):
        return None
    return clean(cells[index].text)


def eden_profile(name: str) -> str:
    return f"https://www.edenxi.com/tools/player/{quote(name)}"


def gaia_profile(name: str) -> str:
    return f"https://gaiaxi.com/res/player/characters.xi?charname={quote(name)}"


def dawn_profile(name: str) -> str:
    return f"https://dawnxi.net/players?q={quote(name)}"


def horizon_profile(name: str) -> str:
    return f"https://horizonxi.com/players/{quote(name)}"


SOURCES: tuple[Source, ...] = (
    Source(
        id="eden",
        name="Eden",
        kind="online",
        list_url="https://www.edenxi.com/tools/online",
        note="Online list. Job is whatever that list shows.",
        read=read_eden,
        profile_url=eden_profile,
    ),
    Source(
        id="gaia",
        name="Gaia",
        kind="online",
        list_url="https://gaiaxi.com/",
        note="Online list on the server homepage. The zone column is discarded.",
        read=read_gaia,
        profile_url=gaia_profile,
    ),
    Source(
        id="dawn",
        name="Dawn",
        kind="roster",
        list_url="https://dawnxi.net/players",
        note="Full roster. The page marks who is online. The zone column is discarded.",
        read=read_dawn,
        profile_url=dawn_profile,
    ),
    Source(
        id="horizon",
        name="Horizon",
        kind="online",
        list_url="https://horizonxi.com/players",
        note="Online characters from the public player list. Linkshells and search comments are discarded.",
        read=read_horizon,
        profile_url=horizon_profile,
    ),
)

SOURCES_BY_ID = {source.id: source for source in SOURCES}
