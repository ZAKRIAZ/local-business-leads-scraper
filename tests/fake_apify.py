"""A tiny stand-in for the Apify API, served on 127.0.0.1 so the tests never touch the network."""

from __future__ import annotations

import json
import threading
import urllib.parse
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable, Dict, List, Optional, Tuple, Union

Response = Tuple[int, Any, Dict[str, str]]
Responder = Union[Response, Callable[["Recorded"], Response]]

ACTOR_PATH = "/v2/actors/flash_scraper~local-business-leads"


@dataclass
class Recorded:
    method: str
    path: str
    query: Dict[str, str]
    headers: Dict[str, str]
    body: Any


def run_object(run_id: str = "run1", status: str = "RUNNING", dataset_id: str = "ds1",
               status_message: Optional[str] = None) -> Dict[str, Any]:
    return {"id": run_id, "status": status, "defaultDatasetId": dataset_id, "statusMessage": status_message}


def dataset_pages(items: List[Dict[str, Any]]) -> Callable[[Recorded], Response]:
    """Serve ``items`` the way the API does: offset/limit paging plus the pagination headers."""

    def respond(request: Recorded) -> Response:
        offset = int(request.query.get("offset", 0))
        limit = int(request.query.get("limit", len(items) or 1))
        page = items[offset:offset + limit]
        headers = {
            "X-Apify-Pagination-Offset": str(offset),
            "X-Apify-Pagination-Limit": str(limit),
            "X-Apify-Pagination-Count": str(len(page)),
            "X-Apify-Pagination-Total": str(len(items)),
            "X-Apify-Pagination-Desc": "false",
        }
        return 200, page, headers

    return respond


class FakeApify:
    def __init__(self) -> None:
        self.requests: List[Recorded] = []
        self._routes: Dict[Tuple[str, str], List[Responder]] = {}
        self._lock = threading.Lock()
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), self._handler_class())
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        self._thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.05},
                                        daemon=True)

    def __enter__(self) -> "FakeApify":
        self._thread.start()
        return self

    def __exit__(self, *exc: Any) -> None:
        self.server.shutdown()
        self.server.server_close()

    def add(self, method: str, path: str, *responses: Responder) -> None:
        """Answer ``method path`` with ``responses`` in order; the last one repeats."""
        self._routes[(method, path)] = list(responses)

    def calls(self, method: str, path: str) -> List[Recorded]:
        return [r for r in self.requests if r.method == method and r.path == path]

    def _respond(self, request: Recorded) -> Response:
        with self._lock:
            self.requests.append(request)
            queue = self._routes.get((request.method, request.path))
            if not queue:
                return 404, {"error": {"type": "record-not-found", "message": "Not found in the fake"}}, {}
            responder = queue.pop(0) if len(queue) > 1 else queue[0]
        return responder(request) if callable(responder) else responder

    def _handler_class(self) -> type:
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def _serve(self) -> None:
                parsed = urllib.parse.urlsplit(self.path)
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(length) if length else b""
                try:
                    body = json.loads(raw) if raw else None
                except ValueError:
                    body = raw
                request = Recorded(
                    method=self.command,
                    path=parsed.path,
                    query=dict(urllib.parse.parse_qsl(parsed.query)),
                    headers={k.lower(): v for k, v in self.headers.items()},
                    body=body,
                )
                status, payload, headers = fake._respond(request)
                data = b"" if payload is None else json.dumps(payload).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                for key, value in headers.items():
                    self.send_header(key, value)
                self.end_headers()
                self.wfile.write(data)

            do_GET = do_POST = _serve

            def log_message(self, *args: Any) -> None:  # keep test output clean
                pass

        return Handler
