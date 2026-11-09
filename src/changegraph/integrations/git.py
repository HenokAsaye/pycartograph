from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
from collections.abc import Sequence
from pathlib import Path

from changegraph.graph.models import Node, ProgramGraph
from changegraph.integrations.models import FileChange, GitAuthError, GitError, LineRange

_GITHUB_SHORT = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")


def normalize_repository_url(url: str) -> str:
    text = url.strip()
    if text.startswith(("https://", "http://", "ssh://", "git@", "file://")):
        return text
    if _GITHUB_SHORT.fullmatch(text):
        return f"https://github.com/{text}"
    raise GitError("Enter a repository link, such as https://github.com/owner/name")


def checkout_directory(url: str) -> Path:
    """Return the cache folder for one remote repository."""

    normalized = normalize_repository_url(url)
    digest = hashlib.sha256(normalized.encode()).hexdigest()[:16]
    leaf = normalized.rstrip("/").rsplit("/", 1)[-1].removesuffix(".git")
    leaf = re.sub(r"[^A-Za-z0-9._-]", "-", leaf) or "repo"
    configured = os.environ.get("XDG_CACHE_HOME")
    base = Path(configured) if configured else Path.home() / ".cache"
    return base / "codegraph" / "repos" / f"{leaf}-{digest}"


def acquire(url: str, destination: Path, *, token: str | None = None) -> Path:
    """Clone a repository the caller can see, or update the clone that is already there.

    A GitHub link tries the SSH key already on this machine before HTTPS. The
    saved username and email are not a login, and a rejected token is not
    asked for again by this function.
    """

    destination.parent.mkdir(parents=True, exist_ok=True)
    candidates = _candidate_urls(url)
    for index, candidate in enumerate(candidates):
        candidate_token = token if candidate.startswith(("https://", "http://")) else None
        try:
            return _acquire_one(candidate, destination, token=candidate_token)
        except GitError:
            failed_early = index < len(candidates) - 1
            if failed_early and destination.exists() and not _has_commit(destination):
                shutil.rmtree(destination, ignore_errors=True)
            if failed_early:
                continue
            raise
    raise GitError("git failed")


def _candidate_urls(url: str) -> tuple[str, ...]:
    normalized = normalize_repository_url(url)
    ssh_url = _github_ssh(normalized)
    if ssh_url is None:
        return (normalized,)
    return (ssh_url, normalized)


def _github_ssh(url: str) -> str | None:
    match = re.fullmatch(
        r"https://github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)(?:\.git)?",
        url.rstrip("/"),
    )
    if match is None:
        return None
    return f"git@github.com:{match.group(1)}/{match.group(2)}.git"


def _acquire_one(url: str, destination: Path, *, token: str | None) -> Path:
    if _has_commit(destination):
        _git(
            ["git", "-C", str(destination), "pull", "--ff-only", "origin", "HEAD"],
            token=token,
            url=url,
        )
        return destination
    if destination.exists():
        shutil.rmtree(destination)
    try:
        _git(["git", "clone", url, str(destination)], token=token, url=url)
    except GitError:
        if destination.exists():
            shutil.rmtree(destination, ignore_errors=True)
        raise
    return destination


def compare(root: str | Path, before: str, after: str) -> tuple[FileChange, ...]:

    completed = subprocess.run(
        [
            "git",
            "-C",
            str(root),
            "diff",
            "--unified=0",
            "--no-color",
            "--find-renames",
            "--no-ext-diff",
            before,
            after,
        ],
        capture_output=True,
        text=True,
        check=False,
        env=_git_env(None),
    )
    if completed.returncode != 0:
        message = completed.stderr.strip() or "git diff failed"
        raise GitError(message)
    return tuple(_parse_diff(completed.stdout))


def changed_symbol_ids(
    graph: ProgramGraph,
    changes: Sequence[FileChange],
) -> tuple[str, ...]:
    """Return node ids whose spans overlap the changed lines.

    An added file selects every node at that path. A removed file has no node
    in the later graph, so it adds no id. Nodes stay in graph order.
    """

    grouped: dict[str, tuple[FileChange, ...]] = {}
    for change in changes:
        grouped[change.path] = grouped.get(change.path, ()) + (change,)
    return tuple(node.id for node in graph.nodes if _node_changed(node, grouped.get(node.path, ())))


def _git(args: list[str], *, token: str | None, url: str) -> None:
    completed = subprocess.run(
        args,
        capture_output=True,
        text=True,
        check=False,
        env=_git_env(token),
    )
    if completed.returncode == 0:
        return
    message = completed.stderr.strip() or "git failed"
    if _auth_failure(url, message):
        raise GitAuthError(message)
    raise GitError(message)


def _has_commit(destination: Path) -> bool:
    if not (destination / ".git").is_dir():
        return False
    completed = subprocess.run(
        ["git", "-C", str(destination), "rev-parse", "--verify", "HEAD"],
        capture_output=True,
        text=True,
        check=False,
        env=_git_env(None),
    )
    return completed.returncode == 0


