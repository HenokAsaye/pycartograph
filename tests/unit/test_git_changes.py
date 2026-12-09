"""Git tests use a temporary repository and a hand-built graph."""

import base64
import subprocess
from pathlib import Path

import pytest

from pycartograph.graph.models import Node, ProgramGraph
from pycartograph.integrations import GitError, changed_symbol_ids, compare
from pycartograph.integrations.git import (
    _PULL_REQUEST,
    _as_branch_name,
    _candidate_urls,
    _git_env,
    _quiet_git,
    _run,
    _with_token_header,
    acquire,
    checkout_directory,
    normalize_repository_url,
    resolve_comparison,
)
from pycartograph.integrations.models import FileChange, LineRange


def _git(repo: Path, *args: str) -> str:
    completed = subprocess.run(
        ["git", "-C", repo, *args],
        check=True,
        capture_output=True,
        text=True,
    )
    return completed.stdout.strip()


def _repository(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init")
    _git(repo, "config", "user.email", "henokasaye77@gmail.com")
    _git(repo, "config", "user.name", "HenokAsaye")
    return repo


def _commit(repo: Path, relative: str, text: str, message: str) -> None:
    path = repo / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    _git(repo, "add", relative)
    _git(repo, "commit", "-m", message)


def _node(
    node_id: str,
    path: str,
    start: int,
    end: int,
    kind: str = "function",
) -> Node:
    name = node_id.rsplit("::", 1)[-1]
    return Node(node_id, kind, name, name, path, start, 0, end, 0)


def test_a_modified_line_selects_every_overlapping_symbol(tmp_path: Path) -> None:
    repo = _repository(tmp_path)
    _commit(
        repo,
        "src/auth.py",
        "def validate_token(token):\n    return token\n\ndef other():\n    return 1\n",
        "add auth",
    )
    _commit(
        repo,
        "src/auth.py",
        "def validate_token(token):\n    return token.strip()\n\ndef other():\n    return 1\n",
        "edit validate",
    )
    module = _node("src.auth::module::src.auth", "src/auth.py", 1, 5, "module")
    validate = _node("src.auth::function::validate_token", "src/auth.py", 1, 2)
    other = _node("src.auth::function::other", "src/auth.py", 4, 5)
    graph = ProgramGraph((module, validate, other), ())

    changes = compare(repo, "HEAD~1", "HEAD")
    ids = changed_symbol_ids(graph, changes)

    assert [(item.path, item.status, item.ranges) for item in changes] == [
        ("src/auth.py", "modified", (LineRange(2, 2),)),
    ]
    assert ids == (module.id, validate.id)


def test_an_added_file_selects_every_symbol_and_a_removed_file_selects_none(
    tmp_path: Path,
) -> None:
    repo = _repository(tmp_path)
    _commit(repo, "src/auth.py", "def validate_token(token):\n    return token\n", "add auth")
    _commit(repo, "src/extra.py", "def helper():\n    return 1\n", "add extra")
    added = compare(repo, "HEAD~1", "HEAD")
    extra = _node("src.extra::function::helper", "src/extra.py", 1, 2)
    auth = _node("src.auth::function::validate_token", "src/auth.py", 1, 2)

    assert added[0].status == "added"
    assert added[0].path == "src/extra.py"
    assert changed_symbol_ids(ProgramGraph((auth, extra), ()), added) == (extra.id,)

    (repo / "src/extra.py").unlink()
    _git(repo, "add", "src/extra.py")
    _git(repo, "commit", "-m", "remove extra")
    removed = compare(repo, "HEAD~1", "HEAD")

    assert removed == (FileChange("src/extra.py", "removed", ()),)
    assert changed_symbol_ids(ProgramGraph((auth, extra), ()), removed) == ()


def test_a_deleted_line_selects_the_symbol_that_still_covers_that_line(
    tmp_path: Path,
) -> None:
    repo = _repository(tmp_path)
    _commit(
        repo,
        "src/auth.py",
        "def validate_token(token):\n    return token\n    return token\n",
        "two returns",
    )
    _commit(
        repo,
        "src/auth.py",
        "def validate_token(token):\n    return token\n",
        "one return",
    )
    function = _node("src.auth::function::validate_token", "src/auth.py", 1, 2)
    graph = ProgramGraph((function,), ())

    changes = compare(repo, "HEAD~1", "HEAD")

    assert changes[0].status == "modified"
    assert changes[0].ranges
    assert changed_symbol_ids(graph, changes) == (function.id,)


def test_a_rename_is_a_removed_path_and_an_added_path(tmp_path: Path) -> None:
    repo = _repository(tmp_path)
    _commit(repo, "src/auth.py", "def validate_token(token):\n    return token\n", "add auth")
    _git(repo, "mv", "src/auth.py", "src/token.py")
    _git(repo, "commit", "-m", "rename auth")
    token = _node("src.token::function::validate_token", "src/token.py", 1, 2)

    changes = compare(repo, "HEAD~1", "HEAD")

    assert [(item.path, item.status) for item in changes] == [
        ("src/auth.py", "removed"),
        ("src/token.py", "added"),
    ]
    assert changed_symbol_ids(ProgramGraph((token,), ()), changes) == (token.id,)


def test_ranges_map_onto_spans_without_running_git() -> None:
    module = _node("app::module::app", "app.py", 1, 6, "module")
    first = _node("app::function::first", "app.py", 1, 2)
    second = _node("app::function::second", "app.py", 4, 6)
    graph = ProgramGraph((module, first, second), ())
    changes = (FileChange("app.py", "modified", (LineRange(5, 5),)),)

    assert changed_symbol_ids(graph, changes) == (module.id, second.id)


def test_a_github_shortcut_becomes_an_https_link(tmp_path: Path, monkeypatch) -> None:
    assert normalize_repository_url("HenokAsaye/pycartograph") == (
        "https://github.com/HenokAsaye/pycartograph"
    )
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))
    one = checkout_directory("https://github.com/HenokAsaye/pycartograph")
    other = checkout_directory("https://github.com/other/PyCartograph")
    assert one.parent == tmp_path / "pycartograph" / "repos"
    assert one != other


