"""Revisions stay revisions, the token stays with GitHub, and caches follow the remote."""

import subprocess
import sys
import urllib.error
import urllib.request
from email.message import Message
from io import BytesIO
from pathlib import Path

import pytest

from pycartograph.integrations import GitError
from pycartograph.integrations.git import (
    _next_page,
    _token_for,
    acquire,
    checkout_directory,
    compare,
    list_authored_pull_requests,
    resolve_comparison,
)
from pycartograph.integrations.models import GitAuthError
from pycartograph.project import Project
from pycartograph.settings import load_token, save_token, token_path


def _git(repo: Path, *args: str) -> str:
    completed = subprocess.run(
        ["git", "-C", repo, *args],
        check=True,
        capture_output=True,
        text=True,
    )
    return completed.stdout.strip()


def _repository(tmp_path: Path, name: str = "repo") -> Path:
    repo = tmp_path / name
    repo.mkdir()
    _git(repo, "init")
    _git(repo, "config", "user.email", "henokasaye77@gmail.com")
    _git(repo, "config", "user.name", "HenokAsaye")
    if _git(repo, "branch", "--show-current") != "main":
        _git(repo, "branch", "-M", "main")
    (repo / "app.py").write_text("def run():\n    return 1\n", encoding="utf-8")
    _git(repo, "add", "app.py")
    _git(repo, "commit", "-m", "start")
    return repo


@pytest.mark.parametrize(
    "revision",
    ["--output=/tmp/planted", "-p", "", "main other", "main\nother"],
)
def test_option_shaped_or_spaced_revisions_are_refused(tmp_path: Path, revision: str) -> None:
    repo = _repository(tmp_path)

    with pytest.raises(GitError):
        compare(repo, revision, "HEAD")
    with pytest.raises(GitError):
        compare(repo, "HEAD", revision)


def test_a_branch_named_like_an_option_is_refused(tmp_path: Path) -> None:
    repo = _repository(tmp_path)

    with pytest.raises(GitError, match="not a branch or revision name"):
        resolve_comparison(repo, "main --upload-pack=touch")


def test_the_token_goes_to_github_over_https_only() -> None:
    assert _token_for("https://github.com/owner/name", "secret") == "secret"
    assert _token_for("https://gitlab.com/owner/name", "secret") is None
    assert _token_for("https://github.com.evil.example/owner/name", "secret") is None
    assert _token_for("http://github.com/owner/name", "secret") is None
    assert _token_for("git@github.com:owner/name.git", "secret") is None
    assert _token_for("file:///tmp/repo", "secret") is None


def test_paging_stays_on_the_github_api() -> None:
    good = '<https://api.github.com/search/issues?page=2>; rel="next"'
    bad = '<https://evil.example/steal?page=2>; rel="next"'

    assert _next_page(good) == "https://api.github.com/search/issues?page=2"
    assert _next_page(bad) is None


def test_a_rate_limit_is_named_as_a_rate_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_open(request: urllib.request.Request, timeout: int = 30):
        del timeout
        headers = Message()
        headers["X-RateLimit-Remaining"] = "0"
        raise urllib.error.HTTPError(request.full_url, 403, "limit", headers, BytesIO(b""))

    monkeypatch.setattr(urllib.request, "urlopen", fake_open)

    with pytest.raises(GitAuthError, match="limit"):
        list_authored_pull_requests("HenokAsaye")
    with pytest.raises(GitError, match="limit was reached"):
        list_authored_pull_requests("HenokAsaye", token="secret")


def test_a_username_that_is_not_a_github_name_is_refused() -> None:
    with pytest.raises(GitError, match="not a GitHub username"):
        list_authored_pull_requests("someone type:issue")


def test_every_spelling_of_a_github_repository_shares_one_cache(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))
    spellings = (
        "owner/name",
        "https://github.com/owner/name",
        "https://github.com/Owner/name.git",
        "git@github.com:owner/name.git",
    )

    assert len({checkout_directory(item) for item in spellings}) == 1


def test_a_cached_clone_follows_a_force_push(tmp_path: Path) -> None:
    source = _repository(tmp_path, "source")
    (source / "app.py").write_text("def run():\n    return 2\n", encoding="utf-8")
    _git(source, "commit", "-am", "second")
    cache = tmp_path / "cache" / "source"
    acquire(source.as_uri(), cache)

    _git(source, "reset", "--hard", "HEAD~1")
    (source / "app.py").write_text("def run():\n    return 3\n", encoding="utf-8")
    _git(source, "commit", "-am", "rewritten")
    acquire(source.as_uri(), cache)

    assert _git(cache, "rev-parse", "HEAD") == _git(source, "rev-parse", "HEAD")
    assert "return 3" in (cache / "app.py").read_text(encoding="utf-8")


def test_branches_are_compared_from_where_they_split(tmp_path: Path) -> None:
    repo = _repository(tmp_path)
    _git(repo, "checkout", "-b", "feature")
    (repo / "feature.py").write_text("def added():\n    return 1\n", encoding="utf-8")
    _git(repo, "add", "feature.py")
    _git(repo, "commit", "-m", "feature")
    _git(repo, "checkout", "main")
    (repo / "later.py").write_text("def later():\n    return 1\n", encoding="utf-8")
    _git(repo, "add", "later.py")
    _git(repo, "commit", "-m", "main moved on")

    report = Project.open(repo).compare_request("main feature")
    exact = Project.open(repo).compare("main", "feature")

    assert [item.path for item in report.files] == ["feature.py"]
    assert {item.path for item in exact.files} == {"feature.py", "later.py"}


def test_comparing_runs_no_repository_hooks(tmp_path: Path) -> None:
    repo = _repository(tmp_path)
    (repo / "app.py").write_text("def run():\n    return 2\n", encoding="utf-8")
    _git(repo, "commit", "-am", "second")
    marker = tmp_path / "hook-ran"
    hook = repo / ".git" / "hooks" / "post-checkout"
    hook.write_text(f"#!/bin/sh\ntouch {marker}\n", encoding="utf-8")
    hook.chmod(0o755)

    Project.open(repo).compare("HEAD~1", "HEAD")

    assert not marker.exists()


def test_a_saved_token_is_private(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.delenv("PYCARTOGRAPH_GITHUB_TOKEN", raising=False)

    path = save_token("secret")
    assert path == token_path()
    if sys.platform == "win32":
        assert load_token() == "secret"
        return
    assert path.stat().st_mode & 0o777 == 0o600
    assert path.parent.stat().st_mode & 0o777 == 0o700

    path.chmod(0o644)
    assert load_token() == "secret"
    assert path.stat().st_mode & 0o777 == 0o600


def test_progress_names_each_stage(tmp_path: Path) -> None:
    repo = _repository(tmp_path)
    (repo / "app.py").write_text("def run():\n    return 2\n", encoding="utf-8")
    _git(repo, "commit", "-am", "second")
    stages: list[str] = []

    project = Project.open(repo, progress=stages.append)
    project.compare("HEAD~1", "HEAD", progress=stages.append)

    assert stages[:4] == [
        "Reading the files",
        "Parsing 1 Python files",
        "Resolving names",
        "Building the graph",
    ]
    assert "Checking out HEAD" in stages
    assert stages[-1] == "Walking the impact"
