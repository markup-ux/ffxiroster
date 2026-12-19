"""Poll each public list on a slow timer."""

from __future__ import annotations

import logging
import threading
from datetime import datetime, timezone

from ffxi_directory.client import FetchError, PoliteClient
from ffxi_directory.db import Database
from ffxi_directory.readers import SOURCES, ParseError, Source

log = logging.getLogger(__name__)


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Poller:
    def __init__(
        self,
        db: Database,
        client: PoliteClient | None = None,
        sources: tuple[Source, ...] = SOURCES,
        interval_s: int = 600,
    ) -> None:
        self.db = db
        self.client = client or PoliteClient()
        self.sources = sources
        self.interval_s = interval_s
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._state_lock = threading.Lock()
        self._running = False
        self._force = False
        self._thread: threading.Thread | None = None

    @property
    def running(self) -> bool:
        with self._state_lock:
            return self._running

    def trigger(self) -> None:
        with self._state_lock:
            self._force = True
        self._wake.set()

    def start(self) -> None:
        self._thread = threading.Thread(target=self.loop, name="roster-poller", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()
        if self._thread is not None:
            self._thread.join(timeout=5)

    def loop(self) -> None:
        while not self._stop.is_set():
            self.run_once()
            if self._stop.is_set():
                return
            self._wake.wait(self.seconds_until_due())
            self._wake.clear()

    def seconds_until_due(self) -> float:
        polls = self.db.latest_polls()
        now = datetime.now(timezone.utc)
        remaining: list[float] = []
        for source in self.sources:
            poll = polls.get(source.id)
            if poll is None:
                return 0
            fetched = datetime.fromisoformat(poll["fetched_at"])
            elapsed = (now - fetched).total_seconds()
            remaining.append(max(0.0, self.interval_s - elapsed))
        return min(remaining) if remaining else 0

    def run_once(self) -> None:
        with self._state_lock:
            force = self._force
            self._force = False
            self._running = True
        try:
            for source in self.sources:
                if self._stop.is_set():
                    return
                if not force and self._is_fresh(source.id):
                    log.info("%s skipped; last poll is still fresh", source.id)
                    continue
                self._poll_one(source)
        finally:
            with self._state_lock:
                self._running = False

    def _is_fresh(self, server_id: str) -> bool:
        poll = self.db.latest_polls().get(server_id)
        if poll is None or poll["status"] != "ok":
            return False
        fetched = datetime.fromisoformat(poll["fetched_at"])
        age = (datetime.now(timezone.utc) - fetched).total_seconds()
        return age < self.interval_s

    def _poll_one(self, source: Source) -> None:
        fetched_at = utc_now()
        try:
            sightings = source.read(self.client)
        except (ParseError, FetchError) as exc:
            message = f"{type(exc).__name__}: {exc}"[:240]
            self.db.record_failure(source.id, fetched_at, message)
            log.warning("%s poll failed: %s", source.id, message)
            return
        except Exception:
            log.exception("%s poll failed", source.id)
            self.db.record_failure(source.id, fetched_at, "unexpected failure")
            return
        digest = self.db.record_success(source.id, fetched_at, sightings)
        online = sum(1 for sighting in sightings if sighting.online)
        log.info(
            "%s ok observed=%s online=%s digest=%s",
            source.id,
            len(sightings),
            online,
            digest[:12],
        )
