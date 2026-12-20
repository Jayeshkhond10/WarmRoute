"""Local HTTP development server that executes the exact AWS Lambda api_router handler."""

from __future__ import annotations

import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

SRC_DIR = Path(__file__).resolve().parent / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

# Explicit defaults for local DEMO execution (never used in production SAM stack)
os.environ.setdefault("APP_MODE", "DEMO")
os.environ.setdefault("DB_BACKEND", "memory")
os.environ.setdefault("AUTH_MODE", "demo")
os.environ.setdefault("DEMO_MODE", "true")
os.environ.setdefault("SEED_DEMO_DATA", "true")

from handlers.api_router import handler as lambda_handler  # noqa: E402


class LocalLambdaRequestHandler(BaseHTTPRequestHandler):
    def _dispatch(self) -> None:
        parsed = urlparse(self.path)
        content_len = int(self.headers.get("Content-Length", "0") or "0")
        body = self.rfile.read(content_len).decode("utf-8") if content_len > 0 else ""
        query_params = {k: v[0] for k, v in parse_qs(parsed.query).items() if v}

        event = {
            "requestContext": {
                "http": {
                    "method": self.command,
                    "path": parsed.path,
                }
            },
            "rawPath": parsed.path,
            "headers": {k: v for k, v in self.headers.items()},
            "queryStringParameters": query_params,
            "body": body,
            "isBase64Encoded": False,
        }

        resp = lambda_handler(event, None)
        status_code = int(resp.get("statusCode", 500))
        headers = resp.get("headers") or {}
        payload = (resp.get("body") or "").encode("utf-8")

        self.send_response(status_code)
        for k, v in headers.items():
            self.send_header(k, str(v))
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        if payload:
            self.wfile.write(payload)

    def do_GET(self) -> None:
        self._dispatch()

    def do_POST(self) -> None:
        self._dispatch()

    def do_PUT(self) -> None:
        self._dispatch()

    def do_PATCH(self) -> None:
        self._dispatch()

    def do_DELETE(self) -> None:
        self._dispatch()

    def do_OPTIONS(self) -> None:
        self._dispatch()

    def log_message(self, format: str, *args) -> None:  # noqa: A002
        print(f"[WarmRoute API] {self.address_string()} - {format % args}")


def main() -> None:
    host = os.getenv("LOCAL_API_HOST", "127.0.0.1")
    port = int(os.getenv("LOCAL_API_PORT", "8000"))
    server = ThreadingHTTPServer((host, port), LocalLambdaRequestHandler)
    print(f"WarmRoute local Lambda API running at http://{host}:{port} (DEMO_MODE=true, DB_BACKEND={os.getenv('DB_BACKEND')})")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down WarmRoute local API server.")
        server.server_close()


if __name__ == "__main__":
    main()
