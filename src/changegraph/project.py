from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from changegraph.analysis.impact import ImpactError, ImpactHop, ImpactReport, impact
from changegraph.graph.builder import build_graph
from changegraph.graph.models import Edge, ProgramGraph
from changegraph.graph.serialization import to_json
from changegraph.integrations.git import (
    acquire,
    changed_symbol_ids,
    checkout_directory,
    compare,
    resolve_comparison,
)
from changegraph.integrations.models import GitAuthError, GitError
from changegraph.parsing.python_parser import parse_source
from changegraph.repository.models import ScanRootError
from changegraph.repository.scanner import find_root, scan
from changegraph.symbols.resolver import resolve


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
class RevisionReport:
    """The diff and the impact of the symbols those lines overlap."""

    before: str
    after: str
    files: tuple[ChangedFile, ...]
    impact: ImpactReport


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
    def open(cls, start: str | Path | None = None) -> Project:
        location = Path.cwd() if start is None else Path(start)
        try:
            root = find_root(location)
        except ScanRootError as exc:
            raise ProjectError(str(exc)) from None
        graph, notices = _load(root)
        return cls(root, graph, notices, label=str(root))

    @classmethod
    def open_link(cls, url: str, *, token: str | None = None) -> Project:
        try:
            checkout = acquire(url, checkout_directory(url), token=token)
        except GitAuthError as exc:
            raise ProjectAuthError(str(exc)) from None
        except GitError as exc:
            raise ProjectError(str(exc)) from None
        project = cls.open(checkout)
        project.label = url.strip()
        return project

    def graph(self) -> ProgramGraph:
        return self._graph

    def graph_json(self) -> str:
        return to_json(self._graph)

    def compare_request(self, spec: str, *, token: str | None = None) -> RevisionReport:
        """Compare two branches, or the two sides of a pull request link."""

        try:
            before, after = resolve_comparison(self.root, spec, token=token)
        except GitAuthError as exc:
            raise ProjectAuthError(str(exc)) from None
        except GitError as exc:
            raise ProjectError(str(exc)) from None
        return self.compare(before, after)

    def compare(self, before: str, after: str) -> RevisionReport:
        try:
            changes = compare(self.root, before, after)
        except GitError as exc:
            raise ProjectError(str(exc)) from None
        symbol_ids = changed_symbol_ids(self._graph, changes)
        try:
            report = impact(self._graph, symbol_ids)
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
        return RevisionReport(before, after, files, report)

    def impact_graph_json(self, report: ImpactReport) -> str:
        return to_json(_impact_graph(self._graph, report))


def _load(root: Path) -> tuple[ProgramGraph, tuple[str, ...]]:
    scanned = scan(root)
    notes = [f"{error.path}: {error.message}" for error in scanned.errors]
    extracts = []
    for source in scanned.files:
        extract = parse_source(source.relative_path, source.text)
        for error in extract.errors:
            place = error.path if error.line is None else f"{error.path}:{error.line}"
            notes.append(f"{place}: {error.message}")
        extracts.append(extract)
    _index, resolutions = resolve(tuple(extracts))
    return build_graph(tuple(extracts), resolutions), tuple(notes)


def _impact_graph(graph: ProgramGraph, report: ImpactReport) -> ProgramGraph:
    wanted = set(report.changed_ids)
    chosen: list[Edge] = []
    for result in report.results:
        wanted.add(result.symbol_id)
        for hop in result.path:
            wanted.add(hop.source_id)
            if hop.target_id is not None:
                wanted.add(hop.target_id)
            wanted.update(hop.candidate_ids)
            edge = _edge_for_hop(graph, hop)
            if edge is not None and edge not in chosen:
                chosen.append(edge)
    nodes = tuple(node for node in graph.nodes if node.id in wanted)
    present = {node.id for node in nodes}
    edges = tuple(edge for edge in chosen if edge.source_id in present)
    return ProgramGraph(nodes, edges)


def _edge_for_hop(graph: ProgramGraph, hop: ImpactHop) -> Edge | None:
    for edge in graph.edges:
        evidence = edge.evidence
        hop_evidence = hop.evidence
        if (
            edge.kind == hop.kind
            and edge.source_id == hop.source_id
            and edge.target_id == hop.target_id
            and edge.candidate_ids == hop.candidate_ids
            and evidence.path == hop_evidence.path
            and evidence.line == hop_evidence.line
            and evidence.method == hop_evidence.method
            and evidence.state == hop_evidence.state
            and evidence.detail == hop_evidence.detail
        ):
            return edge
    return None
