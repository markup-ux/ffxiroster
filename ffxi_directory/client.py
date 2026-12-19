"""Polite HTTP client for the public roster pages."""

from __future__ import annotations

import time
import urllib.error
import urllib.request

USER_AGENT = "FFXIDirectory/0.1 (public roster watcher)"
MAX_BYTES = 5_000_000


class FetchError(Exception):
    """A public list could not be downloaded."""


class PoliteClient:
    def __init__(self, delay_s: float = 1.0) -> None:
        self.delay_s = delay_s
        self._next = 0.0

    def __call__(self, url: str) -> str:
        now = time.monotonic()
        if now < self._next:
            time.sleep(self._next - now)
        request = urllib.request.Request(
            url,
            headers={
                "User-Agent": USER_AGENT,
                "Accept": "text/html,application/json;q=0.9,*/*;q=0.1",
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                raw = _read_limited(response)
        except urllib.error.HTTPError as exc:
            raise FetchError(f"HTTP {exc.code}") from exc
        except urllib.error.URLError as exc:
            raise FetchError("request failed") from exc
        finally:
            self._next = time.monotonic() + self.delay_s
        try:
            return raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise FetchError("response was not utf-8") from exc


def _read_limited(response) -> bytes:
    chunks: list[bytes] = []
    total = 0
    while True:
        block = response.read(65536)
        if not block:
            break
        total += len(block)
        if total > MAX_BYTES:
            raise FetchError("response exceeded 5MB")
        chunks.append(block)
    return b"".join(chunks)
