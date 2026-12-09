from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path

from pycartograph.graph.models import Node, ProgramGraph
from pycartograph.integrations.models import (
    FileChange,
    GitAuthError,
    GitError,
    LineRange,
    RemotePullRequest,
)

_GIT_MISSING = (
    "Git is required for this command but was not found on PATH. Install git and try again."
)

_GITHUB_SHORT = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
_GITHUB_NAME = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9]|-(?=[A-Za-z0-9])){0,38}")
_PULL_REQUEST = re.compile(
    r"https?://github\.com/"
    r"(?P<owner>[A-Za-z0-9_.-]+)/"
    r"(?P<repo>[A-Za-z0-9_.-]+?)"
    r"/pull/(?P<number>[0-9]+)/?"
)
_TREE_BRANCH = re.compile(r"https?://github\.com/[^/]+/[^/]+/tree/(?P<branch>.+)")
_API_REPOSITORY = re.compile(
    r"https://api\.github\.com/repos/"
    r"(?P<owner>[A-Za-z0-9_.-]+)/(?P<repo>[A-Za-z0-9_.-]+)"
)
_WEB_REPOSITORY = re.compile(
    r"(?:^|[/@.])github\.com[:/](?P<owner>[A-Za-z0-9_.-]+)/(?P<repo>[A-Za-z0-9_.-]+)"
)
_GITHUB_API = "https://api.github.com/"
_NO_HOOKS = ("-c", "core.hooksPath=/dev/null")


def normalize_repository_url(url: str) -> str:
    text = url.strip()
    if text.startswith(("https://", "http://", "ssh://", "git@", "file://")):
        return text
    if _GITHUB_SHORT.fullmatch(text):
        return f"https://github.com/{text}"
    raise GitError("Enter a repository link, such as https://github.com/owner/name")


def checkout_directory(url: str) -> Path:
    """Return the cache folder for one remote repository.

    Every spelling of one GitHub repository shares a folder: ``owner/name``,
    the HTTPS link, and the SSH address.
    """

    normalized = normalize_repository_url(url)
    found = github_owner_repo(normalized) if _on_github(normalized) else None
    if found is None:
        key = normalized.rstrip("/")
        leaf = key.rsplit("/", 1)[-1].removesuffix(".git")
    else:
        key = f"github.com/{found[0]}/{found[1]}".lower()
        leaf = found[1]
    digest = hashlib.sha256(key.encode()).hexdigest()[:16]
    leaf = re.sub(r"[^A-Za-z0-9._-]", "-", leaf) or "repo"
    configured = os.environ.get("XDG_CACHE_HOME")
    base = Path(configured) if configured else Path.home() / ".cache"
    return base / "pycartograph" / "repos" / f"{leaf}-{digest}"


def acquire(url: str, destination: Path, *, token: str | None = None) -> Path:
    """Clone a repository the caller can see, or update the clone that is already there.

    A GitHub link tries the SSH key already on this machine before HTTPS. The
    token is offered to github.com over HTTPS only.
    """

    destination.parent.mkdir(parents=True, exist_ok=True)
    candidates = _candidate_urls(url)
    for index, candidate in enumerate(candidates):
        try:
            return _acquire_one(candidate, destination, token=_token_for(candidate, token))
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
        _refresh_clone(destination, url, token)
        return destination
    if destination.exists():
        shutil.rmtree(destination)
    try:
        _git(
            ["git", *_NO_HOOKS, "clone", "--quiet", "--", url, str(destination)],
            token=token,
            url=url,
        )
    except GitError:
        if destination.exists():
            shutil.rmtree(destination, ignore_errors=True)
        raise
    return destination


