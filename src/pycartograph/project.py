from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from pycartograph.analysis.impact import ImpactError, ImpactHop, ImpactReport, impact
from pycartograph.graph.builder import build_graph
from pycartograph.graph.models import Edge, ProgramGraph
from pycartograph.graph.serialization import to_json
from pycartograph.integrations.git import (
    acquire,
    changed_symbol_ids,
    checkout_directory,
    compare,
    github_owner_repo,
    list_authored_pull_requests,
    list_repository_pull_requests,
    origin_github_repository,
    pull_request_identity,
    resolve_comparison,
    revision_worktree,
)
from pycartograph.integrations.models import GitAuthError, GitError, RemotePullRequest
from pycartograph.parsing.python_parser import absolute_imports, import_module_names, parse_source
from pycartograph.repository.models import ScanOptions, ScanRootError
from pycartograph.repository.scanner import find_root, scan
from pycartograph.symbols.resolver import resolve

Progress = Callable[[str], None]
"""Receives a short sentence each time a long task starts a new stage."""


class ProjectError(ValueError):
    """The repository could not be opened or compared."""


class ProjectAuthError(ProjectError):
    """The repository link needs credentials before it can be cloned."""


@dataclass(frozen=True, slots=True)
class ChangedFile:
    """One path from the diff, with inclusive line ranges from the later revision."""

    path: str
    status: str
    ranges: tuple[tuple[int, int], ...]


@dataclass(frozen=True, slots=True)
class PullRequest:
    """One open pull request the caller can select."""

    number: int
    title: str
    url: str
    repository: str
    author: str
    state: str


@dataclass(frozen=True, slots=True)
class RevisionReport:
    """The diff and the impact of the symbols those lines overlap.

    ``graph`` is the program graph of the later revision. Line numbers in the
    diff belong to that revision.
    """

    before: str
    after: str
    files: tuple[ChangedFile, ...]
    impact: ImpactReport
    graph: ProgramGraph
    pull_number: int | None = None
    pull_url: str = ""
    pull_repository: str = ""


