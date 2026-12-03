"""Graph data model.

A node id has the form ``module.path::kind::name``, for example
``src.auth::function::validate_token``. The kind word is ``module``, ``class``,
``function``, or ``method``. Edge kinds are the uppercase names ``CONTAINS``,
``IMPORTS``, ``CALLS``, and ``INHERITS``.

``CONTAINS`` points from a container to the definition inside it. The other
edges point from the dependent symbol to the symbol it depends on. Impact
analysis walks those edges backward.

May import: the standard library only.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from typing import Literal

NodeKind = Literal["module", "class", "function", "method"]
EdgeKind = Literal["CONTAINS", "IMPORTS", "CALLS", "INHERITS"]
ResolutionState = Literal["resolved", "candidate", "unresolved"]

NODE_KINDS = frozenset({"module", "class", "function", "method"})
EDGE_KINDS = frozenset({"CONTAINS", "IMPORTS", "CALLS", "INHERITS"})
RESOLUTION_STATES = frozenset({"resolved", "candidate", "unresolved"})


class GraphError(ValueError):
    """A graph could not be built or loaded."""


@dataclass(frozen=True, slots=True)
class Node:
    """One module, class, function, or method.

    Lines are 1-based and columns are 0-based, matching the parser.
    """

    id: str
    kind: NodeKind
    name: str
    qualified_name: str
    path: str
    start_line: int
    start_col: int
    end_line: int
    end_col: int
    is_async: bool = False
    is_entrypoint: bool = False
    # Recorded verbatim from the AST / docstring; empty when not present.
    signature: str = ""
    doc: str = ""


@dataclass(frozen=True, slots=True)
class Evidence:
    """Why an edge is in the graph.

    ``method`` names the rule that produced the edge, such as ``syntax`` or
    ``imported-name``. ``state`` is ``resolved``, ``candidate``, or
    ``unresolved``. ``detail`` is empty when there is nothing extra to say.
    """

    path: str
    line: int
    method: str
    state: ResolutionState
    detail: str = ""


@dataclass(frozen=True, slots=True)
class Edge:
    """A directed relationship.

    A resolved edge sets ``target_id`` and leaves ``candidate_ids`` empty. A
    candidate edge leaves ``target_id`` empty and lists one or more plausible
    targets. An unresolved edge sets neither.
    """

    kind: EdgeKind
    source_id: str
    target_id: str | None
    candidate_ids: tuple[str, ...]
    evidence: Evidence


@dataclass(frozen=True, slots=True)
class GraphStats:
    """Counts for inspection. Pairs are sorted by name."""

    node_count: int
    edge_count: int
    nodes_by_kind: tuple[tuple[str, int], ...]
    edges_by_kind: tuple[tuple[str, int], ...]
    edges_by_state: tuple[tuple[str, int], ...]


@dataclass(frozen=True, slots=True)
class ProgramGraph:
    """The nodes and edges of one repository snapshot."""

    nodes: tuple[Node, ...]
    edges: tuple[Edge, ...]
    _by_id: dict[str, Node] = field(init=False, repr=False, compare=False)
    _by_name: dict[str, tuple[Node, ...]] = field(init=False, repr=False, compare=False)
    _outgoing: dict[str, tuple[Edge, ...]] = field(init=False, repr=False, compare=False)
    _incoming: dict[str, tuple[Edge, ...]] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        by_id: dict[str, Node] = {}
        by_name: dict[str, list[Node]] = defaultdict(list)
        for node in self.nodes:
            if node.kind not in NODE_KINDS:
                raise GraphError(f"unknown node kind: {node.kind}")
            if node.id in by_id:
                raise GraphError(f"duplicate node id: {node.id}")
            by_id[node.id] = node
            by_name[node.qualified_name].append(node)

        outgoing: dict[str, list[Edge]] = defaultdict(list)
        incoming: dict[str, list[Edge]] = defaultdict(list)
        for edge in self.edges:
            _check_edge(edge, by_id)
            outgoing[edge.source_id].append(edge)
            if edge.target_id is not None:
                incoming[edge.target_id].append(edge)
            for candidate_id in edge.candidate_ids:
                incoming[candidate_id].append(edge)

        object.__setattr__(self, "_by_id", by_id)
        object.__setattr__(
            self,
            "_by_name",
            {name: tuple(nodes) for name, nodes in by_name.items()},
        )
        object.__setattr__(
            self,
            "_outgoing",
            {node_id: tuple(items) for node_id, items in outgoing.items()},
        )
        object.__setattr__(
            self,
            "_incoming",
            {node_id: tuple(items) for node_id, items in incoming.items()},
        )

    def node(self, node_id: str) -> Node | None:
        return self._by_id.get(node_id)

    def nodes_named(self, qualified_name: str) -> tuple[Node, ...]:
        return self._by_name.get(qualified_name, ())

    def edges_from(self, node_id: str, kind: EdgeKind | None = None) -> tuple[Edge, ...]:
        return _filter_kind(self._outgoing.get(node_id, ()), kind)

    def edges_to(self, node_id: str, kind: EdgeKind | None = None) -> tuple[Edge, ...]:
        return _filter_kind(self._incoming.get(node_id, ()), kind)

    def stats(self) -> GraphStats:
        nodes_by_kind: dict[str, int] = defaultdict(int)
        edges_by_kind: dict[str, int] = defaultdict(int)
        edges_by_state: dict[str, int] = defaultdict(int)
        for node in self.nodes:
            nodes_by_kind[node.kind] += 1
        for edge in self.edges:
            edges_by_kind[edge.kind] += 1
            edges_by_state[edge.evidence.state] += 1
        return GraphStats(
            node_count=len(self.nodes),
            edge_count=len(self.edges),
            nodes_by_kind=tuple(sorted(nodes_by_kind.items())),
            edges_by_kind=tuple(sorted(edges_by_kind.items())),
            edges_by_state=tuple(sorted(edges_by_state.items())),
        )


def _filter_kind(edges: tuple[Edge, ...], kind: EdgeKind | None) -> tuple[Edge, ...]:
    if kind is None:
        return edges
    if kind not in EDGE_KINDS:
        raise GraphError(f"unknown edge kind: {kind}")
    return tuple(edge for edge in edges if edge.kind == kind)


def _check_edge(edge: Edge, by_id: dict[str, Node]) -> None:
    if edge.kind not in EDGE_KINDS:
        raise GraphError(f"unknown edge kind: {edge.kind}")
    if edge.evidence.state not in RESOLUTION_STATES:
        raise GraphError(f"unknown resolution state: {edge.evidence.state}")
    _require_endpoint(edge.source_id, by_id, "edge source")
    state = edge.evidence.state
    if state == "resolved":
        if edge.target_id is None or edge.candidate_ids:
            raise GraphError(f"resolved {edge.kind} edge must name one target")
        _require_endpoint(edge.target_id, by_id, "edge target")
    elif state == "candidate":
        if edge.target_id is not None or not edge.candidate_ids:
            raise GraphError(f"candidate {edge.kind} edge must name its plausible targets")
        if len(set(edge.candidate_ids)) != len(edge.candidate_ids):
            raise GraphError(f"candidate {edge.kind} edge repeats a target")
        for candidate_id in edge.candidate_ids:
            _require_endpoint(candidate_id, by_id, "edge candidate")
    elif edge.target_id is not None or edge.candidate_ids:
        raise GraphError(f"unresolved {edge.kind} edge must not name a target")


def _require_endpoint(node_id: str, by_id: dict[str, Node], role: str) -> None:
    if node_id not in by_id:
        raise GraphError(f"{role} does not exist: {node_id}")
