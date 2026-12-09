"""Graph tests pass extracts and resolution records. They do not resolve names."""

import json

import pytest

from pycartograph.graph import GraphError, build_graph, from_json, to_json
from pycartograph.parsing import parse_source
from pycartograph.symbols.models import (
    Definition,
    ModuleExtract,
    Resolution,
    SourceSpan,
    SymbolRef,
)


def _ref(definition: Definition) -> SymbolRef:
    span = definition.span
    return SymbolRef(definition.qualified_name, span.path, span.start_line, span.start_col)


def _definition(extract: ModuleExtract, name: str) -> Definition:
    return next(item for item in extract.definitions if item.name == name)


def test_function_id_matches_the_documented_form() -> None:
    extract = parse_source("src/auth.py", "def validate_token(token):\n    return token\n")

    graph = build_graph([extract])

    assert [node.id for node in graph.nodes] == [
        "src.auth::module::src.auth",
        "src.auth::function::validate_token",
    ]
    edge = graph.edges[0]
    assert edge.kind == "CONTAINS"
    assert edge.source_id == "src.auth::module::src.auth"
    assert edge.target_id == "src.auth::function::validate_token"
    assert edge.evidence.method == "syntax"
    assert edge.evidence.state == "resolved"
    assert graph.edges_to("src.auth::function::validate_token") == (edge,)


def test_nesting_uses_contains_and_leaves_calls_unresolved() -> None:
    text = """\
class Token(Base):
    async def validate(self):
        def inner():
            helper()
        return inner
"""
    extract = parse_source("src/auth.py", text)

    graph = build_graph([extract])
    method = graph.node("src.auth::method::Token.validate")
    inner = graph.node("src.auth::function::Token.validate.inner")

    assert method is not None and method.is_async is True
    assert inner is not None and inner.kind == "function"
    assert [(edge.source_id, edge.target_id) for edge in graph.edges] == [
        ("src.auth::module::src.auth", "src.auth::class::Token"),
        ("src.auth::class::Token", "src.auth::method::Token.validate"),
        ("src.auth::method::Token.validate", "src.auth::function::Token.validate.inner"),
    ]
    assert graph.edges_from("src.auth::class::Token", kind="INHERITS") == ()
    assert graph.edges_from("src.auth::function::Token.validate.inner", kind="CALLS") == ()


def test_duplicate_names_keep_separate_nodes() -> None:
    extract = parse_source("mod.py", "def f():\n    pass\n\ndef f():\n    pass\n")

    graph = build_graph([extract])
    functions = [node for node in graph.nodes if node.kind == "function"]

    assert [node.id for node in functions] == ["mod::function::f", "mod::function::f@4:0"]
    assert len(graph.nodes_named("mod.f")) == 2


def test_same_module_name_from_two_paths_does_not_collapse() -> None:
    first = parse_source("a.py", "def f():\n    pass\n")
    second = parse_source("pkg/../a.py", "def f():\n    pass\n")

    graph = build_graph([first, second])

    assert [node.id for node in graph.nodes if node.kind == "function"] == [
        "a::function::f",
        "a::function::f@1:0",
    ]


