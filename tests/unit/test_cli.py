"""The CLI renders Project results. It does not call the pipeline stages itself."""

import ast
import json
import subprocess
import sys
from pathlib import Path

import pytest
from typer.testing import CliRunner

from pycartograph import __version__
from pycartograph.cli import app

runner = CliRunner()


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


def test_cli_does_not_import_the_pipeline_stages() -> None:
    source = Path("src/pycartograph/cli.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    imported: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            imported.append(node.module)
        if isinstance(node, ast.Import):
            imported.extend(alias.name for alias in node.names)
    blocked = (
        "pycartograph.repository",
        "pycartograph.parsing",
        "pycartograph.symbols",
        "pycartograph.integrations",
    )
    assert not any(name.startswith(blocked) for name in imported)


def test_config_stays_outside_the_repository(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    home = tmp_path / "home"
    repo = tmp_path / "repo"
    repo.mkdir()
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home))
    result = runner.invoke(
        app,
        ["config", "--username", "HenokAsaye", "--email", "henokasaye77@gmail.com"],
    )
    saved = home / "pycartograph" / "config.json"

    assert result.exit_code == 0
    assert json.loads(saved.read_text(encoding="utf-8")) == {
        "github_username": "HenokAsaye",
        "github_email": "henokasaye77@gmail.com",
    }
    if sys.platform != "win32":
        assert saved.stat().st_mode & 0o777 == 0o600
    assert list(repo.iterdir()) == []

    again = runner.invoke(app, ["config"])
    assert again.exit_code == 0
    assert "HenokAsaye" in again.stdout


def test_a_bad_email_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "home"))
    result = runner.invoke(app, ["config", "--username", "HenokAsaye", "--email", "not-an-email"])

    assert result.exit_code == 1
    assert not (tmp_path / "home" / "pycartograph" / "config.json").exists()


@pytest.mark.parametrize("flag", ["--version", "-V"])
def test_version_prints_the_installed_version_and_exits(flag: str) -> None:
    result = runner.invoke(app, [flag])

    assert result.exit_code == 0
    assert result.stdout.strip() == __version__


def test_no_command_prints_help_when_nobody_is_at_the_terminal() -> None:
    result = runner.invoke(app, [])

    assert result.exit_code == 0
    assert "impact" in result.stdout


def test_impact_writes_text_json_and_both_graphs(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    home = tmp_path / "home"
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home))
    monkeypatch.chdir(tmp_path)
    repo = _repository(tmp_path)
    summary = tmp_path / "impact.json"
    impact_graph = tmp_path / "impact-graph.json"
    whole = tmp_path / "graph.json"

    result = runner.invoke(
        app,
        [
            "config",
            "--username",
            "HenokAsaye",
            "--email",
            "henokasaye77@gmail.com",
        ],
    )
    assert result.exit_code == 0
    result = runner.invoke(
        app,
        [
            "impact",
            "HEAD~1",
            "HEAD",
            "--root",
            str(repo),
            "--output",
            str(summary),
            "--graph",
            str(impact_graph),
            "--full-graph",
            str(whole),
        ],
    )

    assert result.exit_code == 0, result.stdout + result.stderr
    assert "handle_request" in result.stdout
    assert "HenokAsaye" in result.stdout
    payload = json.loads(summary.read_text(encoding="utf-8"))
    assert "github_username" not in payload
    assert "github_email" not in payload
    saved = json.loads((home / "pycartograph" / "config.json").read_text(encoding="utf-8"))
    assert saved["github_username"] == "HenokAsaye"
    assert saved["github_email"] == "henokasaye77@gmail.com"
    assert payload["before"] == "HEAD~1"
    assert payload["counts"]["direct"] >= 1
    assert any(item["classification"] == "uncertain" for item in payload["results"])
    impact_payload = json.loads(impact_graph.read_text(encoding="utf-8"))
    whole_payload = json.loads(whole.read_text(encoding="utf-8"))
    assert impact_payload["version"] == 1
    assert whole_payload["version"] == 1
    assert "src.api::function::handle_request" in {node["id"] for node in impact_payload["nodes"]}
    assert "CONTAINS" in {edge["kind"] for edge in whole_payload["edges"]}
    assert "CALLS" in {edge["kind"] for edge in impact_payload["edges"]}
    assert not (repo / "config.json").exists()


