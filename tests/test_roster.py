import json
import tempfile
import threading
import unittest
from http.client import HTTPConnection
from pathlib import Path

from ffxi_directory.db import Database, dedupe
from ffxi_directory.model import Sighting
from ffxi_directory.poller import Poller
from ffxi_directory.readers import ParseError, parse_dawn, parse_gaia, read_eden, read_horizon
from ffxi_directory.web import Site, make_handler

DAWN = """
<table>
  <tr><th>Character</th><th>Job</th><th>Nation</th><th>Rank</th><th>Zone</th></tr>
  <tr>
    <td><span class="dot dot-on"></span><a href="/players/1">Vioolet</a></td>
    <td>PUP150/WAR150 <span class="pill">ML90</span></td>
    <td>Bastok</td>
    <td>10</td>
    <td>Secret Hollow</td>
  </tr>
  <tr>
    <td><span class="dot"></span><a href="/players/2">Alaric</a></td>
    <td>THF1</td>
    <td>San d&#39;Oria</td>
    <td>1</td>
    <td><a href="/zone">Jeuno</a></td>
  </tr>
</table>
"""

GAIA = """
<h3>Players Online (1)</h3>
<table>
  <tr>
    <td><img src="https://gaiaxi.com/images/online.png"><a href="?charname=Aerianas">Aerianas</a></td>
    <td class="hide">Lower Jeuno</td>
    <td>SAM <span>75</span></td>
    <td><img src="https://gaiaxi.com/images/Sandoria.png"><span>10</span></td>
  </tr>
  <tr>
    <td><a href="?charname=Offline">Offline</a> attained level 10.</td>
    <td class="hide">Lower Jeuno</td>
  </tr>
</table>
"""


class ReaderTests(unittest.TestCase):
    def test_dawn_drops_zone_and_marks_online(self):
        rows = parse_dawn(DAWN)
        self.assertEqual(
            [row.as_tuple() for row in rows],
            [
                ("Vioolet", "PUP150/WAR150 ML90", "10", "Bastok", True),
                ("Alaric", "THF1", "1", "San d'Oria", False),
            ],
        )
        blob = " ".join(str(row) for row in rows)
        self.assertNotIn("Secret Hollow", blob)
        self.assertNotIn("Jeuno", blob)

    def test_gaia_keeps_online_rows_only(self):
        rows = parse_gaia(GAIA)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].as_tuple(), ("Aerianas", "SAM 75", "10", "San d'Oria", True))
        self.assertNotIn("Jeuno", str(rows[0]))

    def test_eden_uses_online_count_not_character_total(self):
        calls = []

        def fake(url: str) -> str:
            calls.append(url)
            if url.endswith("/status"):
                return "51\n"
            if "offset=0" in url:
                chars = [
                    {"charname": f"Name{i:02d}", "jobString": "WAR1", "avatar": "secret", "zone": "Jeuno"}
                    for i in range(50)
                ]
                return json.dumps({"total": 99999, "chars": chars})
            if "offset=50" in url:
                return json.dumps(
                    {"total": 99999, "chars": [{"charname": "Lastone", "jobString": "? / ?", "zone": "RuLude"}]}
                )
            raise AssertionError(url)

        rows = read_eden(fake)
        self.assertEqual(len(rows), 51)
        self.assertEqual(rows[-1].name, "Lastone")
        self.assertEqual(rows[-1].job, "?")
        self.assertEqual(len(calls), 3)
        self.assertNotIn("Jeuno", str(rows[0]))

    def test_eden_zero_online_does_not_fetch_characters(self):
        def fake(url: str) -> str:
            if url.endswith("/status"):
                return "0"
            raise AssertionError(url)

        self.assertEqual(read_eden(fake), [])

    def test_horizon_skips_offline_and_extra_fields(self):
        calls = []

        def fake(url: str) -> str:
            calls.append(url)
            if "page=1" in url:
                chars = [
                    {
                        "isOnline": True,
                        "charname": f"Hero{i:02d}",
                        "jobString": "SAM 70 / BLM 35",
                        "rank": "Rank 10",
                        "nation": 1,
                        "lsname": "SecretShell",
                        "seacom_message": "meet me",
                        "avatar": "Hm5c",
                    }
                    for i in range(50)
                ]
                return json.dumps({"total": 51, "chars": chars})
            if "page=2" in url:
                return json.dumps(
                    {
                        "chars": [
                            {
                                "isOnline": False,
                                "charname": "Sleeper",
                                "jobString": "WAR75",
                                "lsname": "SecretShell",
                            },
                            {
                                "isOnline": True,
                                "charname": "Awake",
                                "jobString": "WHM 10",
                                "rank": "Unknown Rank",
                                "nation": 2,
                            },
                        ]
                    }
                )
            raise AssertionError(url)

        rows = read_horizon(fake)
        self.assertEqual(len(rows), 51)
        self.assertEqual(rows[-1].as_tuple(), ("Awake", "WHM 10", None, "Windurst", True))
        self.assertEqual(rows[0].job, "SAM 70/BLM 35")
        self.assertEqual(rows[0].nation, "Bastok")
        self.assertNotIn("Sleeper", [row.name for row in rows])
        blob = " ".join(str(row) for row in rows)
        self.assertNotIn("SecretShell", blob)
        self.assertNotIn("meet me", blob)
        self.assertEqual(len(calls), 2)

    def test_missing_dawn_table_is_an_error(self):
        with self.assertRaises(ParseError):
            parse_dawn("<html><p>down</p></html>")