def _git_env(token: str | None) -> dict[str, str]:
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    env["GIT_TERMINAL_PROMPT"] = "0"
    if token:
        env["CODEGRAPH_GITHUB_TOKEN"] = token
        env["GIT_ASKPASS"] = str(_askpass_program())
        env["GIT_CONFIG_COUNT"] = "1"
        env["GIT_CONFIG_KEY_0"] = "credential.helper"
        env["GIT_CONFIG_VALUE_0"] = ""
    return env


def _askpass_program() -> Path:
    configured = os.environ.get("XDG_CACHE_HOME")
    base = Path(configured) if configured else Path.home() / ".cache"
    path = base / "codegraph" / "askpass.sh"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "#!/bin/sh\n"
        'case "$1" in\n'
        '  *[Uu]sername*) printf "%s\\n" "x-access-token" ;;\n'
        '  *) printf "%s\\n" "$CODEGRAPH_GITHUB_TOKEN" ;;\n'
        "esac\n",
        encoding="utf-8",
    )
    path.chmod(0o700)
    return path


def _auth_failure(url: str, message: str) -> bool:
    if url.startswith("file:"):
        return False
    text = message.lower()
    markers = (
        "authentication",
        "could not read username",
        "permission denied",
        "terminal prompts disabled",
        "repository not found",
        "403",
        "401",
    )
    return any(marker in text for marker in markers)


def _node_changed(node: Node, changes: Sequence[FileChange]) -> bool:
    for change in changes:
        if change.status == "removed":
            continue
        if change.status == "added":
            return True
        for span in change.ranges:
            if node.start_line <= span.end and node.end_line >= span.start:
                return True
    return False


def _parse_diff(text: str) -> list[FileChange]:
    found: list[FileChange] = []
    draft: _Draft | None = None
    for line in text.splitlines():
        if line.startswith("diff --git "):
            if draft is not None:
                found.extend(draft.files())
            draft = _Draft()
            continue
        if draft is None:
            continue
        if line.startswith("new file mode"):
            draft.status = "added"
        elif line.startswith("deleted file mode"):
            draft.status = "removed"
        elif line.startswith("rename from "):
            draft.old_path = _rename_path(line[len("rename from ") :])
            draft.renamed = True
        elif line.startswith("rename to "):
            draft.new_path = _rename_path(line[len("rename to ") :])
            draft.renamed = True
        elif line.startswith("--- "):
            draft.old_path = _header_path(line[4:])
        elif line.startswith("+++ "):
            draft.new_path = _header_path(line[4:])
        elif line.startswith("@@"):
            span = _new_range(line)
            if span is not None:
                draft.ranges.append(span)
    if draft is not None:
        found.extend(draft.files())
    return found


class _Draft:
    def __init__(self) -> None:
        self.old_path: str | None = None
        self.new_path: str | None = None
        self.status: str | None = None
        self.renamed = False
        self.ranges: list[LineRange] = []

    def files(self) -> tuple[FileChange, ...]:
        old = self.old_path
        new = self.new_path
        ranges = tuple(self.ranges)
        if self.renamed and old and new and old != new:
            return (
                FileChange(old, "removed", ()),
                FileChange(new, "added", ranges),
            )
        if self.status == "removed" or new is None:
            if not old:
                return ()
            return (FileChange(old, "removed", ()),)
        if self.status == "added" or old is None:
            return (FileChange(new, "added", ranges),)
        return (FileChange(new, "modified", ranges),)


def _rename_path(text: str) -> str:
    path, _ = _one_path(text.strip())
    return path


def _header_path(text: str) -> str | None:
    token, _ = _one_path(text.strip())
    if token == "/dev/null":
        return None
    if token.startswith("a/") or token.startswith("b/"):
        return token[2:]
    return token


def _one_path(text: str) -> tuple[str, str]:
    if not text.startswith('"'):
        end = text.find(" ")
        if end == -1:
            return text, ""
        return text[:end], text[end + 1 :]
    chars: list[str] = []
    index = 1
    while index < len(text):
        current = text[index]
        if current == '"':
            return "".join(chars), text[index + 1 :]
        if current == "\\" and index + 1 < len(text):
            escaped = text[index + 1]
            if escaped in {"\\", '"'}:
                chars.append(escaped)
                index += 2
                continue
            if escaped == "n":
                chars.append("\n")
                index += 2
                continue
            if escaped == "t":
                chars.append("\t")
                index += 2
                continue
            if escaped.isdigit():
                digits = escaped
                index += 2
                while len(digits) < 3 and index < len(text) and text[index].isdigit():
                    digits += text[index]
                    index += 1
                chars.append(chr(int(digits, 8)))
                continue
        chars.append(current)
        index += 1
    return "".join(chars), ""


def _new_range(line: str) -> LineRange | None:
    header = line.split(" @@", 1)[0]
    marker = header.rfind("+")
    if marker == -1:
        return None
    start_text, _, count_text = header[marker + 1 :].partition(",")
    if not start_text.isdigit():
        return None
    start = int(start_text)
    count = int(count_text) if count_text.isdigit() else 1
    if count == 0:
        if start < 1:
            return None
        return LineRange(start, start)
    return LineRange(start, start + count - 1)
