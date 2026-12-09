"""The interactive session is a full-screen catalog, editor, and results table."""

import asyncio
import json
import subprocess
import urllib.request
from pathlib import Path

from textual.widgets import DataTable, Tree

from pycartograph.tui import _SPLASH_ART, PyCartographApp, SplashScreen, paint


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", repo, *args], check=True, capture_output=True, text=True)


def _repository(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init")
    _git(repo, "config", "user.email", "henokasaye77@gmail.com")
    _git(repo, "config", "user.name", "HenokAsaye")
    auth = repo / "src" / "auth.py"
    auth.parent.mkdir()
    auth.write_text("def validate_token(token):\n    return len(token)\n", encoding="utf-8")
    api = repo / "src" / "api.py"
    api.write_text(
        "from src.auth import validate_token\n"
        "\n"
        "def handle_request(token):\n"
        "    return validate_token(token)\n",
        encoding="utf-8",
    )
    _git(repo, "add", "src/auth.py", "src/api.py")
    _git(repo, "commit", "-m", "add api")
    auth.write_text("def validate_token(token):\n    return len(token.strip())\n", encoding="utf-8")
    _git(repo, "add", "src/auth.py")
    _git(repo, "commit", "-m", "edit validate")
    return repo


async def _settle(pilot) -> None:
    # Wait for the task to finish and for the results panel to be interactive
    # again. `_end` clears `busy` and the panel's `loading` flag in one
    # synchronous step, but the panel that holds the Visualize/Graph/Run
    # buttons only drops its loading overlay — and so only becomes clickable
    # again — on a later refresh frame. A click issued in the same frame the
    # flag clears lands on the overlay, not the button, and the handler never
    # runs. Waiting for `loading` to clear and then pumping extra frames lets
    # the panel refresh, which makes the subsequent click reliable on a slow
    # host (e.g. CI) as well as a fast one.
    for _ in range(100):
        await pilot.pause(0.05)
        if not pilot.app.busy and not pilot.app.query_one("#results").loading:
            await pilot.pause()
            await pilot.pause()
            return
    raise AssertionError("the task never finished")


def test_the_title_is_colored_ascii() -> None:
    colored = paint(_SPLASH_ART)

    assert "______" in _SPLASH_ART
    assert "______" in colored.plain
    assert colored.spans
    assert "[#" not in colored.plain


def test_the_session_opens_on_the_title_then_the_workspace(tmp_path: Path) -> None:
    async def run() -> None:
        app = PyCartographApp()
        async with app.run_test(size=(100, 36)) as pilot:
            assert isinstance(pilot.app.screen, SplashScreen)
            assert "______" in str(pilot.app.screen.query_one("#banner").render())
            assert "PyCartograph" in str(pilot.app.screen.query_one("#splash-name").render())
            await pilot.press("enter")
            await pilot.pause()
            assert pilot.app.query_one("#catalog", Tree)
            assert "Results" in str(pilot.app.query_one("#results-title").render())
            assert pilot.app.query_one("#run")
            assert pilot.app.query_one("#table", DataTable)

    asyncio.run(run())


def test_opening_a_repository_fills_the_catalog_and_results(
    tmp_path: Path,
    monkeypatch,
) -> None:
    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.chdir(work)
    repo = _repository(tmp_path)

    async def run() -> None:
        app = PyCartographApp()
        async with app.run_test(size=(110, 40)) as pilot:
            await pilot.press("enter")
            await pilot.pause()
            pilot.app.open_location(str(repo))
            assert pilot.app.busy
            assert pilot.app.query_one("#results").loading
            assert pilot.app.query_one("#run").disabled
            pilot.app.open_location(str(repo))
            await _settle(pilot)
            assert pilot.app.project is not None
            assert not pilot.app.query_one("#results").loading
            assert not pilot.app.query_one("#run").disabled
            catalog = pilot.app.query_one("#catalog", Tree)
            labels = [str(child.label) for child in catalog.root.children]
            assert any("auth.py" in label for label in labels)
            table = pilot.app.query_one("#table", DataTable)
            title = str(pilot.app.query_one("#results-title").render())
            assert table.row_count >= 2
            assert "Results (" in title
            assert "0 records" not in title
            assert (work / "graph.json").is_file()
            await pilot.press("ctrl+g")
            await _settle(pilot)
            status = str(pilot.app.query_one("#status").render())
            assert "graph.json" in status
            log = pilot.app.query_one("#log")
            activity = "".join(segment.text for line in log.lines for segment in line)
            assert "Reading the files" in activity
            assert "graph.json" in activity
            assert pilot.app.query_one("#table", DataTable).row_count >= 1

    asyncio.run(run())


def test_impact_asks_for_branches_or_a_pull_request() -> None:
    async def run() -> None:
        app = PyCartographApp()
        async with app.run_test(size=(110, 40)) as pilot:
            await pilot.press("enter")
            await pilot.pause()
            pilot.app.query_one("#tabs").active = "impact"
            await pilot.pause()
            assert pilot.app.query_one("#branch-form").display is False
            assert pilot.app.query_one("#pull-form").display is False
            await pilot.click("#choose-pull")
            await pilot.pause()
            assert pilot.app.query_one("#pull-form").display is True
            assert pilot.app.query_one("#branch-form").display is False
            assert pilot.app.query_one("#list-mine")
            assert pilot.app.query_one("#list-repository")
            await pilot.click("#choose-branches")
            await pilot.pause()
            assert pilot.app.query_one("#branch-form").display is True
            assert pilot.app.query_one("#pull-form").display is False

    asyncio.run(run())


def test_visualize_opens_graph_json_in_the_browser(tmp_path: Path, monkeypatch) -> None:
    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.chdir(work)
    repo = _repository(tmp_path)
    opened: list[str] = []
    monkeypatch.setattr("pycartograph.tui.webbrowser.open", lambda url: opened.append(url) or True)

    async def run() -> None:
        app = PyCartographApp()
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.press("enter")
            await pilot.pause()
            await pilot.click("#visualize")
            status = str(pilot.app.query_one("#status").render())
            assert "No graph.json" in status
            assert opened == []
            pilot.app.open_location(str(repo))
            await _settle(pilot)
            await pilot.click("#visualize")
            await pilot.pause()
            assert opened
            page = urllib.request.urlopen(opened[-1] + "graph.json")
            assert json.loads(page.read())["version"] == 1
            assert "Drawing graph.json" in str(pilot.app.query_one("#status").render())

    asyncio.run(run())


def test_visualize_passes_the_project_root_to_the_viewer(tmp_path: Path, monkeypatch) -> None:
    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.chdir(work)
    repo = tmp_path / "entry-repo"
    repo.mkdir()
    _git(repo, "init")
    _git(repo, "config", "user.email", "henokasaye77@gmail.com")
    _git(repo, "config", "user.name", "HenokAsaye")
    app_py = repo / "app.py"
    app_py.write_text(
        "def main():\n    pass\n\n\nif __name__ == '__main__':\n    main()\n",
        encoding="utf-8",
    )
    _git(repo, "add", "app.py")
    _git(repo, "commit", "-m", "add app")
    opened: list[str] = []
    monkeypatch.setattr("pycartograph.tui.webbrowser.open", lambda url: opened.append(url) or True)

    async def run() -> None:
        app = PyCartographApp()
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.press("enter")
            await pilot.pause()
            pilot.app.open_location(str(repo))
            await _settle(pilot)
            await pilot.click("#visualize")
            await pilot.pause()
            assert opened

            # The viewer received the root: source is served and names the repo.
            capabilities = json.loads(
                urllib.request.urlopen(opened[-1] + "capabilities.json").read()
            )
            assert capabilities["source"] is True
            assert capabilities["repository"] == repo.name

            # The status hint teaches where the map starts, and offers the
            # startup journey because app.py has a __main__ entry point.
            status = str(pilot.app.query_one("#status").render())
            assert "overview starts at modules" in status
            assert "startup journey" in status

    asyncio.run(run())


def test_the_recent_tab_lists_history_and_opens_a_saved_graph(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.chdir(work)

    from pycartograph import history

    repo = tmp_path / "saved-repo"
    repo.mkdir()
    graph = repo / "graph.json"
    graph.write_text(json.dumps({"version": 1, "nodes": [], "edges": []}), encoding="utf-8")
    history.record(repo, graph, node_count=3, edge_count=1)

    opened: list[str] = []
    monkeypatch.setattr("pycartograph.tui.webbrowser.open", lambda url: opened.append(url) or True)

    async def run() -> None:
        app = PyCartographApp()
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.press("enter")
            await pilot.pause()

            table = pilot.app.query_one("#recent-table", DataTable)
            assert table.row_count == 1
            cells = [str(cell) for cell in table.get_row_at(0)]
            assert "saved-repo" in cells
            assert "fresh" in cells

            # Selecting the row opens the viewer on the recorded graph, with the
            # recorded repository root passed through for source routes.
            pilot.app._open_recent(str(repo.resolve()))
            await pilot.pause()
            assert opened
            capabilities = json.loads(
                urllib.request.urlopen(opened[-1] + "capabilities.json").read()
            )
            assert capabilities["source"] is True
            assert capabilities["repository"] == repo.name

    asyncio.run(run())
