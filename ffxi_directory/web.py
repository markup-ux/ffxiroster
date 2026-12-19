"""Local pages for searching the roster log."""

from __future__ import annotations

import json
from html import escape
from urllib.parse import parse_qs, quote, unquote, urlparse

from ffxi_directory.db import Database
from ffxi_directory.fields import accept_name
from ffxi_directory.readers import SOURCES, SOURCES_BY_ID

_CSS = """
:root {
  color-scheme: dark;
  --bg: #16130f;
  --paper: #221e18;
  --ink: #f4ecdc;
  --muted: #b7aa92;
  --line: #3c3428;
  --brass: #e2ac62;
  --green: #9dcc86;
  --warn: #e3b3a2;
}
* { box-sizing: border-box; }
body {
  margin: 0;
  background: var(--bg);
  color: var(--ink);
  font: 16px/1.5 "Segoe UI", sans-serif;
}
a { color: var(--brass); }
a:hover { color: #f0cb90; }
.top {
  display: flex;
  flex-wrap: wrap;
  gap: 12px 24px;
  align-items: center;
  justify-content: space-between;
  padding: 18px 24px;
  border-bottom: 1px solid var(--line);
  background: #1c1813;
}
.brand {
  font-family: Georgia, "Palatino Linotype", serif;
  font-size: 22px;
  color: var(--ink);
  text-decoration: none;
}
.find { display: flex; gap: 8px; flex: 1 1 240px; justify-content: flex-end; }
.find input { width: min(100%, 220px); }
.facts { display: grid; grid-template-columns: 8rem 1fr; gap: 4px 12px; margin: 10px 0 14px; }
.facts div { display: contents; }
dt { color: var(--muted); }
dd { margin: 0; }
input, button {
  font: inherit;
  color: var(--ink);
  background: var(--paper);
  border: 1px solid var(--line);
  border-radius: 6px;
  padding: 8px 10px;
}
button { background: #3a2e1d; cursor: pointer; }
button:hover { border-color: var(--brass); }
main { max-width: 980px; margin: 0 auto; padding: 28px 20px 64px; }
h1, h2, h3 { font-family: Georgia, "Palatino Linotype", serif; font-weight: 600; }
h1 { font-size: 34px; margin: 0 0 8px; }
.lede, .note { color: var(--muted); }
.cards { display: grid; gap: 14px; margin-top: 22px; }
.card, .panel {
  background: var(--paper);
  border: 1px solid var(--line);
  border-radius: 10px;
  padding: 16px 18px;
}
.card h2 { margin: 0 0 4px; font-size: 22px; }
.meta { color: var(--muted); margin: 6px 0; }
.ok { color: var(--green); }
.bad { color: var(--warn); }
table { width: 100%; border-collapse: collapse; }
th, td { text-align: left; padding: 8px 10px; border-bottom: 1px solid var(--line); vertical-align: top; white-space: nowrap; }
th { color: var(--muted); font-weight: 600; font-size: 13px; letter-spacing: 0.04em; text-transform: uppercase; }
.scroll { overflow-x: auto; }
code { font-family: Consolas, "Courier New", monospace; font-size: 13px; word-break: break-all; }
.matches { list-style: none; padding: 0; }
.matches li { padding: 8px 0; border-bottom: 1px solid var(--line); }
.match { margin: 0 0 22px; }
.match h3 { margin: 0 0 8px; font-size: 22px; }
.match { margin: 0 0 22px; }
.match h3 { margin: 0 0 8px; font-size: 22px; }
.sr {
  position: absolute;
  width: 1px;
  height: 1px;
  overflow: hidden;
  clip: rect(0 0 0 0);
}
footer { margin-top: 28px; color: var(--muted); }
"""


def _esc(value: object) -> str:
    return escape("" if value is None else str(value), quote=True)


def _when(iso: str | None) -> str:
    if not iso:
        return "never"
    return iso[:16].replace("T", " ") + " UTC"


def _interval(seconds: int) -> str:
    if seconds % 3600 == 0:
        count = seconds // 3600
        unit = "hour" if count == 1 else "hours"
        return f"{count} {unit}"
    if seconds % 60 == 0:
        count = seconds // 60
        unit = "minute" if count == 1 else "minutes"
        return f"{count} {unit}"
    return f"{seconds} seconds"


def _layout(title: str, body: str, *, query: str = "", refresh: bool = False) -> str:
    refresh_tag = '<meta http-equiv="refresh" content="5">' if refresh else ""
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{_esc(title)}</title>
{refresh_tag}
<style>{_CSS}</style>
</head>
<body>
<header class="top">
  <a class="brand" href="/">FFXI roster log</a>
  <form class="find" action="/" method="get">
    <label class="sr" for="q">Character name</label>
    <input id="q" name="q" value="{_esc(query)}" placeholder="Character name" autocomplete="off">
    <button type="submit">Search</button>
  </form>
