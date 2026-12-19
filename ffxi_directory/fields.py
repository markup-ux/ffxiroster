"""Normalize the few roster fields this log keeps."""

from __future__ import annotations

import re

_NATIONS = {
    "san d'oria": "San d'Oria",
    "sandoria": "San d'Oria",
    "bastok": "Bastok",
    "windurst": "Windurst",
    "jeuno": "Jeuno",
}

# Horizon's public character payload uses the same nation indexes as character creation.
HORIZON_NATIONS = {0: "San d'Oria", 1: "Bastok", 2: "Windurst"}

_HIDDEN_JOBS = {"?", "?/?", "/"}
_HIDDEN_RANKS = {"", "?", "-", "unknown", "unknown rank"}


def accept_name(raw: str) -> str | None:
    """Keep a character name and reject zone text or sentences."""
    name = " ".join(raw.split())
    if " " in name or not 1 <= len(name) <= 15:
        return None
    if not name[0].isalpha():
        return None
    if all(char.isalnum() or char in "_'-" for char in name):
        return name
    return None


def clean_job(raw: str | None) -> str | None:
    if raw is None:
        return None
    text = " ".join(raw.replace("\xa0", " ").split())
    text = re.sub(r"\s*/\s*", "/", text)
    if not text:
        return None
    if text in _HIDDEN_JOBS:
        return "?"
    return text[:80]


def clean_rank(raw: str | None) -> str | None:
    if raw is None:
        return None
    text = " ".join(str(raw).split())
    if text.casefold() in _HIDDEN_RANKS:
        return None
    match = re.fullmatch(r"(?:rank\s+)?(\d{1,2})", text, re.IGNORECASE)
    if match:
        return str(int(match.group(1)))
    return None


def clean_nation(raw: str | None) -> str | None:
    if raw is None:
        return None
    text = " ".join(raw.split())
    return _NATIONS.get(text.casefold())


def nation_from_image(src: str) -> str | None:
    filename = src.rsplit("/", 1)[-1].split("?", 1)[0]
    stem = filename.rsplit(".", 1)[0]
    return _NATIONS.get(stem.casefold())


def whitespace(text: str) -> str:
    return " ".join(text.replace("\xa0", " ").split())
