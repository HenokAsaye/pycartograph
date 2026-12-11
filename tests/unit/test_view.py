"""The drawing page reads graph JSON. It does not run the pipeline."""

import ast
import json
import urllib.error
import urllib.request
from pathlib import Path

from typer.testing import CliRunner

from pycartograph.cli import app
from pycartograph.view.server import Viewer, safe_source, static_bytes

runner = CliRunner()


def test_the_viewer_does_not_import_the_pipeline() -> None:
    blocked = (
        "pycartograph.repository",
        "pycartograph.parsing",
        "pycartograph.symbols",
        "pycartograph.integrations",
        "pycartograph.project",
        "pycartograph.analysis",
        "pycartograph.graph",
    )
    root = Path("src/pycartograph/view")
    imported: list[str] = []
    for path in root.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module:
                imported.append(node.module)
            if isinstance(node, ast.Import):
                imported.extend(alias.name for alias in node.names)

    assert not any(name.startswith(blocked) for name in imported)


def test_static_bytes_reads_every_served_asset_through_importlib_resources() -> None:
    on_disk = Path("src/pycartograph/view/static")
    names = (
        "index.html",
        "app.js",
        "fonts/familjen-grotesk-400.woff2",
        "fonts/familjen-grotesk-600.woff2",
    )
    for name in names:
        assert static_bytes(name) == (on_disk / name).read_bytes()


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


def test_view_refuses_a_missing_root(tmp_path: Path) -> None:
    graph = tmp_path / "graph.json"
    graph.write_text('{"version": 1, "nodes": [], "edges": []}\n', encoding="utf-8")
    result = runner.invoke(app, ["view", str(graph), "--root", str(tmp_path / "nope")])

    assert result.exit_code == 1
    assert "No folder" in result.stderr


def test_capabilities_reports_whether_source_is_served(tmp_path: Path) -> None:
    with_root = Viewer(port=0, root=tmp_path)
    with_root.start()
    try:
        enabled = json.loads(_get(with_root.url + "capabilities.json").read())
    finally:
        with_root.close()
    without_root = Viewer(port=0)
    without_root.start()
    try:
        disabled = json.loads(_get(without_root.url + "capabilities.json").read())
    finally:
        without_root.close()

    assert enabled == {"source": True, "repository": tmp_path.name}
    assert disabled == {"source": False, "repository": ""}


def test_source_serves_a_file_under_the_root(tmp_path: Path) -> None:
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "mod.py").write_text("def run():\n    return 1\n", encoding="utf-8")
    viewer = Viewer(port=0, root=tmp_path)
    viewer.start()
    try:
        served = json.loads(_get(viewer.url + "source?path=pkg/mod.py").read())
    finally:
        viewer.close()

    assert served["path"] == "pkg/mod.py"
    assert "def run()" in served["text"]


def test_source_refuses_paths_outside_the_root(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    (root / "mod.py").write_text("x = 1\n", encoding="utf-8")
    (tmp_path / "secret.txt").write_text("secret\n", encoding="utf-8")
    viewer = Viewer(port=0, root=root)
    viewer.start()
    try:
        escape = _status(viewer.url + "source?path=../secret.txt")
        absolute = _status(viewer.url + "source?path=/etc/passwd")
        missing = _status(viewer.url + "source?path=gone.py")
        empty = _status(viewer.url + "source?path=")
    finally:
        viewer.close()

    assert escape == 404
    assert absolute == 404
    assert missing == 404
    assert empty == 404


def test_source_route_is_closed_without_a_root(tmp_path: Path) -> None:
    (tmp_path / "mod.py").write_text("x = 1\n", encoding="utf-8")
    viewer = Viewer(port=0)
    viewer.start()
    try:
        status = _status(viewer.url + "source?path=mod.py")
    finally:
        viewer.close()

    assert status == 404


def test_safe_source_allows_and_denies(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    (root / "inner").mkdir(parents=True)
    wanted = root / "inner" / "mod.py"
    wanted.write_text("x = 1\n", encoding="utf-8")
    (tmp_path / "secret.txt").write_text("secret\n", encoding="utf-8")

    assert safe_source(root, "inner/mod.py") == wanted.resolve()
    assert safe_source(root, "../secret.txt") is None
    assert safe_source(root, "/etc/passwd") is None
    assert safe_source(root, "inner") is None
    assert safe_source(root, "") is None
    assert safe_source(None, "inner/mod.py") is None


def test_safe_source_refuses_a_symlink_escape(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    outside = tmp_path / "outside.py"
    outside.write_text("secret = 1\n", encoding="utf-8")
    link = root / "link.py"
    try:
        link.symlink_to(outside)
    except (OSError, NotImplementedError):
        return

    assert safe_source(root, "link.py") is None