def test_resolution_records_become_edges() -> None:
    auth = parse_source("src/auth.py", "def validate_token(token):\n    return token\n")
    api = parse_source(
        "src/api.py",
        "from src.auth import validate_token\n"
        "\n"
        "def handle_request(token):\n"
        "    return validate_token(token)\n",
    )
    ambiguous = parse_source(
        "mod.py",
        "def alpha():\n    pass\n\ndef beta():\n    pass\n\ndef run():\n    helper()\n",
    )
    box = parse_source("shapes.py", "class Box(Base):\n    pass\n")
    token = _definition(auth, "validate_token")
    handle = _definition(api, "handle_request")
    alpha = _definition(ambiguous, "alpha")
    beta = _definition(ambiguous, "beta")
    run = _definition(ambiguous, "run")
    resolutions = (
        Resolution(
            "import",
            _ref(api.definitions[0]),
            (_ref(token),),
            "resolved",
            "import",
            api.path,
            1,
        ),
        Resolution(
            "call",
            _ref(handle),
            (_ref(token),),
            "resolved",
            "imported-name",
            api.path,
            4,
        ),
        Resolution(
            "call",
            _ref(run),
            (_ref(alpha), _ref(beta)),
            "candidate",
            "ambiguous-name",
            ambiguous.path,
            8,
            "helper matches alpha and beta",
        ),
        Resolution(
            "inherits",
            _ref(_definition(box, "Box")),
            (),
            "unresolved",
            "unknown-base",
            box.path,
            1,
        ),
    )

    graph = build_graph([auth, api, ambiguous, box], resolutions)
    call = graph.edges_from("src.api::function::handle_request", kind="CALLS")[0]
    candidates = graph.edges_from("mod::function::run", kind="CALLS")[0]
    inherits = graph.edges_from("shapes::class::Box", kind="INHERITS")[0]

    assert [node.path for node in graph.nodes[:2]] == ["mod.py", "mod.py"]
    imported = graph.edges_from("src.api::module::src.api", kind="IMPORTS")[0]
    assert imported.target_id == "src.auth::function::validate_token"
    assert imported.evidence.line == 1
    assert call.target_id == "src.auth::function::validate_token"
    assert call.evidence.method == "imported-name"
    assert call.evidence.line == 4
    assert graph.edges_to("src.auth::function::validate_token", kind="CALLS") == (call,)
    assert candidates.target_id is None
    assert candidates.candidate_ids == ("mod::function::alpha", "mod::function::beta")
    assert candidates.evidence.state == "candidate"
    assert candidates.evidence.detail == "helper matches alpha and beta"
    assert graph.edges_to("mod::function::alpha", kind="CALLS") == (candidates,)
    assert graph.edges_to("mod::function::beta", kind="CALLS") == (candidates,)
    assert inherits.target_id is None
    assert inherits.candidate_ids == ()
    assert inherits.evidence.state == "unresolved"
    stats = graph.stats()
    assert stats.edges_by_state == (("candidate", 1), ("resolved", 8), ("unresolved", 1))


def test_bad_resolutions_and_containers_are_rejected() -> None:
    extract = parse_source("mod.py", "def alpha():\n    pass\n\ndef beta():\n    pass\n")
    alpha = _ref(_definition(extract, "alpha"))
    beta = _ref(_definition(extract, "beta"))
    missing = SymbolRef("mod.missing", "mod.py", 1, 0)

    with pytest.raises(GraphError, match="one target"):
        build_graph(
            [extract],
            [Resolution("call", alpha, (alpha, beta), "resolved", "guess", "mod.py", 1)],
        )
    with pytest.raises(GraphError, match="must not name a target"):
        build_graph(
            [extract],
            [Resolution("call", alpha, (beta,), "unresolved", "guess", "mod.py", 1)],
        )
    with pytest.raises(GraphError, match="unknown symbol"):
        build_graph(
            [extract],
            [Resolution("call", alpha, (missing,), "resolved", "guess", "mod.py", 1)],
        )

    span = SourceSpan("mod.py", 1, 0, 1, 10)
    broken = ModuleExtract(
        "mod.py",
        "mod",
        (
            Definition("module", "mod", "mod", span, None),
            Definition("function", "f", "mod.f", span, "missing.Parent"),
        ),
        (),
        (),
        (),
    )
    with pytest.raises(GraphError, match="no container"):
        build_graph([broken])


def test_syntax_error_extract_adds_no_nodes() -> None:
    graph = build_graph([parse_source("bad.py", "def (\n")])

    assert graph.nodes == ()
    assert graph.edges == ()


def test_json_round_trip_keeps_evidence() -> None:
    extract = parse_source("src/auth.py", "def validate_token(token):\n    return token\n")
    graph = build_graph([extract])

    restored = from_json(to_json(graph))

    assert restored == graph
    assert restored.stats().node_count == 2


