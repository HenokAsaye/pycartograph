from __future__ import annotations

from collections.abc import Sequence

from changegraph.graph.models import Edge, EdgeKind, Evidence, GraphError, Node, ProgramGraph
from changegraph.symbols.models import Definition, ModuleExtract, Resolution, SymbolRef


def _edge_kind(kind: str) -> EdgeKind:
    if kind == "import":
        return "IMPORTS"
    if kind == "call":
        return "CALLS"
    if kind == "inherits":
        return "INHERITS"
    raise GraphError(f"unknown resolution kind: {kind}")


def build_graph(
    extracts: Sequence[ModuleExtract],
    resolutions: Sequence[Resolution] = (),
) -> ProgramGraph:
    """Build a graph from extracts and resolution records.

    Resolution edges keep the order they were given. ``CONTAINS`` edges follow
    source order. A syntax-error extract with no definitions adds nothing.
    """

    items = [
        (extract.module_name, definition)
        for extract in extracts
        for definition in extract.definitions
    ]
    items.sort(
        key=lambda item: (
            item[1].span.path,
            item[1].span.start_line,
            item[1].span.start_col,
            item[1].qualified_name,
        )
    )

    used: set[str] = set()
    nodes: list[Node] = []
    index: dict[tuple[str, str, int, int], Node] = {}
    for module_name, definition in items:
        node = _make_node(module_name, definition, used)
        nodes.append(node)
        key = _key(
            definition.span.path,
            definition.qualified_name,
            definition.span.start_line,
            definition.span.start_col,
        )
        index[key] = node

    holders: dict[tuple[str, str], list[Node]] = {}
    for node in nodes:
        holders.setdefault((node.qualified_name, node.path), []).append(node)
    edges = [
        _contains_edge(definition, node, holders) for definition, node in _children(items, nodes)
    ]
    edges.extend(_resolution_edge(resolution, index) for resolution in resolutions)
    return ProgramGraph(tuple(nodes), tuple(edges))


def _children(
    items: list[tuple[str, Definition]],
    nodes: list[Node],
) -> list[tuple[Definition, Node]]:
    return [
        (definition, node)
        for (_, definition), node in zip(items, nodes, strict=True)
        if definition.parent is not None
    ]


def _make_node(module_name: str, definition: Definition, used: set[str]) -> Node:
    symbol = _symbol(module_name, definition)
    bare = f"{module_name}::{definition.kind}::{symbol}"
    span = definition.span
    node_id = bare
    if node_id in used:
        node_id = f"{bare}@{span.start_line}:{span.start_col}"
    if node_id in used:
        node_id = f"{bare}@{span.path}:{span.start_line}:{span.start_col}"
    if node_id in used:
        raise GraphError(f"duplicate node id: {node_id}")
    used.add(node_id)
    return Node(
        id=node_id,
        kind=definition.kind,
        name=definition.name,
        qualified_name=definition.qualified_name,
        path=span.path,
        start_line=span.start_line,
        start_col=span.start_col,
        end_line=span.end_line,
        end_col=span.end_col,
        is_async=definition.is_async,
        is_entrypoint=definition.is_entrypoint,
    )


def _symbol(module_name: str, definition: Definition) -> str:
    if definition.kind == "module":
        return module_name
    prefix = f"{module_name}."
    if definition.qualified_name.startswith(prefix):
        return definition.qualified_name[len(prefix) :]
    return definition.qualified_name


def _contains_edge(
    definition: Definition,
    node: Node,
    holders: dict[tuple[str, str], list[Node]],
) -> Edge:
    parent = _parent(definition, holders)
    return Edge(
        kind="CONTAINS",
        source_id=parent.id,
        target_id=node.id,
        candidate_ids=(),
        evidence=Evidence(
            path=node.path,
            line=node.start_line,
            method="syntax",
            state="resolved",
        ),
    )


def _parent(definition: Definition, holders: dict[tuple[str, str], list[Node]]) -> Node:
    span = definition.span
    matches = [
        candidate
        for candidate in holders.get((definition.parent or "", span.path), ())
        if _covers(candidate, span.start_line, span.start_col, span.end_line, span.end_col)
    ]
    if not matches:
        place = f"{span.path}:{span.start_line}"
        raise GraphError(f"no container for {definition.qualified_name} at {place}")
    best = max(matches, key=_tightness)
    start = (best.start_line, best.start_col)
    end = (best.end_line, best.end_col)
    tied = [
        candidate
        for candidate in matches
        if (candidate.start_line, candidate.start_col) == start
        and (candidate.end_line, candidate.end_col) == end
    ]
    if len(tied) > 1:
        raise GraphError(
            f"several containers for {definition.qualified_name} at {span.path}:{span.start_line}"
        )
    return best


def _covers(node: Node, start_line: int, start_col: int, end_line: int, end_col: int) -> bool:
    if (node.start_line, node.start_col) > (start_line, start_col):
        return False
    return (node.end_line, node.end_col) >= (end_line, end_col)


def _tightness(node: Node) -> tuple[tuple[int, int], tuple[int, int]]:
    return ((node.start_line, node.start_col), (-node.end_line, -node.end_col))


def _resolution_edge(resolution: Resolution, index: dict[tuple[str, str, int, int], Node]) -> Edge:
    kind = _edge_kind(resolution.kind)
    _check_state(resolution)
    owner = _lookup(resolution.owner, index)
    targets = tuple(_lookup(target, index) for target in resolution.targets)
    target_ids = tuple(target.id for target in targets)
    if len(set(target_ids)) != len(target_ids):
        raise GraphError(f"{resolution.kind} resolution repeats a target")
    target_id = target_ids[0] if resolution.state == "resolved" else None
    candidate_ids = target_ids if resolution.state == "candidate" else ()
    return Edge(
        kind=kind,
        source_id=owner.id,
        target_id=target_id,
        candidate_ids=candidate_ids,
        evidence=Evidence(
            path=resolution.path,
            line=resolution.line,
            method=resolution.method,
            state=resolution.state,
            detail=resolution.detail,
        ),
    )


def _check_state(resolution: Resolution) -> None:
    count = len(resolution.targets)
    if resolution.state == "resolved" and count != 1:
        raise GraphError(f"resolved {resolution.kind} must name one target")
    if resolution.state == "candidate" and count < 1:
        raise GraphError(f"candidate {resolution.kind} must name a plausible target")
    if resolution.state == "unresolved" and count != 0:
        raise GraphError(f"unresolved {resolution.kind} must not name a target")


def _lookup(ref: SymbolRef, index: dict[tuple[str, str, int, int], Node]) -> Node:
    key = _key(ref.path, ref.qualified_name, ref.start_line, ref.start_col)
    try:
        return index[key]
    except KeyError:
        place = f"{ref.path}:{ref.start_line}"
        message = f"resolution refers to unknown symbol {ref.qualified_name} at {place}"
        raise GraphError(message) from None


def _key(
    path: str,
    qualified_name: str,
    start_line: int,
    start_col: int,
) -> tuple[str, str, int, int]:
    return (path, qualified_name, start_line, start_col)