</header>
<main>
{body}
</main>
</body>
</html>"""


def _blank(value: str | None) -> str:
    return _esc(value) if value else '<span class="note">—</span>'


def _days(count: object) -> str:
    number = int(count or 0)
    noun = "day" if number == 1 else "days"
    return f"{number} checked {noun}"


_SOURCE_ORDER = {source.id: index for index, source in enumerate(SOURCES)}


def _by_server(entries: list[dict]) -> list[dict]:
    return sorted(entries, key=lambda entry: _SOURCE_ORDER.get(entry["server_id"], 99))


def _status_text(server_id: str, *, online: bool, on_latest: bool) -> str:
    source = SOURCES_BY_ID.get(server_id)
    if not on_latest:
        return "Not on the latest poll"
    if online:
        return "Online"
    if source is not None and source.kind == "roster":
        return "On roster"
    return "On online list"


def _server_name(server_id: str) -> str:
    source = SOURCES_BY_ID.get(server_id)
    return source.name if source else server_id


def _info_table(rows: list[dict]) -> str:
    body = []
    for row in _by_server(rows):
        body.append(
            "<tr>"
            f"<td>{_esc(_server_name(row['server_id']))}</td>"
            f"<td>{_blank(row.get('job'))}</td>"
            f"<td>{_blank(row.get('rank'))}</td>"
            f"<td>{_blank(row.get('nation'))}</td>"
            f"<td>{_esc(row['status'])}</td>"
            f"<td>{_esc(row['seen'])}</td>"
            "</tr>"
        )
    if not body:
        return "<p>No server has posted this name.</p>"
    return (
        '<div class="scroll"><table><thead><tr>'
        "<th>Server</th><th>Job</th><th>Rank</th><th>Nation</th><th>Status</th><th>Seen</th>"
        f"</tr></thead><tbody>{''.join(body)}</tbody></table></div>"
    )


def _rows_from_record(servers: list[dict]) -> list[dict]:
    rows = []
    for entry in servers:
        latest = entry["latest"]
        on_latest = latest is not None
        source_fields = latest or (entry["progression"][-1] if entry["progression"] else {})
        rows.append(
            {
                "server_id": entry["server_id"],
                "job": source_fields.get("job"),
                "rank": source_fields.get("rank"),
                "nation": source_fields.get("nation"),
                "status": _status_text(
                    entry["server_id"],
                    online=bool(latest["online"]) if latest else False,
                    on_latest=on_latest,
                ),
                "seen": _when(latest["seen_at"]) if latest else entry["last_day"],
            }
        )
    return rows


def _rows_from_profiles(profiles: list[dict]) -> list[dict]:
    return [
        {
            "server_id": profile["server_id"],
            "job": profile["job"],
            "rank": profile["rank"],
            "nation": profile["nation"],
            "status": _status_text(
                profile["server_id"],
                online=profile["online"],
                on_latest=profile["on_latest"],
            ),
            "seen": _when(profile["seen_at"]) if profile["seen_at"] else profile["last_day"],
        }
        for profile in profiles
    ]


class Site:
    def __init__(self, db: Database, poller, interval_s: int, allow_manual_poll: bool = True) -> None:
        self.db = db
        self.poller = poller
        self.interval_s = interval_s
        self.allow_manual_poll = allow_manual_poll

    def home(self, query: str) -> tuple[int, str]:
        polls = self.db.latest_polls()
        refreshing = not polls and self.poller is not None
        intro = f"""
        <h1>Roster log</h1>
        <p class="lede">Names published by Eden, Gaia, Dawn, and Horizon. Each poll keeps the name, job, rank, and nation those pages show, with the time. Zones are not kept. A row means the website displayed that name. It does not show who controls the character.</p>
        <p class="note">Polls run every {_esc(_interval(self.interval_s))}.</p>
        """
        if self.poller is not None and self.allow_manual_poll:
            label = "Polling now" if self.poller.running else "Poll now"
            intro += f'<form action="/poll" method="post"><button type="submit">{label}</button></form>'
        cards = ['<div class="cards">']
        for source in SOURCES:
            poll = polls.get(source.id)
            if poll is None:
                status = '<p class="meta">No poll yet.</p>'
            elif poll["status"] == "ok":
                if source.kind == "roster":
                    count = f'{poll["observed"]} listed, {poll["online"]} online'
                else:
                    count = f'{poll["online"]} online'
                status = (
                    f'<p class="meta"><span class="ok">Polled {_esc(_when(poll["fetched_at"]))}</span>'
                    f" · {_esc(count)}</p>"
                    f'<p class="meta">Digest <code>{_esc(poll["digest"])}</code></p>'
                )
            else:
                status = (
                    f'<p class="meta"><span class="bad">Failed {_esc(_when(poll["fetched_at"]))}</span></p>'
                    f'<p class="meta">{_esc(poll["error"])}</p>'
                )
            cards.append(
                f"""
                <article class="card">
                  <h2>{_esc(source.name)}</h2>
                  <p class="note">{_esc(source.note)}</p>
                  {status}
                  <p><a href="/server/{_esc(source.id)}">Latest names</a>
                     · <a href="{_esc(source.list_url)}">Their page</a></p>
                </article>
                """
            )
        cards.append("</div>")
        results = ""
        if query:
            results = self._search_block(query)
        page = _layout(
            "FFXI roster log",
            intro + results + "".join(cards),
            query=query,
            refresh=refreshing,
        )
        return 200, page

    def _search_block(self, query: str) -> str:
        key = query.casefold()
        if len(key) < 2:
            return '<h2>Search</h2><p>Type at least two letters.</p>'
        if accept_name(query) is None and not key.isalnum():
            return "<h2>Search</h2><p>Search by a character name.</p>"
        matches = self.db.search(key)
        if not matches:
            return f"<h2>Search</h2><p>No sightings for {_esc(query)} yet.</p>"
        profiles = self.db.profiles([match["name_key"] for match in matches])
        blocks = []
        for match in matches:
            href = "/c/" + quote(match["display_name"])
            rows = _rows_from_profiles(profiles.get(match["name_key"], []))
            blocks.append(
                f'<article class="match"><h3><a href="{href}">{_esc(match["display_name"])}</a></h3>'
                f"{_info_table(rows)}</article>"
            )
        return f"<h2>Search</h2>{''.join(blocks)}"

    def character(self, name: str) -> tuple[int, str]:
        accepted = accept_name(name)
        if accepted is None:
            return 400, _layout("Name", "<h1>That name cannot be looked up.</h1>")
        record = self.db.character(accepted.casefold())
        if record is None:
            body = (
                f"<h1>{_esc(accepted)}</h1>"
                "<p>No sightings yet. History starts when a poll sees the name on a public page.</p>"
            )
            return 404, _layout(accepted, body)
        blocks = [
            f"<h1>{_esc(record['name'])}</h1>",
            "<p class=\"lede\">History starts when this log first polled the site, not when the character was created. "
            "A sighting is the public page displaying the name. The table is that record from every server.</p>",
            "<h2>Each server</h2>",
            _info_table(_rows_from_record(record["servers"])),
        ]
        for entry in record["servers"]:
            source = SOURCES_BY_ID.get(entry["server_id"])
            title = source.name if source else entry["server_id"]
            if source is not None and source.kind == "roster":
                presence = (
                    f"On the public roster {_days(entry['days_listed'])}. "
                    f"Marked online on {int(entry['days_online'] or 0)} of those days."
                )
            else:
                presence = f"Seen on the public online list {_days(entry['days_online'])}."
            latest = entry["latest"]
            if latest is None:
                current = "<p>Not on the latest poll.</p>"
            else:
                if latest["online"]:
                    state = "Marked online."
                elif source is not None and source.kind == "roster":
                    state = "On the roster, not marked online."
                else:
                    state = "On the online list."
                current = (
                    '<dl class="facts">'
                    f"<div><dt>Latest poll</dt><dd>{_esc(_when(latest['seen_at']))}</dd></div>"
                    f"<div><dt>Job</dt><dd>{_blank(latest['job'])}</dd></div>"
                    f"<div><dt>Rank</dt><dd>{_blank(latest['rank'])}</dd></div>"
                    f"<div><dt>Nation</dt><dd>{_blank(latest['nation'])}</dd></div>"
                    f"<div><dt>Status</dt><dd>{_esc(state)}</dd></div>"
                    "</dl>"
                )
            profile = ""
            if source is not None:
                profile = f'<p><a href="{_esc(source.profile_url(record["name"]))}">Open { _esc(title) }’s page for this name</a></p>'
            rows = []
            for change in entry["progression"]:
                rows.append(
                    "<tr>"
                    f"<td>{_esc(_when(change['observed_at']))}</td>"
                    f"<td>{_blank(change['job'])}</td>"
                    f"<td>{_blank(change['rank'])}</td>"
                    f"<td>{_blank(change['nation'])}</td>"
                    "</tr>"
                )
            table = (
                '<div class="scroll"><table><thead><tr>'
                "<th>Recorded</th><th>Job</th><th>Rank</th><th>Nation</th>"
                f"</tr></thead><tbody>{''.join(rows)}</tbody></table></div>"
            )
            blocks.append(
                f"""
                <section class="panel">
                  <h2>{_esc(title)}</h2>
                  <p>First recorded { _esc(entry['first_day']) }. Last recorded { _esc(entry['last_day']) }. { _esc(presence) }</p>
                  {current}
                  {profile}
                  <h3>What the page showed</h3>
                  {table}
                </section>
                """
            )
        api = "/api/character?name=" + quote(record["name"])
        blocks.append(f'<p class="note"><a href="{api}">JSON for this name</a></p>')
        return 200, _layout(record["name"], "".join(blocks))

    def server(self, server_id: str) -> tuple[int, str]:
        source = SOURCES_BY_ID.get(server_id)
        if source is None:
            return 404, _layout("Unknown server", "<h1>Unknown server.</h1>")
        names = self.db.latest_names(server_id)
        polls = self.db.polls_for(server_id)
        poll_rows = []
        for poll in polls:
            if poll["status"] == "ok":
                detail = f'{poll["observed"]} names, digest {_esc(poll["digest"][:12])}'
            else:
                detail = _esc(poll["error"])
            poll_rows.append(
                f"<li>{_esc(_when(poll['fetched_at']))} · {_esc(poll['status'])} · {detail}</li>"
            )
        body_rows = []
        show_online = source.kind == "roster"
        for row in names:
            online_cell = f"<td>{'yes' if row['online'] else 'no'}</td>" if show_online else ""
            href = "/c/" + quote(row["display_name"])
            body_rows.append(
                "<tr>"
                f'<td data-name="{_esc(row["display_name"].casefold())}"><a href="{href}">{_esc(row["display_name"])}</a></td>'
                f"<td>{_blank(row['job'])}</td>"
                f"<td>{_blank(row['rank'])}</td>"
                f"<td>{_blank(row['nation'])}</td>"
                f"{online_cell}"
                "</tr>"
            )
        online_head = "<th>Online</th>" if show_online else ""
        page = _layout(
            source.name,
            f"""
            <h1>{_esc(source.name)}</h1>
            <p class="lede">{_esc(source.note)}</p>
            <p><a href="{_esc(source.list_url)}">Public list</a></p>
            <h2>Recent polls</h2>
            <ul class="matches">{''.join(poll_rows) or '<li>No polls yet.</li>'}</ul>
            <h2>Latest poll · {_esc(str(len(names)))} names</h2>
            <p><label>Filter <input id="filter" placeholder="Name"></label></p>
            <div class="scroll"><table>
              <thead><tr><th>Name</th><th>Job</th><th>Rank</th><th>Nation</th>{online_head}</tr></thead>
              <tbody id="names">{''.join(body_rows)}</tbody>
            </table></div>
            <script>
            const box = document.getElementById("filter");
            box.addEventListener("input", () => {{
              const q = box.value.toLowerCase();
              document.querySelectorAll("#names tr").forEach((row) => {{
                const name = row.querySelector("[data-name]")?.dataset.name || "";
                row.hidden = q.length > 0 && !name.includes(q);
              }});
            }});
            </script>
            """,
        )
        return 200, page

    def character_json(self, name: str) -> tuple[int, bytes, str]:
        accepted = accept_name(name)
        if accepted is None:
            return 400, b'{"error":"invalid name"}', "application/json; charset=utf-8"
        record = self.db.character(accepted.casefold())
        if record is None:
            return 404, b'{"error":"no sightings"}', "application/json; charset=utf-8"
        payload = json.dumps(record, ensure_ascii=False).encode("utf-8")
        return 200, payload, "application/json; charset=utf-8"


def make_handler(site: Site):
    from http.server import BaseHTTPRequestHandler

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            path = parsed.path
            query = parse_qs(parsed.query)
            if path == "/":
                status, page = site.home((query.get("q") or [""])[0].strip())
                self._html(status, page)
                return
            if path.startswith("/c/"):
                status, page = site.character(unquote(path[3:]))
                self._html(status, page)
                return
            if path.startswith("/server/"):
                status, page = site.server(unquote(path[len("/server/") :]))
                self._html(status, page)
                return
            if path == "/api/character":
                status, payload, content_type = site.character_json((query.get("name") or [""])[0])
                self._bytes(status, payload, content_type)
                return
            self._html(404, _layout("Not found", "<h1>Not found.</h1>"))

        def do_POST(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            if parsed.path != "/poll" or site.poller is None or not site.allow_manual_poll:
                self._html(404, _layout("Not found", "<h1>Not found.</h1>"))
                return
            site.poller.trigger()
            self.send_response(303)
            self.send_header("Location", "/")
            self.send_header("Content-Length", "0")
            self.end_headers()

        def _html(self, status: int, page: str) -> None:
            body = page.encode("utf-8")
            self._bytes(status, body, "text/html; charset=utf-8")

        def _bytes(self, status: int, payload: bytes, content_type: str) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, fmt: str, *args) -> None:
            return

    return Handler
