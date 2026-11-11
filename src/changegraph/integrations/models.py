"""Records produced by comparing two Git revisions."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

ChangeStatus = Literal["added", "removed", "modified"]


class GitError(ValueError):
    """Git could not compare the two revisions."""


class GitAuthError(GitError):
    """The remote refused the clone until credentials were available."""


@dataclass(frozen=True, slots=True)
class LineRange:
    """Inclusive line numbers in the later revision. Lines are 1-based."""

    start: int
    end: int


@dataclass(frozen=True, slots=True)
class FileChange:
    """One file in the diff, with the new-side lines that changed."""

    path: str
    status: ChangeStatus
    ranges: tuple[LineRange, ...]


@dataclass(frozen=True, slots=True)
class RemotePullRequest:
    number: int
    title: str
    url: str
    repository: str
    author: str
    state: str
