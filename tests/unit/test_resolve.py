"""resolve() runs the finished steps and leaves the records for the graph builder."""

from pycartograph.graph import build_graph
from pycartograph.parsing import parse_source
from pycartograph.symbols.resolver import resolve


def test_two_files_draw_contains_imports_and_calls() -> None:
    auth = parse_source("src/auth.py", "def validate_token(token):\n    return len(token)\n")
    api = parse_source(
        "src/api.py",
        "from src.auth import validate_token\n"
        "\n"
        "def handle_request(token):\n"
        "    return validate_token(token)\n",
    )

    index, resolutions = resolve([auth, api])
    graph = build_graph([auth, api], resolutions)

    assert [item.qualified_name for item in index.definitions()] == [
        "src.auth",
        "src.auth.validate_token",
        "src.api",
        "src.api.handle_request",
    ]
    assert [(item.kind, item.detail, item.method, item.state) for item in resolutions] == [
        ("import", "validate_token", "import", "resolved"),
        ("call", "len", "builtin", "unresolved"),
        ("call", "validate_token", "imported-name", "resolved"),
    ]
    assert resolutions[0].targets[0].qualified_name == "src.auth.validate_token"
    assert resolutions[1].targets == ()
    assert resolutions[2].targets[0].qualified_name == "src.auth.validate_token"

    contains = [(edge.source_id, edge.target_id) for edge in graph.edges if edge.kind == "CONTAINS"]
    assert contains == [
        ("src.api::module::src.api", "src.api::function::handle_request"),
        ("src.auth::module::src.auth", "src.auth::function::validate_token"),
    ]
    imported = graph.edges_from("src.api::module::src.api", kind="IMPORTS")
    assert len(imported) == 1
    assert imported[0].target_id == "src.auth::function::validate_token"
    assert imported[0].evidence.state == "resolved"

    builtin = graph.edges_from("src.auth::function::validate_token", kind="CALLS")
    assert len(builtin) == 1
    assert builtin[0].target_id is None
    assert builtin[0].candidate_ids == ()
    assert builtin[0].evidence.method == "builtin"
    assert builtin[0].evidence.state == "unresolved"
    assert builtin[0].evidence.detail == "len"

    called = graph.edges_from("src.api::function::handle_request", kind="CALLS")
    assert len(called) == 1
    assert called[0].target_id == "src.auth::function::validate_token"
    assert called[0].evidence.method == "imported-name"
    assert {edge.kind for edge in graph.edges} == {"CONTAINS", "IMPORTS", "CALLS"}
