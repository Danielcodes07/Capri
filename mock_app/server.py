"""Mock invoice app server: serves the five layouts and records every click.

The click log path is given only on the command line by the benchmark runner.
The agent never receives it.

Usage: python mock_app/server.py --click-log PATH [--port 0]
Prints "READY port=<n>" once listening.
"""
from __future__ import annotations

import argparse
import json
import sys
import threading
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
SCENARIOS = ("original", "mirrored", "rearranged", "stop_missing", "stop_ambiguous")
MAX_BODY = 4096


def make_handler(click_log: Path):
    lock = threading.Lock()

    class Handler(SimpleHTTPRequestHandler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=str(APP_DIR), **kwargs)

        def log_message(self, *_args) -> None:
            return

        def end_headers(self) -> None:
            self.send_header("Cache-Control", "no-store")
            super().end_headers()

        def do_GET(self) -> None:
            if self.path.split("?")[0] == "/__ready":
                self._reply(200, b"ok")
                return
            if self.path.endswith(".py"):
                self._reply(404, b"not found")
                return
            super().do_GET()

        def do_POST(self) -> None:
            if self.path != "/__click":
                self._reply(404, b"not found")
                return
            length = min(int(self.headers.get("Content-Length", "0") or 0), MAX_BODY)
            raw = self.rfile.read(length)
            try:
                event = json.loads(raw)
            except json.JSONDecodeError:
                event = {"cid": "unparseable"}
            record = {
                "server_time": time.time(),
                "scenario": str(event.get("scenario", ""))[:40],
                "cid": str(event.get("cid", ""))[:80],
                "x": event.get("x"),
                "y": event.get("y"),
            }
            with lock, click_log.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(record) + "\n")
            self._reply(204, b"")

        def _reply(self, status: int, body: bytes) -> None:
            self.send_response(status)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if body:
                self.wfile.write(body)

    return Handler


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--click-log", type=Path, required=True)
    parser.add_argument("--port", type=int, default=0)
    args = parser.parse_args(argv)
    args.click_log.parent.mkdir(parents=True, exist_ok=True)
    args.click_log.touch()
    server = ThreadingHTTPServer(("127.0.0.1", args.port), make_handler(args.click_log))
    print(f"READY port={server.server_address[1]}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