def test_two_branch_names_select_those_revisions(tmp_path: Path) -> None:
    repo = _repository(tmp_path)
    _commit(repo, "src/auth.py", "def validate_token(token):\n    return token\n", "add auth")
    base = _git(repo, "branch", "--show-current")
    _git(repo, "checkout", "-b", "edit")
    _commit(repo, "src/auth.py", "def validate_token(token):\n    return len(token)\n", "edit")

    before, after = resolve_comparison(repo, f"{base} edit")

    assert before == base
    assert after == "edit"


def test_one_name_is_not_a_comparison(tmp_path: Path) -> None:
    repo = _repository(tmp_path)
    _commit(repo, "src/auth.py", "def validate_token(token):\n    return token\n", "add auth")

    with pytest.raises(GitError, match="two branches"):
        resolve_comparison(repo, "main")


def test_a_tree_link_is_the_branch_name(tmp_path: Path) -> None:
    assert _as_branch_name("https://github.com/HenokAsaye/pycartograph/tree/main") == "main"
    assert _as_branch_name("https://github.com/HenokAsaye/pycartograph/tree/class-bases") == (
        "class-bases"
    )
    repo = _repository(tmp_path)
    _commit(repo, "src/auth.py", "def validate_token(token):\n    return token\n", "add auth")
    if _git(repo, "branch", "--show-current") != "main":
        _git(repo, "branch", "-M", "main")
    _git(repo, "checkout", "-b", "class-bases")
    _commit(repo, "src/auth.py", "def validate_token(token):\n    return len(token)\n", "edit")

    before, after = resolve_comparison(
        repo,
        "https://github.com/HenokAsaye/pycartograph/tree/main "
        "https://github.com/HenokAsaye/pycartograph/tree/class-bases",
    )

    assert before == "main"
    assert after == "class-bases"


