"""Serve the drawing page on this machine.

The page reads the JSON. This server hands it the page, the graph file when a
path was given, and - only when a repository root was given - the text of a
single source file under that root. Nothing outside the root is ever served.
"""

from __future__ import annotations

import json
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files
from pathlib import Path
from urllib.parse import parse_qs, urlparse

_PAGES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/fonts/familjen-grotesk-400.woff2": ("fonts/familjen-grotesk-400.woff2", "font/woff2"),
    "/fonts/familjen-grotesk-600.woff2": ("fonts/familjen-grotesk-600.woff2", "font/woff2"),
}


class Viewer:
    """The local page, bound to 127.0.0.1."""

    def __init__(
        self, graph: Path | None = None, *, port: int = 0, root: Path | None = None
    ) -> None:
        self.graph = None if graph is None else graph.resolve()
        self.root = None if root is None else root.resolve()
        self._httpd = ThreadingHTTPServer(("127.0.0.1", port), _handler(self.graph, self.root))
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


def static_bytes(name: str) -> bytes:
    """Return the content of a static asset, such as ``"fonts/x.woff2"``.

    Reads through :mod:`importlib.resources` rather than a ``__file__``-based
    path, so this works the same way whether the package sits unpacked on
    disk, inside a zip, or under another loader.
    """

    resource = files("pycartograph.view").joinpath("static", *name.split("/"))
    return resource.read_bytes()


def safe_source(root: Path | None, relative: str) -> Path | None:
    """Return the file ``relative`` names under ``root``, or ``None``.

    ``None`` means the request must be refused: no root was configured, the
    path is empty or absolute, it escapes the root with ``..`` or a symlink,
    or it does not name a readable regular file. Nothing outside ``root`` is
    ever returned.
    """

    if root is None or not relative:
        return None
    if Path(relative).is_absolute():
        return None
    candidate = (root / relative).resolve()
    if not candidate.is_relative_to(root):
        return None
    if not candidate.is_file():
        return None
    return candidate


def _handler(graph: Path | None, root: Path | None) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path
            if path == "/graph.json":
                if graph is None or not graph.is_file():
                    self.send_error(404)
                    return
                self._send(graph.read_bytes(), "application/json; charset=utf-8")
                return
            if path == "/capabilities.json":
                body = json.dumps(
                    {
                        "source": root is not None,
                        "repository": root.name if root is not None else "",
                    }
                ).encode("utf-8")
                self._send(body, "application/json; charset=utf-8")
                return
            if path == "/source":
                self._send_source(parse_qs(parsed.query).get("path", [""])[0])
                return
            page = _PAGES.get(path)
            if page is None:
                self.send_error(404)
                return
            name, content_type = page
            self._send(static_bytes(name), content_type)

        def _send_source(self, relative: str) -> None:
            found = safe_source(root, relative)
            if found is None:
                self.send_error(404)
                return
            try:
                text = found.read_text(encoding="utf-8", errors="replace")
            except OSError:
                self.send_error(404)
                return
            body = json.dumps({"path": relative, "text": text}).encode("utf-8")
            self._send(body, "application/json; charset=utf-8")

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
