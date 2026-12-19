"""Run the FFXI roster log.

Reads the public player pages posted by Eden, Gaia, Dawn, and Horizon and
keeps a dated log of name, job, rank, and nation. Zones are not stored.

    python app.py
    python app.py --once
"""

from __future__ import annotations

import argparse
import logging
from http.server import ThreadingHTTPServer
from pathlib import Path

from ffxi_directory.client import PoliteClient
from ffxi_directory.db import Database
from ffxi_directory.poller import Poller
from ffxi_directory.web import Site, make_handler

ROOT = Path(__file__).resolve().parent
DEFAULT_DB = ROOT / "data" / "roster.sqlite"


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Log public FFXI private-server roster pages.")
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--once", action="store_true", help="Poll every server once and exit")
    parser.add_argument("--interval", type=int, default=600, help="Seconds between polls (minimum 60)")
    parser.add_argument("--delay", type=float, default=1.0, help="Seconds between outbound requests (minimum 0.5)")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument(
        "--public",
        action="store_true",
        help="Hide the manual poll button. Use this when the site is on the internet.",
    )
    args = parser.parse_args(argv)
    if args.interval < 60 and not args.once:
        parser.error("interval must be at least 60 seconds")
    if args.delay < 0.5:
        parser.error("delay must be at least 0.5 seconds")
    return args


def main(argv: list[str] | None = None) -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    args = parse_args(argv)
    db = Database(args.db)
    client = PoliteClient(delay_s=args.delay)
    poller = Poller(db, client=client, interval_s=args.interval)
    if args.once:
        poller.run_once()
        db.close()
        return
    poller.start()
    site = Site(db, poller, args.interval, allow_manual_poll=not args.public)
    server = ThreadingHTTPServer((args.host, args.port), make_handler(site))
    logging.getLogger(__name__).info("roster log at http://%s:%s", args.host, args.port)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        poller.stop()
        server.server_close()
        db.close()


if __name__ == "__main__":
    main()
