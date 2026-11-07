"""Change-impact analysis.

Input:  a program graph and one or more changed symbol ids.
Output: an impact report.

The walk follows ``IMPORTS``, ``CALLS``, and ``INHERITS`` backward. ``CONTAINS``
is not a dependency. A resolved path of one hop is direct. A longer resolved
path is transitive. A path that uses a candidate edge, and every unresolved
dependency edge in the graph, is uncertain. An uncertain result is not a
finding that the change is safe, and a symbol with no result has no known
impact in the model.

May import: ``graph.models`` and the standard library.
Must not import: ``repository``, ``parsing``, ``symbols``, or ``integrations``.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from changegraph.graph.models import Edge, EdgeKind, Evidence, ProgramGraph

ImpactClass = Literal["direct", "transitive", "uncertain"]


class ImpactError(ValueError):
    """Impact could not be computed."""


@dataclass(frozen=True, slots=True)
class ImpactHop:
    """One dependency edge on the path back to a changed symbol."""

    kind: EdgeKind
    source_id: str
    target_id: str | None
    candidate_ids: tuple[str, ...]
    evidence: Evidence


@dataclass(frozen=True, slots=True)
class Impact:
    """One affected symbol and the path that explains it.

    ``changed_id`` is ``None`` when the path is an unresolved edge. That edge
    names no target, so it is not tied to one changed symbol.
    """

    symbol_id: str
    classification: ImpactClass
    changed_id: str | None
    path: tuple[ImpactHop, ...]


@dataclass(frozen=True, slots=True)
class ImpactReport:
    """Impact of the given symbols. Results stay in discovery order."""

    changed_ids: tuple[str, ...]
    results: tuple[Impact, ...]


def impact(
    graph: ProgramGraph,
    changed_ids: Sequence[str],
    *,
    kinds: Sequence[EdgeKind] | None = None,
    max_depth: int | None = None,
) -> ImpactReport:


    if max_depth is not None and max_depth < 0:
        raise ImpactError("depth must be zero or greater")
    selected = _selected_kinds(kinds)
    unique = _unique(changed_ids)
    missing = [symbol_id for symbol_id in unique if graph.node(symbol_id) is None]
    if missing:
        raise ImpactError(f"unknown symbol: {missing[0]}")
    if not unique:
        return ImpactReport((), ())

    results: list[Impact] = []
    used: set[Edge] = set()
    certain_path: dict[str, tuple[ImpactHop, ...]] = {}
    certain_origin: dict[str, str] = {symbol_id: symbol_id for symbol_id in unique}
    certain_order = list(unique)
    _walk_resolved(
        graph,
        selected,
        max_depth,
        certain_order,
        certain_path,
        certain_origin,
        used,
        results,
    )
    _walk_uncertain(
        graph,
        selected,
        max_depth,
        certain_order,
        certain_path,
        certain_origin,
        used,
        results,
    )
    _unresolved_edges(graph, selected, max_depth, used, results)
    return ImpactReport(tuple(unique), tuple(results))


def _walk_resolved(
    graph: ProgramGraph,
    kinds: tuple[EdgeKind, ...],
    max_depth: int | None,
    certain_order: list[str],
    certain_path: dict[str, tuple[ImpactHop, ...]],
    certain_origin: dict[str, str],
    used: set[Edge],
    results: list[Impact],
) -> None:
    seen = set(certain_order)
    queue: deque[str] = deque(certain_order)
    while queue:
        current = queue.popleft()
        base = certain_path.get(current, ())
        origin = certain_origin[current]
        for edge in graph.edges_to(current):
            if not _resolved_into(edge, current, kinds) or edge in used:
                continue
            hop = _hop(edge)
            path = (hop,) + base
            if _too_deep(path, max_depth):
                used.add(edge)
                continue
            used.add(edge)
            if edge.source_id == current:
                _add(results, current, _class_for(path, uncertain=False), origin, path)
                continue
            if edge.source_id in seen:
                continue
            seen.add(edge.source_id)
            certain_path[edge.source_id] = path
            certain_origin[edge.source_id] = origin
            certain_order.append(edge.source_id)
            _add(results, edge.source_id, _class_for(path, uncertain=False), origin, path)
            queue.append(edge.source_id)


def _walk_uncertain(
    graph: ProgramGraph,
    kinds: tuple[EdgeKind, ...],
    max_depth: int | None,
    certain_order: list[str],
    certain_path: dict[str, tuple[ImpactHop, ...]],
    certain_origin: dict[str, str],
    used: set[Edge],
    results: list[Impact],
) -> None:
    uncertain_path: dict[str, tuple[ImpactHop, ...]] = {}
    uncertain_origin: dict[str, str] = {}
    queue: deque[str] = deque(certain_order)
    seen = set(certain_order)
    while queue:
        current = queue.popleft()
        if current in uncertain_path:
            base = uncertain_path[current]
            origin = uncertain_origin[current]
            through_gap = True
        else:
            base = certain_path.get(current, ())
            origin = certain_origin[current]
            through_gap = False
        for edge in graph.edges_to(current):
            if edge in used or edge.kind not in kinds:
                continue
            if not _candidate_or_later_resolved(edge, current, through_gap):
                continue
            hop = _hop(edge)
            path = (hop,) + base
            if _too_deep(path, max_depth):
                used.add(edge)
                continue
            used.add(edge)
            source = edge.source_id
            if source == current or source in seen:
                _add(results, source, "uncertain", origin, path)
                continue
            seen.add(source)
            uncertain_path[source] = path
            uncertain_origin[source] = origin
            _add(results, source, "uncertain", origin, path)
            queue.append(source)


def _unresolved_edges(
    graph: ProgramGraph,
    kinds: tuple[EdgeKind, ...],
    max_depth: int | None,
    used: set[Edge],
    results: list[Impact],
) -> None:
    if max_depth == 0:
        return
    for edge in graph.edges:
        if edge in used or edge.kind not in kinds or edge.evidence.state != "unresolved":
            continue
        used.add(edge)
        _add(results, edge.source_id, "uncertain", None, (_hop(edge),))


def _resolved_into(edge: Edge, node_id: str, kinds: tuple[EdgeKind, ...]) -> bool:
    return edge.kind in kinds and edge.evidence.state == "resolved" and edge.target_id == node_id


def _candidate_or_later_resolved(edge: Edge, node_id: str, through_gap: bool) -> bool:
    state = edge.evidence.state
    if state == "candidate":
        return node_id in edge.candidate_ids
    if state == "resolved" and through_gap:
        return edge.target_id == node_id
    return False


def _hop(edge: Edge) -> ImpactHop:
    return ImpactHop(
        edge.kind,
        edge.source_id,
        edge.target_id,
        edge.candidate_ids,
        edge.evidence,
    )


def _add(
    results: list[Impact],
    symbol_id: str,
    classification: ImpactClass,
    changed_id: str | None,
    path: tuple[ImpactHop, ...],
) -> None:
    results.append(Impact(symbol_id, classification, changed_id, path))


def _class_for(path: tuple[ImpactHop, ...], *, uncertain: bool) -> ImpactClass:
    if uncertain:
        return "uncertain"
    if len(path) == 1:
        return "direct"
    return "transitive"


def _too_deep(path: tuple[ImpactHop, ...], max_depth: int | None) -> bool:
    return max_depth is not None and len(path) > max_depth


def _selected_kinds(kinds: Sequence[EdgeKind] | None) -> tuple[EdgeKind, ...]:
    dependency = ("IMPORTS", "CALLS", "INHERITS")
    if kinds is None:
        return dependency
    chosen = tuple(kinds)
    for kind in chosen:
        if kind not in dependency:
            raise ImpactError(f"impact does not walk {kind}")
    return chosen


def _unique(changed_ids: Sequence[str]) -> tuple[str, ...]:
    seen: set[str] = set()
    ordered: list[str] = []
    for symbol_id in changed_ids:
        if symbol_id in seen:
            continue
        seen.add(symbol_id)
        ordered.append(symbol_id)
    return tuple(ordered)
