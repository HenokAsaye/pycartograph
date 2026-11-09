"""The CLI keeps GitHub identity on this machine, outside the repository."""

import ast
import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from changegraph.cli import app

runner = CliRunner()


def test_cli_does_not_import_the_pipeline_stages() -> None:
    source = Path("src/changegraph/cli.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    imported: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            imported.append(node.module)
        if isinstance(node, ast.Import):
            imported.extend(alias.name for alias in node.names)
    blocked = (
        "changegraph.repository",
        "changegraph.parsing",
        "changegraph.symbols",
        "changegraph.integrations",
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
    saved = home / "codegraph" / "config.json"

    assert result.exit_code == 0
    assert json.loads(saved.read_text(encoding="utf-8")) == {
        "github_username": "HenokAsaye",
        "github_email": "henokasaye77@gmail.com",
    }
    assert saved.stat().st_mode & 0o777 == 0o600
    assert list(repo.iterdir()) == []

    again = runner.invoke(app, ["config"])
    assert again.exit_code == 0
    assert "HenokAsaye" in again.stdout


def test_a_bad_email_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "home"))
    result = runner.invoke(app, ["config", "--username", "HenokAsaye", "--email", "not-an-email"])

    assert result.exit_code == 1
    assert not (tmp_path / "home" / "codegraph" / "config.json").exists()