def test_a_repository_link_is_cloned_and_the_graph_path_is_absolute(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("COLUMNS", "300")
    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.chdir(work)
    source = _repository(tmp_path)

    result = runner.invoke(
        app,
        ["graph", "--url", source.as_uri(), "--output", "graph.json"],
    )

    saved = work / "graph.json"
    assert result.exit_code == 0, result.stdout + result.stderr
    assert saved.is_file()
    assert str(saved.resolve()) in result.stdout
    payload = json.loads(saved.read_text(encoding="utf-8"))
    names = {node["id"] for node in payload["nodes"]}
    assert "src.auth::function::validate_token" in names


def test_a_pull_request_link_with_a_second_revision_is_refused(tmp_path: Path) -> None:
    result = runner.invoke(
        app,
        ["impact", "https://github.com/owner/name/pull/18", "HEAD", "--root", str(tmp_path)],
    )

    assert result.exit_code == 1
    assert "link alone" in result.stderr


def test_an_option_shaped_revision_is_refused_and_writes_nothing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("COLUMNS", "300")
    repo = _repository(tmp_path)
    planted = tmp_path / "planted.txt"

    result = runner.invoke(
        app,
        [
            "impact",
            "--root",
            str(repo),
            "--graph",
            str(tmp_path / "impact-graph.json"),
            "--",
            f"--output={planted}",
            "HEAD",
        ],
    )

    assert result.exit_code == 1
    assert "not a branch or revision name" in result.stderr
    assert not planted.exists()


def test_the_tui_and_cli_share_settings_instead_of_cli_privates() -> None:
    source = Path("src/pycartograph/tui.py").read_text(encoding="utf-8")
    imported = {
        node.module
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.ImportFrom) and node.module
    }

    assert "pycartograph.cli" not in imported
    assert not any(name.startswith("pycartograph.integrations") for name in imported)


def test_graph_command_writes_the_repository_json(tmp_path: Path) -> None:
    repo = _repository(tmp_path)
    output = tmp_path / "graph.json"

    result = runner.invoke(app, ["graph", "--root", str(repo), "--output", str(output)])

    assert result.exit_code == 0, result.stdout + result.stderr
    payload = json.loads(output.read_text(encoding="utf-8"))
    names = {node["id"] for node in payload["nodes"]}
    assert "src.auth::function::validate_token" in names
    assert "src.api::function::handle_request" in names


def test_graph_command_records_history(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    repo = _repository(tmp_path)
    output = tmp_path / "graph.json"

    result = runner.invoke(app, ["graph", "--root", str(repo), "--output", str(output)])
    assert result.exit_code == 0, result.stdout + result.stderr

    from pycartograph import history

    saved = history.load()
    assert len(saved) == 1
    assert saved[0].root == repo.resolve()
    assert saved[0].graph == output.resolve()


def test_history_command_lists_saved_repositories(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    from pycartograph import history

    repo = tmp_path / "myrepo"
    repo.mkdir()
    graph = tmp_path / "graph.json"
    graph.write_text("{}", encoding="utf-8")
    history.record(repo, graph, node_count=5, edge_count=2)

    result = runner.invoke(app, ["history"])
    assert result.exit_code == 0, result.stdout + result.stderr
    assert "myrepo" in result.stdout


def test_history_command_is_friendly_when_empty(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))

    result = runner.invoke(app, ["history"])
    assert result.exit_code == 0, result.stdout + result.stderr
    assert "No scan history" in result.stdout


def test_view_last_without_history_fails_clearly(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))

    result = runner.invoke(app, ["view", "--last"])
    assert result.exit_code == 1
