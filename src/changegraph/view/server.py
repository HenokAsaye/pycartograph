"""Serve the drawing page on this machine.

The page reads the JSON. This server only hands it the page and, when a path
was given, that one file.
"""

from __future__ import annotations

import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

_STATIC = Path(__file__).resolve().parent / "static"
_PAGES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/cytoscape.min.js": ("cytoscape.min.js", "text/javascript; charset=utf-8"),
    "/fonts/familjen-grotesk-400.woff2": ("fonts/familjen-grotesk-400.woff2", "font/woff2"),
    "/fonts/familjen-grotesk-600.woff2": ("fonts/familjen-grotesk-600.woff2", "font/woff2"),
}


class Viewer:
    """The local page, bound to 127.0.0.1."""

    def __init__(self, graph: Path | None = None, *, port: int = 0) -> None:
        self.graph = None if graph is None else graph.resolve()
        self._httpd = ThreadingHTTPServer(("127.0.0.1", port), _handler(self.graph))
        self._thread: threading.Thread | None = None
        host, bound = self._httpd.server_address[:2]
        self.url = f"http://{host}:{bound}/"

    def serve(self, *, open_browser: bool = True) -> None:
        """Serve until the process is interrupted, then close the port."""

        if open_browser:
            webbrowser.open(self.url)
        try:
            self._httpd.serve_forever()
        finally:
            self._httpd.server_close()

    def start(self) -> None:
        """Serve in the background. Tests use this, then :meth:`close`."""

        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()

    def close(self) -> None:
        self._httpd.shutdown()
        self._httpd.server_close()
        if self._thread is not None:
            self._thread.join(timeout=5)


def _handler(graph: Path | None) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            path = urlparse(self.path).path
            if path == "/graph.json":
                if graph is None or not graph.is_file():
                    self.send_error(404)
                    return
                self._send(graph.read_bytes(), "application/json; charset=utf-8")
                return
            page = _PAGES.get(path)
            if page is None:
                self.send_error(404)
                return
            name, content_type = page
            self._send((_STATIC / name).read_bytes(), content_type)

        def _send(self, body: bytes, content_type: str) -> None:
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, _format: str, *_args: object) -> None:
            return

    return Handler
