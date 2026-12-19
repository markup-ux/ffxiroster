"""SQLite store for poll history. There is no zone column."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
from pathlib import Path

from ffxi_directory.model import Sighting

SCHEMA = """
CREATE TABLE IF NOT EXISTS polls (
  id INTEGER PRIMARY KEY,
  server_id TEXT NOT NULL,
  fetched_at TEXT NOT NULL,
  status TEXT NOT NULL,
  observed INTEGER NOT NULL DEFAULT 0,
  online INTEGER NOT NULL DEFAULT 0,
  digest TEXT,
  error TEXT
);

CREATE TABLE IF NOT EXISTS observations (
  server_id TEXT NOT NULL,
  name_key TEXT NOT NULL,
  display_name TEXT NOT NULL,
  day TEXT NOT NULL,
  first_seen_at TEXT NOT NULL,
  last_seen_at TEXT NOT NULL,
  samples INTEGER NOT NULL,
  online_samples INTEGER NOT NULL,
  job TEXT,
  rank TEXT,
  nation TEXT,
  PRIMARY KEY (server_id, name_key, day)
);

CREATE TABLE IF NOT EXISTS changes (
  id INTEGER PRIMARY KEY,
  server_id TEXT NOT NULL,
  name_key TEXT NOT NULL,
  display_name TEXT NOT NULL,
  observed_at TEXT NOT NULL,
  job TEXT,
  rank TEXT,
  nation TEXT
);

CREATE TABLE IF NOT EXISTS latest (
  server_id TEXT NOT NULL,
  name_key TEXT NOT NULL,
  display_name TEXT NOT NULL,
  job TEXT,
  rank TEXT,
  nation TEXT,
  online INTEGER NOT NULL,
  seen_at TEXT NOT NULL,
  PRIMARY KEY (server_id, name_key)
);