def _refresh_clone(destination: Path, url: str, token: str | None) -> None:
    """Move a cached clone to the remote's current default branch.

    The cache belongs to PyCartograph, so a forced update on the remote replaces
    what is here instead of stopping the refresh.
    """

    place = str(destination)
    _git(
        [
            "git",
            "-C",
            place,
            "fetch",
            "--quiet",
            url,
            "+HEAD:refs/pycartograph/remote-head",
            "+refs/heads/*:refs/remotes/origin/*",
        ],
        token=token,
        url=url,
    )
    _git(
        [
            "git",
            *_NO_HOOKS,
            "-C",
            place,
            "reset",
            "--hard",
            "--quiet",
            "refs/pycartograph/remote-head",
        ]
    )


def resolve_comparison(
    root: str | Path,
    spec: str,
    *,
    token: str | None = None,
) -> tuple[str, str]:
    """Turn two branch names, or one pull request link, into two revisions."""

    text = spec.strip()
    if not text:
        raise GitError("Enter two branches, such as main and impact.")
    pull = _PULL_REQUEST.fullmatch(text)
    if pull is not None:
        return _pull_request_sides(Path(root), pull, token)
    names = [_as_branch_name(part) for part in text.split()]
    if len(names) != 2:
        raise GitError("Enter two branches, such as main and impact.")
    place = Path(root)
    return (
        _branch_revision(place, names[0], token),
        _branch_revision(place, names[1], token),
    )


def _as_branch_name(text: str) -> str:
    """Accept a branch name or a GitHub tree link such as .../tree/main."""

    match = _TREE_BRANCH.fullmatch(text.strip().rstrip("/"))
    if match is None:
        return text.strip()
    return urllib.parse.unquote(match.group("branch"))


def pull_request_identity(spec: str) -> tuple[str, str, int] | None:
    """Return owner, repository, and number when ``spec`` is a pull request link."""

    match = _PULL_REQUEST.fullmatch(spec.strip())
    if match is None:
        return None
    return (
        match.group("owner"),
        match.group("repo").removesuffix(".git"),
        int(match.group("number")),
    )


def github_owner_repo(text: str) -> tuple[str, str] | None:
    """Read ``owner`` and ``name`` from a GitHub link, remote, or API URL."""

    value = text.strip()
    api = _API_REPOSITORY.match(value)
    if api is not None:
        return api.group("owner"), api.group("repo").removesuffix(".git")
    web = _WEB_REPOSITORY.search(value)
    if web is None or web.group("owner") == "repos":
        return None
    return web.group("owner"), web.group("repo").removesuffix(".git")


def origin_github_repository(root: str | Path) -> tuple[str, str]:
    """Return the GitHub repository named by this clone's origin remote."""

    origin = _origin_url(Path(root))
    found = github_owner_repo(origin) if _on_github(origin) else None
    if found is None:
        raise GitError("This folder has no GitHub repository to list pull requests for.")
    return found


def list_authored_pull_requests(
    username: str,
    *,
    token: str | None = None,
) -> tuple[RemotePullRequest, ...]:
    """List open pull requests authored by ``username``."""

    author = username.strip()
    if not author:
        raise GitError("Save a GitHub username with pycartograph config.")
    if _GITHUB_NAME.fullmatch(author) is None:
        raise GitError(f"{author} is not a GitHub username.")
    query = urllib.parse.urlencode({"q": f"author:{author} type:pr is:open", "per_page": "100"})
    url = f"{_GITHUB_API}search/issues?{query}"
    pages = _github_pages(
        url,
        token,
        denied="GitHub did not show those pull requests. A token that can read them is required.",
    )
    found: list[RemotePullRequest] = []
    for page in pages:
        if not isinstance(page, dict) or not isinstance(page.get("items"), list):
            raise GitError("GitHub did not return pull requests.")
        for item in page["items"]:
            pull = _remote_pull(item)
            if pull is not None:
                found.append(pull)
    return tuple(found)


