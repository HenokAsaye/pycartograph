"""A real, throwaway git repository shared by the integration tests.

Unlike the unit tests, nothing here is mocked or hand-built: the fixture
writes real Python files, makes real commits, and the tests run the real
CLI and the real pipeline against them.
"""

from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path

import pytest


def _git(repo: Path, *args: str) -> str:
    completed = subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True,
        capture_output=True,
        text=True,
    )
    return completed.stdout.strip()


def _write(repo: Path, relative: str, text: str) -> None:
    path = repo / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _commit(repo: Path, message: str) -> str:
    _git(repo, "add", "-A")
    _git(repo, "commit", "--quiet", "-m", message)
    return _git(repo, "rev-parse", "HEAD")


@dataclass(frozen=True)
class GitRepo:
    """A repository on disk, and the revision each stage of its history landed on."""

    path: Path
    start: str
    modified: str
    added: str
    renamed: str


@pytest.fixture
def git_repo(tmp_path: Path) -> GitRepo:
    """Build a small, realistic repository with four real commits.

    - ``start``: two modules, ``pkg.a`` (``helper`` called by ``caller``) and
      ``pkg.b`` (``use``, which imports and calls ``caller``). ``helper``
      also calls the builtin ``len``, which the resolver cannot resolve to a
      definition in this repository - a real, naturally occurring edge the
      impact walk reports as uncertain.
    - ``modified``: ``helper``'s body changes, so ``caller`` is a direct
      impact of that change and ``use`` is a transitive one.
    - ``added``: a new file, ``pkg/c.py``, is added.
    - ``renamed``: that file is renamed to ``pkg/c2.py`` with ``git mv``, so
      the diff between ``added`` and ``renamed`` is a real git rename - one
      removed path and one added path for the same content.
    """

    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "--quiet")
    _git(repo, "config", "user.email", "integration-test@example.com")
    _git(repo, "config", "user.name", "Integration Test")
    if _git(repo, "branch", "--show-current") != "main":
        _git(repo, "branch", "-M", "main")

    _write(repo, "pkg/__init__.py", "")
    _write(
        repo,
        "pkg/a.py",
        'def helper():\n    return len("x")\n\n\ndef caller():\n    return helper()\n',
    )
    _write(
        repo,
        "pkg/b.py",
        "from pkg.a import caller\n\n\ndef use():\n    return caller()\n",
    )
    start = _commit(repo, "start")

    _write(
        repo,
        "pkg/a.py",
        'def helper():\n    return len("xy")\n\n\ndef caller():\n    return helper()\n',
    )
    modified = _commit(repo, "modify helper")

    _write(repo, "pkg/c.py", "def extra():\n    return 1\n")
    added = _commit(repo, "add extra file")

    _git(repo, "mv", "pkg/c.py", "pkg/c2.py")
    renamed = _commit(repo, "rename extra file")

    return GitRepo(repo, start=start, modified=modified, added=added, renamed=renamed)