class StoreTests(unittest.TestCase):
    def test_history_and_schema(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "roster.sqlite")
            self.assertNotIn("zone", db.column_names())
            first = [
                Sighting("Mira", "WAR 10", "1", "Bastok", True),
                Sighting("Mira", "WAR 12", "1", "Bastok", True),
            ]
            self.assertEqual([row.name for row in dedupe(first)], ["Mira"])
            db.record_success("eden", "2026-12-17T21:00:00+00:00", first)
            db.record_success(
                "eden",
                "2026-12-17T21:10:00+00:00",
                [Sighting("Mira", "WAR 12", "2", "Bastok", True)],
            )
            db.record_success(
                "dawn",
                "2026-12-17T21:10:00+00:00",
                [Sighting("Mira", "WAR 12", "2", "Bastok", False)],
            )
            record = db.character("mira")
            self.assertIsNotNone(record)
            eden = next(server for server in record["servers"] if server["server_id"] == "eden")
            self.assertEqual(eden["days_listed"], 1)
            self.assertEqual(eden["days_online"], 1)
            self.assertEqual(len(eden["progression"]), 2)
            self.assertEqual(eden["progression"][-1]["rank"], "2")
            dawn = next(server for server in record["servers"] if server["server_id"] == "dawn")
            self.assertEqual(dawn["days_online"], 0)
            blob = Path(tmp, "roster.sqlite").read_bytes()
            self.assertNotIn(b"Secret Hollow", blob)
            db.close()

    def test_failed_poll_keeps_previous_names(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "roster.sqlite")

            def succeed(_fetch):
                return [Sighting("Mira", "WAR 10", "1", None, True)]

            def fail(_fetch):
                raise ParseError("Dawn player table not found")

            source = type("S", (), {"id": "dawn", "read": staticmethod(succeed)})()
            poller = Poller(db, sources=(source,), interval_s=0)
            poller.run_once()
            source.read = staticmethod(fail)
            poller.run_once()
            self.assertEqual(db.latest_names("dawn")[0]["display_name"], "Mira")
            polls = db.polls_for("dawn")
            self.assertEqual(polls[0]["status"], "error")
            db.close()


class WebTests(unittest.TestCase):
    def test_pages_escape_and_omit_zones(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "roster.sqlite")
            db.record_success(
                "gaia",
                "2026-12-17T21:00:00+00:00",
                [Sighting("Aerianas", "SAM 75", "10", "San d'Oria", True)],
            )
            db.record_success(
                "dawn",
                "2026-12-17T21:05:00+00:00",
                [Sighting("Aerianas", "THF1", "3", "Bastok", False)],
            )
            site = Site(db, poller=None, interval_s=600)
            from http.server import ThreadingHTTPServer

            httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(site))
            thread = threading.Thread(target=httpd.serve_forever, daemon=True)
            thread.start()
            port = httpd.server_address[1]
            try:
                home = _get(port, "/?q=%3Cscript%3E")
                self.assertEqual(home.status, 200)
                self.assertNotIn("<script>", home.body)
                self.assertIn("Gaia", home.body)
                self.assertNotIn("Lower Jeuno", home.body)
                character = _get(port, "/c/Aerianas")
                self.assertIn("Each server", character.body)
                self.assertIn("SAM 75", character.body)
                self.assertIn("THF1", character.body)
                self.assertIn("San d&#x27;Oria", character.body)
                self.assertIn("On roster", character.body)
                self.assertNotIn("zone", character.body.lower())
                found = _get(port, "/?q=Aerianas")
                self.assertIn("SAM 75", found.body)
                self.assertIn("THF1", found.body)
                self.assertIn("Bastok", found.body)
                payload = _get(port, "/api/character?name=Aerianas")
                data = json.loads(payload.body)
                self.assertEqual(set(data["servers"][0]["latest"]), {"job", "rank", "nation", "online", "seen_at"})
                missing = _get(port, "/c/Nobody")
                self.assertEqual(missing.status, 404)
            finally:
                httpd.shutdown()
                httpd.server_close()
                db.close()


def _get(port: int, path: str):
    connection = HTTPConnection("127.0.0.1", port, timeout=5)
    connection.request("GET", path)
    response = connection.getresponse()
    body = response.read().decode("utf-8")
    connection.close()

    class Result:
        def __init__(self, status, body):
            self.status = status
            self.body = body

    return Result(response.status, body)


if __name__ == "__main__":
    unittest.main()