def list_repository_pull_requests(
    owner: str,
    repo: str,
    *,
    token: str | None = None,
) -> tuple[RemotePullRequest, ...]:
    """List open pull requests in one GitHub repository."""

    url = f"{_GITHUB_API}repos/{owner}/{repo}/pulls?state=open&per_page=100"
    pages = _github_pages(
        url,
        token,
        denied="GitHub did not show those pull requests. A token that can read them is required.",
    )
    repository = f"{owner}/{repo}"
    found: list[RemotePullRequest] = []
    for page in pages:
        if not isinstance(page, list):
            raise GitError("GitHub did not return pull requests.")
        for item in page:
            pull = _remote_pull(item, repository=repository)
            if pull is not None:
                found.append(pull)
    return tuple(found)


@contextmanager
def revision_worktree(root: str | Path, revision: str) -> Iterator[Path]:
    """Check out ``revision`` in a temporary worktree, then remove it.

    Hooks are off, so checking out a revision runs nothing from the repository.
    """

    name = _checked_revision(revision)
    place_root = str(root)
    parent = Path(tempfile.mkdtemp(prefix="pycartograph-"))
    place = parent / "tree"
    _quiet_git(["git", "-C", place_root, "worktree", "prune"])
    try:
        _git(
            [
                "git",
                *_NO_HOOKS,
                "-C",
                place_root,
                "worktree",
                "add",
                "--detach",
                "--quiet",
                str(place),
                name,
            ]
        )
        yield place
    finally:
        _quiet_git(["git", "-C", place_root, "worktree", "remove", "--force", str(place)])
        shutil.rmtree(parent, ignore_errors=True)