class Project:
    """A repository that has already been read into one program graph."""

    def __init__(
        self,
        root: Path,
        graph: ProgramGraph,
        notices: tuple[str, ...],
        label: str = "",
    ) -> None:
        self.root = root
        self.notices = notices
        self.label = label or str(root)
        self._graph = graph

    @classmethod
    def open(
        cls,
        start: str | Path | None = None,
        *,
        progress: Progress | None = None,
    ) -> Project:
        location = Path.cwd() if start is None else Path(start)
        try:
            root = find_root(location)
        except ScanRootError as exc:
            raise ProjectError(str(exc)) from None
        graph, notices = _load(root, progress=progress)
        return cls(root, graph, notices, label=str(root))

    @classmethod
    def open_link(
        cls,
        url: str,
        *,
        token: str | None = None,
        progress: Progress | None = None,
    ) -> Project:
        _say(progress, f"Cloning or updating {url.strip()}")
        try:
            checkout = acquire(url, checkout_directory(url), token=token)
        except GitAuthError as exc:
            raise ProjectAuthError(str(exc)) from None
        except GitError as exc:
            raise ProjectError(str(exc)) from None
        project = cls.open(checkout, progress=progress)
        project.label = url.strip()
        return project

    def graph(self) -> ProgramGraph:
        return self._graph

    def graph_json(self) -> str:
        return to_json(self._graph)

    def github_repository(self) -> tuple[str, str]:
        """Return the owner and name of the GitHub repository this project reads."""

        found = github_owner_repo(self.label)
        if found is not None:
            return found
        try:
            return origin_github_repository(self.root)
        except GitError as exc:
            raise ProjectError(str(exc)) from None

    @classmethod
    def authored_pull_requests(
        cls,
        username: str,
        *,
        token: str | None = None,
    ) -> tuple[PullRequest, ...]:
        """List open pull requests authored by the configured GitHub username."""

        try:
            found = list_authored_pull_requests(username, token=token)
        except GitAuthError as exc:
            raise ProjectAuthError(str(exc)) from None
        except GitError as exc:
            raise ProjectError(str(exc)) from None
        return _public_pulls(found)

    def repository_pull_requests(self, *, token: str | None = None) -> tuple[PullRequest, ...]:
        """List open pull requests in this project's GitHub repository."""

        owner, repo = self.github_repository()
        try:
            found = list_repository_pull_requests(owner, repo, token=token)
        except GitAuthError as exc:
            raise ProjectAuthError(str(exc)) from None
        except GitError as exc:
            raise ProjectError(str(exc)) from None
        return _public_pulls(found)

    def compare_request(
        self,
        spec: str,
        *,
        token: str | None = None,
        progress: Progress | None = None,
    ) -> RevisionReport:
        """Compare two branches, or the two sides of a pull request link.

        The diff starts where the later side split from the earlier one, the
        way GitHub shows a pull request.
        """

        identity = pull_request_identity(spec)
        if identity is None:
            _say(progress, "Finding the two branches")
        else:
            _say(progress, f"Fetching pull request {identity[2]}")
        try:
            before, after = resolve_comparison(self.root, spec, token=token)
        except GitAuthError as exc:
            raise ProjectAuthError(str(exc)) from None
        except GitError as exc:
            raise ProjectError(str(exc)) from None
        report = self.compare(before, after, from_branch_point=True, progress=progress)
        if identity is None:
            return report
        owner, repo, number = identity
        return RevisionReport(
            report.before,
            report.after,
            report.files,
            report.impact,
            report.graph,
            pull_number=number,
            pull_url=spec.strip(),
            pull_repository=f"{owner}/{repo}",
        )

    def impact_pull_request(
        self,
        spec: str,
        *,
        token: str | None = None,
        progress: Progress | None = None,
    ) -> RevisionReport:
        """Compare a pull request using the graph of its head revision."""

        project = self.for_pull_request(spec, token=token, progress=progress)
        return project.compare_request(spec, token=token, progress=progress)

    def compare(
        self,
        before: str,
        after: str,
        *,
        from_branch_point: bool = False,
        progress: Progress | None = None,
    ) -> RevisionReport:
        """Diff two revisions and walk the impact in the graph of ``after``.

        By default the diff is exact: everything that differs between the two
        revisions. ``from_branch_point`` limits it to what ``after`` added
        since it split from ``before``.
        """

        _say(progress, f"Comparing {before} with {after}")
        try:
            changes = compare(self.root, before, after, from_branch_point=from_branch_point)
        except GitError as exc:
            raise ProjectError(str(exc)) from None
        _say(progress, f"Checking out {after}")
        try:
            with revision_worktree(self.root, after) as place:
                graph, _notes = _load(place, discover=False, progress=progress)
        except (GitError, ScanRootError) as exc:
            raise ProjectError(str(exc)) from None
        _say(progress, "Walking the impact")
        symbol_ids = changed_symbol_ids(graph, changes)
        try:
            report = impact(graph, symbol_ids)
        except ImpactError as exc:
            raise ProjectError(str(exc)) from None
        files = tuple(
            ChangedFile(
                change.path,
                change.status,
                tuple((item.start, item.end) for item in change.ranges),
            )
            for change in changes
        )
        return RevisionReport(before, after, files, report, graph)

    def revision_graph_json(self, report: RevisionReport) -> str:
        """Write the whole graph of the later revision in ``report``."""

        return to_json(report.graph)

    def impact_graph_json(self, report: RevisionReport) -> str:
        """Write the impact subgraph with a mark on each changed or affected symbol."""

        graph = _impact_graph(report.graph, report.impact)
        payload = json.loads(to_json(graph))
        changed = set(report.impact.changed_ids)
        classes: dict[str, str] = {}
        for result in report.impact.results:
            classes.setdefault(result.symbol_id, result.classification)
        for node in payload["nodes"]:
            symbol_id = node["id"]
            if symbol_id in changed:
                node["mark"] = "changed"
            elif symbol_id in classes:
                node["mark"] = classes[symbol_id]
        if report.pull_url:
            payload["pull_request"] = {
                "number": report.pull_number,
                "url": report.pull_url,
                "repository": report.pull_repository,
                "base": report.before,
                "head": report.after,
            }
        return json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False) + "\n"

    def for_pull_request(
        self,
        spec: str,
        *,
        token: str | None = None,
        progress: Progress | None = None,
    ) -> Project:
        """Return this project when it reads the pull request's repository, else open that one."""

        identity = pull_request_identity(spec)
        if identity is None:
            raise ProjectError(
                "Enter a pull request link, such as https://github.com/owner/name/pull/18."
            )
        owner, repo, _number = identity
        try:
            current = self.github_repository()
        except ProjectError:
            current = None
        if current == (owner, repo):
            return self
        return Project.open_link(
            f"https://github.com/{owner}/{repo}",
            token=token,
            progress=progress,
        )


