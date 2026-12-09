"""Pull-request lists come from GitHub. Impact is measured on the later revision."""

import json
import subprocess
import urllib.error
import urllib.request
from email.message import Message
from io import BytesIO
from pathlib import Path

import pytest
from typer.testing import CliRunner

from pycartograph.cli import app
from pycartograph.integrations.git import github_owner_repo, list_authored_pull_requests
from pycartograph.project import Project

runner = CliRunner()


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", repo, *args], check=True, capture_output=True, text=True)


def _response(payload: object, link: str = ""):
    class _Body:
        def __init__(self) -> None:
            self.headers = {"Link": link}

        def read(self) -> bytes:
            return json.dumps(payload).encode()

        def __enter__(self):
            return self

        def __exit__(self, *_args: object) -> bool:
            return False

    return _Body()


def test_a_github_link_names_the_owner_and_repository() -> None:
    assert github_owner_repo("https://github.com/HenokAsaye/pycartograph/pull/18") == (
        "HenokAsaye",
        "pycartograph",
    )
    assert github_owner_repo("git@github.com:HenokAsaye/pycartograph.git") == (
        "HenokAsaye",
        "pycartograph",
    )
    assert github_owner_repo("https://api.github.com/repos/HenokAsaye/pycartograph") == (
        "HenokAsaye",
        "pycartograph",
    )


def test_authored_pull_requests_come_from_the_saved_name(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[str] = []

    def fake_open(request: urllib.request.Request, timeout: int = 30):
        del timeout
        seen.append(request.full_url)
        if len(seen) == 1:
            raise urllib.error.HTTPError(
                request.full_url,
                401,
                "no",
                Message(),
                BytesIO(b""),
            )
        assert request.get_header("Authorization") == "Bearer secret-token"
        return _response(
            {
                "items": [
                    {
                        "number": 18,
                        "title": "Measure impact",
                        "html_url": "https://github.com/HenokAsaye/pycartograph/pull/18",
                        "state": "open",
                        "user": {"login": "HenokAsaye"},
                        "repository_url": "https://api.github.com/repos/HenokAsaye/pycartograph",
                    }
                ]
            }
        )

    monkeypatch.setattr(urllib.request, "urlopen", fake_open)
    found = list_authored_pull_requests("HenokAsaye", token="secret-token")

    assert len(seen) == 2
    assert "author%3AHenokAsaye" in seen[0]
    assert found[0].number == 18
    assert found[0].repository == "HenokAsaye/pycartograph"
    assert found[0].author == "HenokAsaye"


def test_pulls_prints_the_saved_users_requests(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "home"))
    saved = runner.invoke(
        app,
        ["config", "--username", "HenokAsaye", "--email", "henokasaye77@gmail.com"],
    )
    assert saved.exit_code == 0

    def fake_open(request: urllib.request.Request, timeout: int = 30):
        del request, timeout
        return _response(
            {
                "items": [
                    {
                        "number": 18,
                        "title": "Measure impact",
                        "html_url": "https://github.com/HenokAsaye/pycartograph/pull/18",
                        "state": "open",
                        "user": {"login": "HenokAsaye"},
                        "repository_url": "https://api.github.com/repos/HenokAsaye/pycartograph",
                    }
                ]
            }
        )

    monkeypatch.setattr(urllib.request, "urlopen", fake_open)
    result = runner.invoke(app, ["pulls"])

    assert result.exit_code == 0, result.stdout + result.stderr
    assert "HenokAsaye/pycartograph" in result.stdout
    assert "Measure impact" in result.stdout
    assert "18" in result.stdout


def test_impact_uses_the_later_revision_and_marks_the_symbols(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init")
    _git(repo, "config", "user.email", "henokasaye77@gmail.com")
    _git(repo, "config", "user.name", "HenokAsaye")
    if _branch(repo) != "main":
        _git(repo, "branch", "-M", "main")
    auth = repo / "src" / "auth.py"
    api = repo / "src" / "api.py"
    auth.parent.mkdir()
    auth.write_text("def validate_token(token):\n    return len(token)\n", encoding="utf-8")
    api.write_text(
        "from src.auth import validate_token\n"
        "\n"
        "def handle_request(token):\n"
        "    return validate_token(token)\n",
        encoding="utf-8",
    )
    _git(repo, "add", "src/auth.py", "src/api.py")
    _git(repo, "commit", "-m", "add api")
    _git(repo, "checkout", "-b", "edit")
    auth.write_text(
        ("# pad the later revision\n" * 30)
        + "def validate_token(token):\n    return len(token.strip())\n",
        encoding="utf-8",
    )
    _git(repo, "add", "src/auth.py")
    _git(repo, "commit", "-m", "move validate")
    _git(repo, "checkout", "main")

    project = Project.open(repo)
    on_main = next(node for node in project.graph().nodes if node.name == "validate_token")
    report = project.compare("main", "edit")
    on_edit = next(node for node in report.graph.nodes if node.name == "validate_token")
    payload = json.loads(project.impact_graph_json(report))
    marks = {node["id"]: node.get("mark") for node in payload["nodes"]}

    assert on_main.start_line == 1
    assert on_edit.start_line > 10
    assert marks["src.auth::function::validate_token"] == "changed"
    assert marks["src.api::function::handle_request"] == "direct"
    assert "pull_request" not in payload
    assert "github_username" not in payload


def _branch(repo: Path) -> str:
    completed = subprocess.run(
        ["git", "-C", repo, "branch", "--show-current"],
        check=True,
        capture_output=True,
        text=True,
    )
    return completed.stdout.strip()