_ENTRY_SOURCE = "def main():\n    pass\n\n\nif __name__ == '__main__':\n    main()\n"


def test_an_entry_point_flag_carries_to_the_node_and_round_trips() -> None:
    extract = parse_source("app.py", _ENTRY_SOURCE)
    graph = build_graph([extract])

    flagged = {node.id for node in graph.nodes if node.is_entrypoint}
    assert flagged == {"app::module::app", "app::function::main"}
    assert from_json(to_json(graph)) == graph


def test_the_entry_point_flag_is_omitted_when_false() -> None:
    extract = parse_source("lib.py", "def helper():\n    pass\n")
    payload = json.loads(to_json(build_graph([extract])))

    assert all("is_entrypoint" not in node for node in payload["nodes"])


def test_a_version_1_file_without_the_flag_still_loads() -> None:
    extract = parse_source("app.py", _ENTRY_SOURCE)
    payload = json.loads(to_json(build_graph([extract])))
    for node in payload["nodes"]:
        node.pop("is_entrypoint", None)

    restored = from_json(json.dumps(payload))

    assert all(not node.is_entrypoint for node in restored.nodes)


def test_json_rejects_a_broken_graph() -> None:
    extract = parse_source("mod.py", "def f():\n    pass\n")
    payload = json.loads(to_json(build_graph([extract])))
    payload["edges"][0]["target_id"] = "missing"

    with pytest.raises(GraphError, match="edge target does not exist"):
        from_json(json.dumps(payload))
    with pytest.raises(GraphError, match="unsupported graph version"):
        from_json('{"version": 2, "nodes": [], "edges": []}')
    with pytest.raises(GraphError, match="not valid"):
        from_json("{")


_DOC_SOURCE = '''\
"""Module summary.

A second paragraph that should not be recorded.
"""


class Service(Base):
    """A running service."""

    def start(self, port: int = 8080) -> bool:
        """Start the service."""
        return True


def plain(a, b):
    return a + b
'''


def test_signature_and_doc_are_recorded_from_the_ast() -> None:
    extract = parse_source("app.py", _DOC_SOURCE)
    graph = build_graph([extract])
    by_name = {node.qualified_name: node for node in graph.nodes}

    # A function with annotations records a full signature and its docstring.
    start = by_name["app.Service.start"]
    assert start.signature == "def start(self, port: int=8080) -> bool"
    assert start.doc == "Start the service."

    # The class records a signature with its bases and its docstring.
    assert by_name["app.Service"].signature == "class Service(Base)"
    assert by_name["app.Service"].doc == "A running service."

    # The module has no signature; its doc is the first paragraph only.
    assert by_name["app"].signature == ""
    assert by_name["app"].doc == "Module summary."

    # A function without annotations or a docstring records neither doc nor return.
    plain = by_name["app.plain"]
    assert plain.signature == "def plain(a, b)"
    assert plain.doc == ""


def test_signature_and_doc_round_trip_and_are_omitted_when_empty() -> None:
    extract = parse_source("app.py", _DOC_SOURCE)
    graph = build_graph([extract])

    assert from_json(to_json(graph)) == graph

    payload = json.loads(to_json(graph))
    nodes = {node["qualified_name"]: node for node in payload["nodes"]}
    # Present only where recorded; omitted (not written as "") otherwise.
    assert nodes["app.Service.start"]["signature"] == "def start(self, port: int=8080) -> bool"
    assert nodes["app.Service.start"]["doc"] == "Start the service."
    assert "signature" not in nodes["app"]
    assert "doc" not in nodes["app.plain"]


def test_a_version_1_file_without_signature_or_doc_still_loads() -> None:
    extract = parse_source("app.py", _DOC_SOURCE)
    payload = json.loads(to_json(build_graph([extract])))
    for node in payload["nodes"]:
        node.pop("signature", None)
        node.pop("doc", None)

    restored = from_json(json.dumps(payload))

    assert all(node.signature == "" and node.doc == "" for node in restored.nodes)
