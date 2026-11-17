"""The drawing page reads graph JSON. It does not run the pipeline."""

import ast
import json
import urllib.error
import urllib.request
from pathlib import Path

from typer.testing import CliRunner

from changegraph.cli import app
from changegraph.view.server import Viewer

runner = CliRunner()


def test_the_viewer_does_not_import_the_pipeline() -> None:
    blocked = (
        "changegraph.repository",
        "changegraph.parsing",
        "changegraph.symbols",
        "changegraph.integrations",
        "changegraph.project",
        "changegraph.analysis",
        "changegraph.graph",
    )
    root = Path("src/changegraph/view")
    imported: list[str] = []
    for path in root.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module:
                imported.append(node.module)
            if isinstance(node, ast.Import):
                imported.extend(alias.name for alias in node.names)

    assert not any(name.startswith(blocked) for name in imported)


def test_view_serves_the_page_and_only_the_given_file(tmp_path: Path) -> None:
    graph = tmp_path / "graph.json"
    graph.write_text('{"version": 1, "nodes": [], "edges": []}\n', encoding="utf-8")
    viewer = Viewer(graph, port=0)
    viewer.start()
    try:
        page = _get(viewer.url)
        script = _get(viewer.url + "app.js")
        served = _get(viewer.url + "graph.json")
        font = _get(viewer.url + "fonts/familjen-grotesk-400.woff2")
        hidden = _status(viewer.url + "server.py")
    finally:
        viewer.close()

    assert page.status == 200
    html = page.read().decode()
    assert "Program graph" in html
    assert "Search" in html
    assert "Neighborhood" in html
    assert "Familjen Grotesk" in html
    assert font.status == 200
    assert 'name="kind"' in html
    assert 'name="state"' in html
    assert script.status == 200
    body = script.read()
    assert b"CONTAINS" in body
    assert b"CALLS" in body
    assert b"candidate" in body
    assert b"unresolved" in body
    assert b"qualified_name" in body
    assert b"pull_request" in body
    assert b"changed" in body
    assert b"direct" in body
    assert b"transitive" in body
    assert b"uncertain" in body
    assert b"Callers" in body
    assert json.loads(served.read())["version"] == 1
    assert hidden == 404


def test_view_without_a_file_has_no_graph_route() -> None:
    viewer = Viewer(port=0)
    viewer.start()
    try:
        status = _status(viewer.url + "graph.json")
    finally:
        viewer.close()

    assert status == 404


def _get(url: str):
    return urllib.request.urlopen(url)


def _status(url: str) -> int:
    try:
        with urllib.request.urlopen(url) as response:
            return response.status
    except urllib.error.HTTPError as exc:
        return exc.code


def test_view_help_names_the_page() -> None:
    result = runner.invoke(app, ["view", "--help"])

    assert result.exit_code == 0
    assert "version 1" in result.stdout.lower()


def test_view_refuses_a_missing_file(tmp_path: Path) -> None:
    result = runner.invoke(app, ["view", str(tmp_path / "missing.json")])

    assert result.exit_code == 1
    assert "No graph file" in result.stderr