def _public_pulls(found: tuple[RemotePullRequest, ...]) -> tuple[PullRequest, ...]:
    return tuple(
        PullRequest(
            item.number,
            item.title,
            item.url,
            item.repository,
            item.author,
            item.state,
        )
        for item in found
    )


def _say(progress: Progress | None, message: str) -> None:
    if progress is not None:
        progress(message)


def _load(
    root: Path,
    *,
    discover: bool = True,
    progress: Progress | None = None,
) -> tuple[ProgramGraph, tuple[str, ...]]:
    _say(progress, "Reading the files")
    scanned = scan(root, ScanOptions(discover_root=discover))
    notes = [f"{error.path}: {error.message}" for error in scanned.errors]
    _say(progress, f"Parsing {len(scanned.files)} Python files")
    # Parse with path names first, then rename the files the code itself
    # imports under another name (such as ``pkg.mod`` for src/pkg/mod.py).
    first = {
        source.relative_path: parse_source(source.relative_path, source.text)
        for source in scanned.files
    }
    names = import_module_names(first, absolute_imports(first.values()))
    extracts = []
    for source in scanned.files:
        extract = first[source.relative_path]
        name = names[source.relative_path]
        if name != extract.module_name:
            extract = parse_source(source.relative_path, source.text, name)
        for error in extract.errors:
            place = error.path if error.line is None else f"{error.path}:{error.line}"
            notes.append(f"{place}: {error.message}")
        extracts.append(extract)
    _say(progress, "Resolving names")
    _index, resolutions = resolve(tuple(extracts))
    _say(progress, "Building the graph")
    return build_graph(tuple(extracts), resolutions), tuple(notes)


_EdgeKey = tuple[object, ...]


def _impact_graph(graph: ProgramGraph, report: ImpactReport) -> ProgramGraph:
    edges_by_key: dict[_EdgeKey, Edge] = {}
    for edge in graph.edges:
        edges_by_key.setdefault(_edge_key(edge), edge)
    wanted = set(report.changed_ids)
    chosen: dict[_EdgeKey, Edge] = {}
    for result in report.results:
        wanted.add(result.symbol_id)
        for hop in result.path:
            wanted.add(hop.source_id)
            if hop.target_id is not None:
                wanted.add(hop.target_id)
            wanted.update(hop.candidate_ids)
            key = _edge_key(hop)
            edge = edges_by_key.get(key)
            if edge is not None:
                chosen.setdefault(key, edge)
    nodes = tuple(node for node in graph.nodes if node.id in wanted)
    present = {node.id for node in nodes}
    edges = tuple(edge for edge in chosen.values() if edge.source_id in present)
    return ProgramGraph(nodes, edges)


def _edge_key(item: Edge | ImpactHop) -> _EdgeKey:
    evidence = item.evidence
    return (
        item.kind,
        item.source_id,
        item.target_id,
        item.candidate_ids,
        evidence.path,
        evidence.line,
        evidence.method,
        evidence.state,
        evidence.detail,
    )
