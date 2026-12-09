from __future__ import annotations

import json
from typing import Any

from pycartograph.graph.models import (
    EDGE_KINDS,
    NODE_KINDS,
    RESOLUTION_STATES,
    Edge,
    Evidence,
    GraphError,
    Node,
    ProgramGraph,
)

GRAPH_VERSION = 1


def to_json(graph: ProgramGraph) -> str:
    payload = {
        "version": GRAPH_VERSION,
        "nodes": [_node_payload(node) for node in graph.nodes],
        "edges": [_edge_payload(edge) for edge in graph.edges],
    }
    return json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def from_json(text: str) -> ProgramGraph:
    try:
        payload = json.loads(text)
    except json.JSONDecodeError as exc:
        raise GraphError(f"graph json is not valid: {exc.msg}") from None
    if not isinstance(payload, dict):
        raise GraphError("graph json must be an object")
    if payload.get("version") != GRAPH_VERSION:
        raise GraphError("unsupported graph version")
    nodes = tuple(_node_from(item) for item in _array(payload, "nodes"))
    edges = tuple(_edge_from(item) for item in _array(payload, "edges"))
    return ProgramGraph(nodes, edges)


def _node_payload(node: Node) -> dict[str, object]:
    payload: dict[str, object] = {
        "id": node.id,
        "kind": node.kind,
        "name": node.name,
        "qualified_name": node.qualified_name,
        "path": node.path,
        "start_line": node.start_line,
        "start_col": node.start_col,
        "end_line": node.end_line,
        "end_col": node.end_col,
        "is_async": node.is_async,
    }
    # Optional fields, written only when present so version-1 files without
    # them still load. is_entrypoint defaults to False; signature and doc to "".
    if node.is_entrypoint:
        payload["is_entrypoint"] = True
    if node.signature:
        payload["signature"] = node.signature
    if node.doc:
        payload["doc"] = node.doc
    return payload


def _edge_payload(edge: Edge) -> dict[str, object]:
    return {
        "kind": edge.kind,
        "source_id": edge.source_id,
        "target_id": edge.target_id,
        "candidate_ids": list(edge.candidate_ids),
        "evidence": {
            "path": edge.evidence.path,
            "line": edge.evidence.line,
            "method": edge.evidence.method,
            "state": edge.evidence.state,
            "detail": edge.evidence.detail,
        },
    }


def _node_from(item: object) -> Node:
    data = _object(item, "node")
    kind = _text(data, "kind")
    if kind not in NODE_KINDS:
        raise GraphError(f"unknown node kind: {kind}")
    return Node(
        id=_text(data, "id"),
        kind=kind,
        name=_text(data, "name"),
        qualified_name=_text(data, "qualified_name"),
        path=_text(data, "path"),
        start_line=_integer(data, "start_line"),
        start_col=_integer(data, "start_col"),
        end_line=_integer(data, "end_line"),
        end_col=_integer(data, "end_col"),
        is_async=_flag(data, "is_async"),
        is_entrypoint=_optional_flag(data, "is_entrypoint"),
        signature=_recorded_text(data, "signature"),
        doc=_recorded_text(data, "doc"),
    )


def _edge_from(item: object) -> Edge:
    data = _object(item, "edge")
    kind = _text(data, "kind")
    if kind not in EDGE_KINDS:
        raise GraphError(f"unknown edge kind: {kind}")
    evidence = _object(data.get("evidence"), "evidence")
    state = _text(evidence, "state")
    if state not in RESOLUTION_STATES:
        raise GraphError(f"unknown resolution state: {state}")
    return Edge(
        kind=kind,
        source_id=_text(data, "source_id"),
        target_id=_optional_text(data, "target_id"),
        candidate_ids=_texts(data, "candidate_ids"),
        evidence=Evidence(
            path=_text(evidence, "path"),
            line=_integer(evidence, "line"),
            method=_text(evidence, "method"),
            state=state,
            detail=_text(evidence, "detail"),
        ),
    )


def _array(payload: dict[str, Any], label: str) -> list[object]:
    value = payload.get(label)
    if not isinstance(value, list):
        raise GraphError(f"graph json {label} must be an array")
    return value


def _object(value: object, label: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise GraphError(f"graph json {label} must be an object")
    return value


def _text(data: dict[str, Any], label: str) -> str:
    value = data.get(label)
    if not isinstance(value, str):
        raise GraphError(f"graph json {label} must be a string")
    return value


def _recorded_text(data: dict[str, Any], label: str) -> str:
    value = data.get(label)
    if value is None:
        return ""
    if not isinstance(value, str):
        raise GraphError(f"graph json {label} must be a string")
    return value


def _optional_text(data: dict[str, Any], label: str) -> str | None:
    value = data.get(label)
    if value is None:
        return None
    if not isinstance(value, str):
        raise GraphError(f"graph json {label} must be a string")
    return value


def _texts(data: dict[str, Any], label: str) -> tuple[str, ...]:
    value = data.get(label)
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise GraphError(f"graph json {label} must be an array of strings")
    return tuple(value)


def _integer(data: dict[str, Any], label: str) -> int:
    value = data.get(label)
    if isinstance(value, bool) or not isinstance(value, int):
        raise GraphError(f"graph json {label} must be an integer")
    return value


def _flag(data: dict[str, Any], label: str) -> bool:
    value = data.get(label)
    if not isinstance(value, bool):
        raise GraphError(f"graph json {label} must be a boolean")
    return value


def _optional_flag(data: dict[str, Any], label: str, default: bool = False) -> bool:
    value = data.get(label)
    if value is None:
        return default
    if not isinstance(value, bool):
        raise GraphError(f"graph json {label} must be a boolean")
    return value
