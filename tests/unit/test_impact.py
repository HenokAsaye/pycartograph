"""Impact tests build graphs by hand. They do not parse or resolve."""

import pytest

from pycartograph.analysis import ImpactError, impact
from pycartograph.graph.models import Edge, Evidence, Node, ProgramGraph


def _node(node_id: str, kind: str = "function") -> Node:
    name = node_id.rsplit("::", 1)[-1]
    return Node(node_id, kind, name, name, "a.py", 1, 0, 2, 0)


def _edge(
    kind: str,
    source: str,
    target: str | None,
    state: str = "resolved",
    method: str = "local-name",
    detail: str = "",
    candidates: tuple[str, ...] = (),
) -> Edge:
    target_id = target if state == "resolved" else None
    candidate_ids = candidates if state == "candidate" else ()
    return Edge(
        kind,
        source,
        target_id,
        candidate_ids,
        Evidence("a.py", 1, method, state, detail),
    )


def _graph(*nodes: Node, edges: tuple[Edge, ...] = ()) -> ProgramGraph:
    return ProgramGraph(nodes, edges)


def test_direct_transitive_import_and_inherits() -> None:
    validate = "app::function::validate"
    helper = "app::function::helper"
    handle = "app::function::handle"
    module = "app::module::app"
    token = "app::class::Token"
    base = "app::class::Base"
    graph = _graph(
        _node(validate),
        _node(helper),
        _node(handle),
        _node(module, "module"),
        _node(token, "class"),
        _node(base, "class"),
        edges=(
            _edge("CALLS", helper, validate),
            _edge("CALLS", handle, helper),
            _edge("IMPORTS", module, validate, method="import"),
            _edge("INHERITS", token, base, method="local-name"),
            _edge("CONTAINS", module, validate, method="syntax"),
        ),
    )

    report = impact(graph, [validate, base])
    by_symbol = {item.symbol_id: item for item in report.results}

    assert by_symbol[helper].classification == "direct"
    assert by_symbol[helper].changed_id == validate
    assert by_symbol[helper].path[0].kind == "CALLS"
    assert by_symbol[helper].path[0].evidence.method == "local-name"
    assert by_symbol[handle].classification == "transitive"
    assert [hop.source_id for hop in by_symbol[handle].path] == [handle, helper]
    assert by_symbol[module].classification == "direct"
    assert by_symbol[module].path[0].kind == "IMPORTS"
    assert by_symbol[token].classification == "direct"
    assert by_symbol[token].changed_id == base
    assert by_symbol[token].path[0].kind == "INHERITS"
    assert all(hop.kind != "CONTAINS" for item in report.results for hop in item.path)


def test_a_candidate_path_is_uncertain_and_a_resolved_path_stays_known() -> None:
    validate = "app::function::validate"
    helper = "app::function::helper"
    handle = "app::function::handle"
    run = "app::function::run"
    graph = _graph(
        _node(validate),
        _node(helper),
        _node(handle),
        _node(run),
        edges=(
            _edge("CALLS", helper, validate),
            _edge("CALLS", handle, helper),
            _edge(
                "CALLS",
                run,
                None,
                state="candidate",
                method="imported-name",
                detail="helper",
                candidates=(validate, helper),
            ),
        ),
    )

    report = impact(graph, [validate])
    by_symbol = {}
    for item in report.results:
        by_symbol.setdefault(item.symbol_id, []).append(item)

    assert by_symbol[helper][0].classification == "direct"
    assert by_symbol[handle][0].classification == "transitive"
    assert by_symbol[run][0].classification == "uncertain"
    assert by_symbol[run][0].path[0].evidence.state == "candidate"
    assert by_symbol[run][0].path[0].candidate_ids == (validate, helper)
    assert by_symbol[handle][0].classification != "uncertain"


def test_unresolved_edges_are_uncertain_and_do_not_hide_a_known_caller() -> None:
    validate = "app::function::validate"
    helper = "app::function::helper"
    other = "app::function::other"
    graph = _graph(
        _node(validate),
        _node(helper),
        _node(other),
        edges=(
            _edge("CALLS", helper, validate),
            _edge("CALLS", helper, None, state="unresolved", method="builtin", detail="len"),
            _edge(
                "INHERITS",
                other,
                None,
                state="unresolved",
                method="dynamic-base",
                detail="a.b.c",
            ),
        ),
    )

    report = impact(graph, [validate])
    helper_results = [item for item in report.results if item.symbol_id == helper]
    unresolved = [item for item in report.results if item.changed_id is None]

    assert [item.classification for item in helper_results] == ["direct", "uncertain"]
    assert helper_results[1].path[0].evidence.detail == "len"
    assert helper_results[1].path[0].target_id is None
    assert [(item.symbol_id, item.path[0].evidence.detail) for item in unresolved] == [
        (helper, "len"),
        (other, "a.b.c"),
    ]
    assert all(item.classification == "uncertain" for item in unresolved)


def test_cycles_and_self_calls_stop() -> None:
    first = "app::function::first"
    second = "app::function::second"
    graph = _graph(
        _node(first),
        _node(second),
        edges=(
            _edge("CALLS", first, first),
            _edge("CALLS", second, first),
            _edge("CALLS", first, second),
        ),
    )

    report = impact(graph, [first])
    symbols = [(item.symbol_id, item.classification, len(item.path)) for item in report.results]

    assert symbols == [
        (first, "direct", 1),
        (second, "direct", 1),
    ]


def test_first_changed_symbol_and_first_edge_win() -> None:
    alpha = "app::function::alpha"
    beta = "app::function::beta"
    caller = "app::function::caller"
    graph = _graph(
        _node(alpha),
        _node(beta),
        _node(caller),
        edges=(
            _edge("CALLS", caller, beta),
            _edge("CALLS", caller, alpha),
        ),
    )

    report = impact(graph, [alpha, beta, alpha])

    assert report.changed_ids == (alpha, beta)
    assert len(report.results) == 1
    assert report.results[0].symbol_id == caller
    assert report.results[0].changed_id == alpha
    assert report.results[0].classification == "direct"


def test_a_symbol_with_no_dependency_edge_is_absent() -> None:
    changed = "app::function::changed"
    alone = "app::function::alone"
    graph = _graph(_node(changed), _node(alone))

    report = impact(graph, [changed])

    assert report.results == ()


def test_depth_limit_and_rejected_inputs() -> None:
    changed = "app::function::changed"
    helper = "app::function::helper"
    handle = "app::function::handle"
    graph = _graph(
        _node(changed),
        _node(helper),
        _node(handle),
        edges=(
            _edge("CALLS", helper, changed),
            _edge("CALLS", handle, helper),
            _edge("CALLS", handle, None, state="unresolved", method="", detail="missing"),
        ),
    )

    limited = impact(graph, [changed], max_depth=1)
    assert [item.symbol_id for item in limited.results if item.changed_id == changed] == [helper]
    assert any(item.path[0].evidence.detail == "missing" for item in limited.results)
    assert impact(graph, [changed], max_depth=0).results == ()
    assert impact(graph, []).results == ()
    calls_only = impact(graph, [changed], kinds=("CALLS",))
    assert all(item.path[0].kind == "CALLS" for item in calls_only.results)

    with pytest.raises(ImpactError, match="unknown symbol"):
        impact(graph, ["missing"])
    with pytest.raises(ImpactError, match="does not walk"):
        impact(graph, [changed], kinds=("CONTAINS",))
    with pytest.raises(ImpactError, match="depth"):
        impact(graph, [changed], max_depth=-1)