def compare(
    root: str | Path,
    before: str,
    after: str,
    *,
    from_branch_point: bool = False,
) -> tuple[FileChange, ...]:
    """Diff two revisions.

    With ``from_branch_point`` the diff starts where ``after`` split from
    ``before``, which is what a pull request shows. Commits that landed on
    ``before`` later are not counted as part of ``after``.
    """

    older = _checked_revision(before)
    newer = _checked_revision(after)
    span = [f"{older}...{newer}"] if from_branch_point else [older, newer]
    completed = _run(
        [
            "git",
            "-C",
            str(root),
            "diff",
            "--unified=0",
            "--no-color",
            "--find-renames",
            "--no-ext-diff",
            "--no-textconv",
            *span,
        ],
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


def _checked_revision(name: str) -> str:
    """Refuse a name Git would read as an option, or one with spaces or control bytes."""

    text = name.strip()
    if (
        not text
        or text.startswith("-")
        or any(ord(char) < 0x21 or ord(char) == 0x7F for char in text)
    ):
        raise GitError(f"{name!r} is not a branch or revision name.")
    return text


def _branch_revision(root: Path, name: str, token: str | None) -> str:
    branch = _checked_revision(name)
    for candidate in (branch, f"origin/{branch}"):
        if _revision_exists(root, candidate):
            return candidate
    return _fetch_branch(root, branch, token)


def _fetch_branch(root: Path, branch: str, token: str | None) -> str:
    origin = _origin_url(root)
    tracking = f"origin/{branch}"
    try:
        _git(
            [
                "git",
                "-C",
                str(root),
                "fetch",
                "--quiet",
                "origin",
                f"+refs/heads/{branch}:refs/remotes/{tracking}",
            ],
            token=_token_for(origin, token),
            url=origin or None,
        )
    except GitAuthError:
        raise
    except GitError as exc:
        if "couldn't find remote ref" in str(exc).lower():
            raise GitError(f"No branch named {branch}.") from None
        raise
    if _revision_exists(root, tracking):
        return tracking
    raise GitError(f"No branch named {branch}.")


def _pull_request_sides(
    root: Path,
    pull: re.Match[str],
    token: str | None,
) -> tuple[str, str]:
    owner = pull.group("owner")
    repo = pull.group("repo").removesuffix(".git")
    number = pull.group("number")
    base = _checked_revision(_pull_request_base(owner, repo, number, token))
    head = f"refs/pycartograph/pr/{number}"
    origin = _origin_url(root)
    _git(
        [
            "git",
            "-C",
            str(root),
            "fetch",
            "--quiet",
            "origin",
            f"+refs/pull/{number}/head:{head}",
            f"+refs/heads/{base}:refs/remotes/origin/{base}",
        ],
        token=_token_for(origin, token),
        url=origin or f"https://github.com/{owner}/{repo}",
    )
    if not _revision_exists(root, head):
        raise GitError(f"Pull request {number} has no head commit in this clone.")
    return f"origin/{base}", head


def _pull_request_base(owner: str, repo: str, number: str, token: str | None) -> str:
    try:
        return _read_pull_request_base(owner, repo, number, None)
    except GitAuthError:
        if not token:
            raise
        return _read_pull_request_base(owner, repo, number, token)


def _read_pull_request_base(owner: str, repo: str, number: str, token: str | None) -> str:
    url = f"{_GITHUB_API}repos/{owner}/{repo}/pulls/{number}"
    payload, _link = _github_json(
        url,
        token,
        denied="GitHub did not show that pull request. A token that can read it is required.",
    )
    base = payload.get("base", {}).get("ref") if isinstance(payload, dict) else None
    if not isinstance(base, str) or not base:
        raise GitError(f"Pull request {number} has no base branch.")
    return base


def _github_pages(url: str, token: str | None, *, denied: str) -> list[object]:
    try:
        return _read_pages(url, None, denied=denied)
    except GitAuthError:
        if not token:
            raise
        return _read_pages(url, token, denied=denied)


def _read_pages(url: str, token: str | None, *, denied: str) -> list[object]:
    pages: list[object] = []
    next_url: str | None = url
    for _page in range(10):
        if next_url is None:
            break
        payload, link = _github_json(next_url, token, denied=denied)
        pages.append(payload)
        next_url = _next_page(link)
    return pages


def _github_json(url: str, token: str | None, *, denied: str) -> tuple[object, str]:
    if not url.startswith(_GITHUB_API):
        raise GitError("Refusing to send a GitHub request outside api.github.com.")
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "pycartograph",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            payload = json.loads(response.read().decode("utf-8"))
            link = response.headers.get("Link", "")
    except urllib.error.HTTPError as exc:
        if _rate_limited(exc):
            if token:
                raise GitError("GitHub's request limit was reached. Try again later.") from None
            raise GitAuthError(
                "GitHub's limit for requests without a token was reached. "
                "A token raises that limit."
            ) from None
        if exc.code in {401, 403, 404}:
            raise GitAuthError(denied) from None
        raise GitError(f"GitHub answered with status {exc.code}.") from None
    except urllib.error.URLError:
        raise GitError("Could not reach GitHub.") from None
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise GitError("GitHub returned something that is not JSON.") from None
    if not isinstance(link, str):
        link = ""
    return payload, link


def _rate_limited(exc: urllib.error.HTTPError) -> bool:
    if exc.code not in {403, 429}:
        return False
    headers = exc.headers
    return headers is not None and headers.get("X-RateLimit-Remaining") == "0"


def _next_page(link: str) -> str | None:
    for part in link.split(","):
        if 'rel="next"' not in part:
            continue
        start = part.find("<")
        end = part.find(">")
        if start == -1 or end == -1:
            continue
        candidate = part[start + 1 : end]
        if candidate.startswith(_GITHUB_API):
            return candidate
    return None


def _remote_pull(item: object, repository: str | None = None) -> RemotePullRequest | None:
    if not isinstance(item, dict):
        return None
    number = item.get("number")
    title = item.get("title")
    url = item.get("html_url")
    state = item.get("state")
    user = item.get("user")
    author = user.get("login") if isinstance(user, dict) else None
    if repository is None:
        repository = _item_repository(item)
    if (
        not isinstance(number, int)
        or not isinstance(title, str)
        or not isinstance(url, str)
        or not isinstance(author, str)
        or not isinstance(state, str)
        or not isinstance(repository, str)
    ):
        return None
    return RemotePullRequest(number, title, url, repository, author, state)


def _item_repository(item: dict[str, object]) -> str | None:
    repo_url = item.get("repository_url")
    if isinstance(repo_url, str):
        found = github_owner_repo(repo_url)
        if found is not None:
            return f"{found[0]}/{found[1]}"
    base = item.get("base")
    if isinstance(base, dict):
        repo = base.get("repo")
        if isinstance(repo, dict) and isinstance(repo.get("full_name"), str):
            return repo["full_name"]
    return None


def _revision_exists(root: Path, revision: str) -> bool:
    try:
        name = _checked_revision(revision)
    except GitError:
        return False
    completed = _run(
        ["git", "-C", str(root), "rev-parse", "--verify", "--quiet", f"{name}^{{commit}}"],
        env=_git_env(None),
    )
    return completed.returncode == 0


def _origin_url(root: Path) -> str:
    completed = _run(
        ["git", "-C", str(root), "remote", "get-url", "origin"],
        env=_git_env(None),
    )
    return completed.stdout.strip() if completed.returncode == 0 else ""


def _on_github(url: str) -> bool:
    if url.startswith("git@github.com:"):
        return True
    return (urllib.parse.urlsplit(url).hostname or "").lower() == "github.com"


def _token_for(url: str, token: str | None) -> str | None:
    """Offer the GitHub token to github.com over HTTPS and to nothing else."""

    if not token:
        return None
    if urllib.parse.urlsplit(url).scheme != "https" or not _on_github(url):
        return None
    return token


def _run(args: list[str], *, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    """Run a git command, turning a missing or unrunnable executable into ``GitError``."""

    try:
        return subprocess.run(args, capture_output=True, text=True, check=False, env=env)
    except (FileNotFoundError, PermissionError) as exc:
        raise GitError(_GIT_MISSING) from exc


def _git(args: list[str], *, token: str | None = None, url: str | None = None) -> None:
    completed = _run(args, env=_git_env(token))
    if completed.returncode == 0:
        return
    message = completed.stderr.strip() or "git failed"
    if url is not None and _auth_failure(url, message):
        raise GitAuthError(message)
    raise GitError(message)


def _quiet_git(args: list[str]) -> None:
    try:
        subprocess.run(args, capture_output=True, text=True, check=False, env=_git_env(None))
    except (FileNotFoundError, PermissionError):
        pass


def _has_commit(destination: Path) -> bool:
    if not (destination / ".git").is_dir():
        return False
    completed = _run(
        ["git", "-C", str(destination), "rev-parse", "--verify", "HEAD"],
        env=_git_env(None),
    )
    return completed.returncode == 0


def _git_env(token: str | None) -> dict[str, str]:
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    env["GIT_TERMINAL_PROMPT"] = "0"
    if token:
        env["PYCARTOGRAPH_GITHUB_TOKEN"] = token
        env["GIT_ASKPASS"] = str(_askpass_program())
        env["GIT_CONFIG_COUNT"] = "1"
        env["GIT_CONFIG_KEY_0"] = "credential.helper"
        env["GIT_CONFIG_VALUE_0"] = ""
    return env


def _askpass_program() -> Path:
    configured = os.environ.get("XDG_CACHE_HOME")
    base = Path(configured) if configured else Path.home() / ".cache"
    path = base / "pycartograph" / "askpass.sh"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.parent.chmod(0o700)
    path.write_text(
        "#!/bin/sh\n"
        'case "$1" in\n'
        '  *[Uu]sername*) printf "%s\\n" "x-access-token" ;;\n'
        '  *) printf "%s\\n" "$PYCARTOGRAPH_GITHUB_TOKEN" ;;\n'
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