def test_a_pull_request_link_is_recognized() -> None:
    match = _PULL_REQUEST.fullmatch("https://github.com/HenokAsaye/pycartograph/pull/18")

    assert match is not None
    assert (match.group("owner"), match.group("repo"), match.group("number")) == (
        "HenokAsaye",
        "pycartograph",
        "18",
    )
    assert _PULL_REQUEST.fullmatch("main impact") is None


def test_a_github_link_tries_ssh_before_https() -> None:
    assert _candidate_urls("HenokAsaye/pycartograph") == (
        "git@github.com:HenokAsaye/pycartograph.git",
        "https://github.com/HenokAsaye/pycartograph",
    )
    assert _candidate_urls("file:///tmp/repo") == ("file:///tmp/repo",)


def test_a_token_is_offered_as_a_scoped_auth_header() -> None:
    args = _with_token_header(["git", "fetch"], "secret-token")

    assert args[0] == "git"
    assert args[1] == "-c"
    assert args[2].startswith("http.https://github.com/.extraheader=")
    assert args[3:] == ["fetch"]
    basic = base64.b64encode(b"x-access-token:secret-token").decode()
    assert args[2] == f"http.https://github.com/.extraheader=AUTHORIZATION: basic {basic}"


def test_no_token_leaves_the_git_arguments_unchanged() -> None:
    args = ["git", "fetch"]

    assert _with_token_header(args, None) is args


def test_git_env_carries_no_askpass_or_token_machinery(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PYCARTOGRAPH_GITHUB_TOKEN", raising=False)

    env = _git_env()

    assert "GIT_ASKPASS" not in env
    assert "PYCARTOGRAPH_GITHUB_TOKEN" not in env
    assert env["GIT_TERMINAL_PROMPT"] == "0"


def test_acquire_clones_a_link_and_updates_the_same_folder(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    repo = _repository(tmp_path)
    _commit(repo, "src/auth.py", "def validate_token(token):\n    return token\n", "add auth")
    destination = checkout_directory(repo.as_uri())

    first = acquire(repo.as_uri(), destination)
    second = acquire(repo.as_uri(), destination)

    assert first == second
    assert (destination / "src" / "auth.py").is_file()


def test_a_missing_revision_is_an_error(tmp_path: Path) -> None:
    repo = _repository(tmp_path)
    _commit(repo, "src/auth.py", "def validate_token(token):\n    return token\n", "add auth")

    with pytest.raises(GitError):
        compare(repo, "no-such-revision", "HEAD")


@pytest.mark.parametrize("failure", [FileNotFoundError, PermissionError])
def test_a_missing_git_executable_is_a_friendly_error(tmp_path: Path, monkeypatch, failure) -> None:
    def _unrunnable(*args: object, **kwargs: object) -> None:
        raise failure("git")

    monkeypatch.setattr(subprocess, "run", _unrunnable)

    with pytest.raises(GitError, match="Git is required"):
        compare(tmp_path, "HEAD~1", "HEAD")


@pytest.mark.parametrize("failure", [FileNotFoundError, PermissionError])
def test_a_missing_git_executable_does_not_crash_quiet_cleanup(monkeypatch, failure) -> None:
    def _unrunnable(*args: object, **kwargs: object) -> None:
        raise failure("git")

    monkeypatch.setattr(subprocess, "run", _unrunnable)

    _quiet_git(["git", "worktree", "prune"])


def test_run_passes_through_a_normal_git_failure(tmp_path: Path) -> None:
    completed = _run(["git", "-C", str(tmp_path), "rev-parse", "no-such-revision"], env=_git_env())

    assert completed.returncode != 0
