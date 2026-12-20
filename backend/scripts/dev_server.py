"""Local HTTP server that runs the real Lambda handler (standard library only).

  python scripts/dev_server.py                       # fixture data, http://localhost:8000
  python scripts/dev_server.py --scenario no_data    # different default scenario
  python scripts/dev_server.py --live                # real grounds + OpenAQ (OPENAQ_API_KEY) + Open-Meteo
  python scripts/dev_server.py --stored              # real grounds, from what scripts/ingest_once.py saved

Then e.g.  curl http://localhost:8000/recommendation?scenario=hard_part

Each request is turned into a function-URL style event and passed to
``clearair.api.handler.lambda_handler``, so what you see locally is what Lambda returns.
CORS is open to ``--cors-origin`` (default *) so the frontend dev server can call it.
"""
from __future__ import annotations

import argparse
import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from clearair.api.handler import lambda_handler  # noqa: E402

DEFAULT_STORE = Path(__file__).resolve().parents[1] / ".data" / "store.json"


def to_event(method: str, raw_url: str, headers: dict) -> dict:
    parts = urlsplit(raw_url)
    query = dict(parse_qsl(parts.query, keep_blank_values=True))
    return {
        "version": "2.0",
        "rawPath": parts.path or "/",
        "rawQueryString": parts.query,
        "queryStringParameters": query or None,
        "headers": {k.lower(): v for k, v in headers.items()},
        "requestContext": {"http": {"method": method, "path": parts.path or "/"}},
    }


class Handler(BaseHTTPRequestHandler):
    server_version = "clearair-dev/0.1"

    def _serve(self) -> None:
        resp = lambda_handler(to_event(self.command, self.path, dict(self.headers)))
        body = resp.get("body", "").encode("utf-8")
        self.send_response(resp["statusCode"])
        for k, v in resp.get("headers", {}).items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    do_GET = do_HEAD = do_OPTIONS = do_POST = do_PUT = do_DELETE = _serve

    def log_message(self, fmt: str, *args) -> None:
        sys.stderr.write(f"{self.address_string()} {fmt % args}\n")


def make_server(port: int) -> ThreadingHTTPServer:
    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--port", type=int, default=8000)
    p.add_argument("--live", action="store_true", help="real grounds and providers instead of fixtures")
    p.add_argument("--stored", nargs="?", const=str(DEFAULT_STORE), metavar="FILE",
                   help=f"serve what ingest_once.py stored (default file: {DEFAULT_STORE})")
    p.add_argument("--scenario", default="hard_part", help="default fixture scenario")
    p.add_argument("--config", help="grounds.json for --live (default: ../config/grounds.json)")
    p.add_argument("--cors-origin", default="*")
    a = p.parse_args()
    if a.live and a.stored:
        p.error("choose --live or --stored, not both")

    os.environ["CLEARAIR_DATA_MODE"] = "live" if a.live else "stored" if a.stored else "fixture"
    if a.stored:
        os.environ["CLEARAIR_STORE_FILE"] = a.stored
        if not Path(a.stored).exists():
            print(f"note: {a.stored} doesn't exist yet; run scripts/ingest_once.py first.", file=sys.stderr)
    os.environ["CLEARAIR_SCENARIO"] = a.scenario
    os.environ["CORS_ALLOW_ORIGIN"] = a.cors_origin
    if a.config:
        os.environ["CLEARAIR_CONFIG"] = a.config
    if a.live and not os.environ.get("OPENAQ_API_KEY"):
        print("warning: OPENAQ_API_KEY not set; measurements will be reported as unavailable.", file=sys.stderr)

    srv = make_server(a.port)
    print(f"Clear Air Window API ({os.environ['CLEARAIR_DATA_MODE']} data) on http://localhost:{a.port}  (Ctrl+C to stop)")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