CREATE INDEX IF NOT EXISTS idx_obs_name ON observations (name_key);
CREATE INDEX IF NOT EXISTS idx_changes_name ON changes (server_id, name_key, id);
CREATE INDEX IF NOT EXISTS idx_polls_server ON polls (server_id, id DESC);
"""


def dedupe(sightings: list[Sighting]) -> list[Sighting]:
    by_name: dict[str, Sighting] = {}
    for sighting in sightings:
        key = sighting.name.casefold()
        previous = by_name.get(key)
        if previous is None or (sighting.online and not previous.online) or sighting.online == previous.online:
            by_name[key] = sighting
    return [by_name[key] for key in sorted(by_name)]


def digest_for(sightings: list[Sighting]) -> str:
    rows = [
        {
            "name": sighting.name.casefold(),
            "display": sighting.name,
            "job": sighting.job,
            "rank": sighting.rank,
            "nation": sighting.nation,
            "online": sighting.online,
        }
        for sighting in dedupe(sightings)
    ]
    payload = json.dumps(rows, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


class Database:
    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self._lock = threading.Lock()
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA busy_timeout=5000")
        self.conn.executescript(SCHEMA)

    def close(self) -> None:
        with self._lock:
            self.conn.close()

    def _tx(self, fn):
        with self._lock:
            try:
                result = fn(self.conn)
                self.conn.commit()
                return result
            except Exception:
                self.conn.rollback()
                raise

    def _query(self, fn):
        with self._lock:
            return fn(self.conn)

    def record_success(self, server_id: str, fetched_at: str, sightings: list[Sighting]) -> str:
        rows = dedupe(sightings)
        digest = digest_for(rows)
        day = fetched_at[:10]

        def write(conn: sqlite3.Connection) -> None:
            online = sum(1 for row in rows if row.online)
            conn.execute(
                """
                INSERT INTO polls (server_id, fetched_at, status, observed, online, digest)
                VALUES (?, ?, 'ok', ?, ?, ?)
                """,
                (server_id, fetched_at, len(rows), online, digest),
            )
            conn.execute("DELETE FROM latest WHERE server_id = ?", (server_id,))
            for sighting in rows:
                key = sighting.name.casefold()
                conn.execute(
                    """
                    INSERT INTO latest (server_id, name_key, display_name, job, rank, nation, online, seen_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        server_id,
                        key,
                        sighting.name,
                        sighting.job,
                        sighting.rank,
                        sighting.nation,
                        1 if sighting.online else 0,
                        fetched_at,
                    ),
                )
                previous = conn.execute(
                    """
                    SELECT job, rank, nation FROM changes
                    WHERE server_id = ? AND name_key = ?
                    ORDER BY id DESC LIMIT 1
                    """,
                    (server_id, key),
                ).fetchone()
                current = (sighting.job, sighting.rank, sighting.nation)
                if previous is None or (previous["job"], previous["rank"], previous["nation"]) != current:
                    conn.execute(
                        """
                        INSERT INTO changes (server_id, name_key, display_name, observed_at, job, rank, nation)
                        VALUES (?, ?, ?, ?, ?, ?, ?)
                        """,
                        (server_id, key, sighting.name, fetched_at, sighting.job, sighting.rank, sighting.nation),
                    )
                existing = conn.execute(
                    """
                    SELECT samples, online_samples FROM observations
                    WHERE server_id = ? AND name_key = ? AND day = ?
                    """,
                    (server_id, key, day),
                ).fetchone()
                online_bit = 1 if sighting.online else 0
                if existing is None:
                    conn.execute(
                        """
                        INSERT INTO observations (
                          server_id, name_key, display_name, day, first_seen_at, last_seen_at,
                          samples, online_samples, job, rank, nation
                        ) VALUES (?, ?, ?, ?, ?, ?, 1, ?, ?, ?, ?)
                        """,
                        (
                            server_id,
                            key,
                            sighting.name,
                            day,
                            fetched_at,
                            fetched_at,
                            online_bit,
                            sighting.job,
                            sighting.rank,
                            sighting.nation,
                        ),
                    )
                else:
                    conn.execute(
                        """
                        UPDATE observations
                        SET display_name = ?, last_seen_at = ?, samples = ?, online_samples = ?,
                            job = ?, rank = ?, nation = ?
                        WHERE server_id = ? AND name_key = ? AND day = ?
                        """,
                        (
                            sighting.name,
                            fetched_at,
                            existing["samples"] + 1,
                            existing["online_samples"] + online_bit,
                            sighting.job,
                            sighting.rank,
                            sighting.nation,
                            server_id,
                            key,
                            day,
                        ),
                    )

        self._tx(write)
        return digest

    def record_failure(self, server_id: str, fetched_at: str, error: str) -> None:
        def write(conn: sqlite3.Connection) -> None:
            conn.execute(
                """
                INSERT INTO polls (server_id, fetched_at, status, observed, online, error)
                VALUES (?, ?, 'error', 0, 0, ?)
                """,
                (server_id, fetched_at, error[:240]),
            )

        self._tx(write)

    def latest_polls(self) -> dict[str, sqlite3.Row]:
        def read(conn: sqlite3.Connection) -> dict[str, sqlite3.Row]:
            rows = conn.execute(
                """
                SELECT polls.* FROM polls
                JOIN (
                  SELECT server_id, MAX(id) AS id FROM polls GROUP BY server_id
                ) newest ON newest.id = polls.id
                """
            ).fetchall()
            return {row["server_id"]: row for row in rows}

        return self._query(read)

    def polls_for(self, server_id: str, limit: int = 8) -> list[sqlite3.Row]:
        def read(conn: sqlite3.Connection) -> list[sqlite3.Row]:
            return conn.execute(
                """
                SELECT * FROM polls WHERE server_id = ?
                ORDER BY id DESC LIMIT ?
                """,
                (server_id, limit),
            ).fetchall()

        return self._query(read)

    def latest_names(self, server_id: str) -> list[sqlite3.Row]:
        def read(conn: sqlite3.Connection) -> list[sqlite3.Row]:
            return conn.execute(
                """
                SELECT display_name, job, rank, nation, online, seen_at
                FROM latest WHERE server_id = ?
                ORDER BY name_key
                """,
                (server_id,),
            ).fetchall()

        return self._query(read)

    def search(self, query: str, limit: int = 50) -> list[sqlite3.Row]:
        escaped = query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")

        def read(conn: sqlite3.Connection) -> list[sqlite3.Row]:
            return conn.execute(
                """
                SELECT name_key,
                       MAX(display_name) AS display_name,
                       GROUP_CONCAT(DISTINCT server_id) AS servers
                FROM observations
                WHERE name_key LIKE ? ESCAPE '\\'
                GROUP BY name_key
                ORDER BY CASE WHEN name_key = ? THEN 0
                              WHEN name_key LIKE ? ESCAPE '\\' THEN 1
                              ELSE 2 END,
                         name_key
                LIMIT ?
                """,
                (f"%{escaped}%", query, f"{escaped}%", limit),
            ).fetchall()

        return self._query(read)

    def profiles(self, name_keys: list[str]) -> dict[str, list[dict]]:
        """Latest kept fields on every server for each name."""
        unique = list(dict.fromkeys(name_keys))
        if not unique:
            return {}
        placeholders = ",".join("?" * len(unique))

        def read(conn: sqlite3.Connection) -> dict[str, list[dict]]:
            rows = conn.execute(
                f"""
                SELECT span.server_id, span.name_key, span.first_day, span.last_day,
                       o.job, o.rank, o.nation, o.last_seen_at,
                       l.job AS live_job, l.rank AS live_rank, l.nation AS live_nation,
                       l.online AS live_online, l.seen_at AS live_seen
                FROM (
                  SELECT server_id, name_key, MIN(day) AS first_day, MAX(day) AS last_day
                  FROM observations
                  WHERE name_key IN ({placeholders})
                  GROUP BY server_id, name_key
                ) span
                JOIN observations o
                  ON o.server_id = span.server_id
                 AND o.name_key = span.name_key
                 AND o.day = span.last_day
                LEFT JOIN latest l
                  ON l.server_id = span.server_id AND l.name_key = span.name_key
                """,
                unique,
            ).fetchall()
            grouped: dict[str, list[dict]] = {key: [] for key in unique}
            for row in rows:
                on_latest = row["live_seen"] is not None
                grouped[row["name_key"]].append(
                    {
                        "server_id": row["server_id"],
                        "first_day": row["first_day"],
                        "last_day": row["last_day"],
                        "job": row["live_job"] if on_latest else row["job"],
                        "rank": row["live_rank"] if on_latest else row["rank"],
                        "nation": row["live_nation"] if on_latest else row["nation"],
                        "online": bool(row["live_online"]) if on_latest else False,
                        "seen_at": row["live_seen"] if on_latest else row["last_seen_at"],
                        "on_latest": on_latest,
                    }
                )
            return grouped

        return self._query(read)

    def character(self, name_key: str) -> dict | None:
        def read(conn: sqlite3.Connection) -> dict | None:
            display = conn.execute(
                """
                SELECT display_name FROM observations
                WHERE name_key = ?
                ORDER BY last_seen_at DESC LIMIT 1
                """,
                (name_key,),
            ).fetchone()
            if display is None:
                return None
            servers = []
            rows = conn.execute(
                """
                SELECT server_id,
                       MIN(day) AS first_day,
                       MAX(day) AS last_day,
                       COUNT(*) AS days_listed,
                       SUM(CASE WHEN online_samples > 0 THEN 1 ELSE 0 END) AS days_online
                FROM observations
                WHERE name_key = ?
                GROUP BY server_id
                ORDER BY server_id
                """,
                (name_key,),
            ).fetchall()
            for row in rows:
                latest = conn.execute(
                    """
                    SELECT job, rank, nation, online, seen_at FROM latest
                    WHERE server_id = ? AND name_key = ?
                    """,
                    (row["server_id"], name_key),
                ).fetchone()
                changes = conn.execute(
                    """
                    SELECT observed_at, job, rank, nation FROM changes
                    WHERE server_id = ? AND name_key = ?
                    ORDER BY id
                    """,
                    (row["server_id"], name_key),
                ).fetchall()
                servers.append(
                    {
                        "server_id": row["server_id"],
                        "first_day": row["first_day"],
                        "last_day": row["last_day"],
                        "days_listed": row["days_listed"],
                        "days_online": row["days_online"],
                        "latest": None
                        if latest is None
                        else {
                            "job": latest["job"],
                            "rank": latest["rank"],
                            "nation": latest["nation"],
                            "online": bool(latest["online"]),
                            "seen_at": latest["seen_at"],
                        },
                        "progression": [
                            {
                                "observed_at": change["observed_at"],
                                "job": change["job"],
                                "rank": change["rank"],
                                "nation": change["nation"],
                            }
                            for change in changes
                        ],
                    }
                )
            return {"name": display["display_name"], "servers": servers}

        return self._query(read)

    def column_names(self) -> set[str]:
        def read(conn: sqlite3.Connection) -> set[str]:
            names: set[str] = set()
            tables = conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
            for table in tables:
                for column in conn.execute(f"PRAGMA table_info({table['name']})"):
                    names.add(column["name"])
            return names

        return self._query(read)
