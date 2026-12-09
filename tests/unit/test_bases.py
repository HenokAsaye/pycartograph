"""Class bases are resolved from hand-written extracts and parsed files."""

from pycartograph.graph import build_graph
from pycartograph.parsing import parse_source
from pycartograph.symbols.models import (
    Definition,
    ImportRef,
    ModuleExtract,
    SourceSpan,
    SymbolRef,
)
from pycartograph.symbols.resolver import resolve, resolve_bases


def _span(path: str, line: int, end_line: int | None = None, end_col: int = 1) -> SourceSpan:
    return SourceSpan(path, line, 0, line if end_line is None else end_line, end_col)


def _module(module_name: str, path: str, end_line: int = 40) -> Definition:
    name = module_name.rsplit(".", 1)[-1]
    return Definition("module", name, module_name, _span(path, 1, end_line, 0), None)


def _class(
    name: str,
    qualified: str,
    path: str,
    line: int,
    parent: str,
    end_line: int | None = None,
    bases: tuple[str, ...] = (),
    keywords: tuple[str, ...] = (),
) -> Definition:
    return Definition(
        "class",
        name,
        qualified,
        _span(path, line, end_line),
        parent,
        bases=bases,
        keywords=keywords,
    )


def _function(
    name: str,
    qualified: str,
    path: str,
    line: int,
    parent: str,
    end_line: int | None = None,
) -> Definition:
    return Definition("function", name, qualified, _span(path, line, end_line), parent)


def _import(
    module: str | None,
    name: str | None,
    alias: str | None,
    holder: str,
    path: str,
    line: int,
) -> ImportRef:
    return ImportRef(module, name, alias, 0, holder, _span(path, line, line, 20))


def _extract(
    path: str,
    module_name: str,
    definitions: tuple[Definition, ...],
    imports: tuple[ImportRef, ...] = (),
) -> ModuleExtract:
    return ModuleExtract(path, module_name, definitions, imports, (), ())


def _ref(definition: Definition) -> SymbolRef:
    span = definition.span
    return SymbolRef(definition.qualified_name, span.path, span.start_line, span.start_col)


def test_a_module_class_and_an_imported_name_resolve() -> None:
    base = _class("Base", "app.Base", "app.py", 1, "app", 2)
    token = _class("Token", "app.Token", "app.py", 4, "app", 6, bases=("Base", "Box"))
    imported = _import("shapes", "Box", None, "app", "app.py", 3)
    box = _class("Box", "shapes.Box", "shapes.py", 1, "shapes", 2)
    app = _extract("app.py", "app", (_module("app", "app.py"), base, token), (imported,))
    shapes = _extract("shapes.py", "shapes", (_module("shapes", "shapes.py"), box))

    resolutions = resolve_bases([shapes, app])

    assert [(item.detail, item.method, item.state) for item in resolutions] == [
        ("Base", "local-name", "resolved"),
        ("Box", "imported-name", "resolved"),
    ]
    assert resolutions[0].targets == (_ref(base),)
    assert resolutions[1].targets == (_ref(box),)
    assert resolutions[0].owner == _ref(token)


def test_two_definitions_of_a_base_name_are_a_candidate() -> None:
    first = _class("Base", "app.Base", "app.py", 1, "app", 2)
    second = _class("Base", "app.Base", "app.py", 3, "app", 4)
    token = _class("Token", "app.Token", "app.py", 5, "app", 6, bases=("Base",))
    app = _extract("app.py", "app", (_module("app", "app.py"), first, second, token))

    resolution = resolve_bases([app])[0]

    assert resolution.state == "candidate"
    assert resolution.method == "local-name"
    assert resolution.targets == (_ref(first), _ref(second))


def test_a_missing_base_stays_unresolved() -> None:
    token = _class("Token", "app.Token", "app.py", 1, "app", 2, bases=("Missing",))
    app = _extract("app.py", "app", (_module("app", "app.py"), token))

    resolution = resolve_bases([app])[0]

    assert resolution.state == "unresolved"
    assert resolution.method == ""
    assert resolution.targets == ()
    assert resolution.detail == "Missing"


def test_a_nested_class_sees_the_enclosing_class_and_function() -> None:
    outer = _class("Outer", "app.Outer", "app.py", 1, "app", 8)
    base = _class("Base", "app.Outer.Base", "app.py", 2, "app.Outer", 3)
    token = _class("Token", "app.Outer.Token", "app.py", 4, "app.Outer", 6, bases=("Base",))
    helper = _function("helper", "app.helper", "app.py", 10, "app", 16)
    inner_base = _class("Base", "app.helper.Base", "app.py", 11, "app.helper", 12)
    inner = _class("Token", "app.helper.Token", "app.py", 13, "app.helper", 15, bases=("Base",))
    app = _extract(
        "app.py",
        "app",
        (_module("app", "app.py", 20), outer, base, token, helper, inner_base, inner),
    )

    first, second = resolve_bases([app])

    assert first.method == "local-name"
    assert first.targets == (_ref(base),)
    assert second.method == "local-name"
    assert second.targets == (_ref(inner_base),)


def test_a_base_written_inside_the_class_is_outside_the_lookup() -> None:
    token = _class("Token", "app.Token", "app.py", 1, "app", 6, bases=("Base",))
    inner = _class("Base", "app.Token.Base", "app.py", 2, "app.Token", 4)
    app = _extract("app.py", "app", (_module("app", "app.py"), token, inner))

    resolution = resolve_bases([app])[0]

    assert resolution.owner == _ref(token)
    assert resolution.state == "unresolved"
    assert resolution.targets == ()


def test_star_and_call_bases_stay_dynamic() -> None:
    token = _class(
        "Token",
        "app.Token",
        "app.py",
        1,
        "app",
        3,
        bases=("*bases", "Base()"),
        keywords=("metaclass=Meta()", "**extra()"),
    )
    app = _extract("app.py", "app", (_module("app", "app.py"), token))

    resolutions = resolve_bases([app])

    assert [(item.detail, item.method, item.state) for item in resolutions] == [
        ("*bases", "dynamic-base", "unresolved"),
        ("Base()", "dynamic-base", "unresolved"),
        ("Meta()", "dynamic-base", "unresolved"),
    ]


def test_a_metaclass_name_uses_method_metaclass() -> None:
    meta = _class("Meta", "app.Meta", "app.py", 1, "app", 2)
    token = _class(
        "Token",
        "app.Token",
        "app.py",
        3,
        "app",
        5,
        keywords=("metaclass=Meta",),
    )
    app = _extract("app.py", "app", (_module("app", "app.py"), meta, token))

    resolution = resolve_bases([app])[0]

    assert resolution.method == "metaclass"
    assert resolution.state == "resolved"
    assert resolution.detail == "Meta"
    assert resolution.targets == (_ref(meta),)


def test_a_dotted_base_uses_the_imported_module() -> None:
    box = _class("Box", "shapes.Box", "shapes.py", 1, "shapes", 2)
    shapes = _extract("shapes.py", "shapes", (_module("shapes", "shapes.py"), box))
    token = _class("Token", "app.Token", "app.py", 2, "app", 4, bases=("shapes.Box",))
    imported = _import("shapes", None, None, "app", "app.py", 1)
    app = _extract("app.py", "app", (_module("app", "app.py"), token), (imported,))
    local = _class("shapes", "other.shapes", "other.py", 1, "other", 2)
    hidden = _class("Hidden", "other.Hidden", "other.py", 3, "other", 5, bases=("shapes.Box",))
    other_import = _import("shapes", None, None, "other", "other.py", 1)
    other = _extract(
        "other.py",
        "other",
        (_module("other", "other.py"), local, hidden),
        (other_import,),
    )

    found, missed = resolve_bases([shapes, app, other])

    assert found.method == "imported-name"
    assert found.state == "resolved"
    assert found.targets == (_ref(box),)
    assert missed.method == ""
    assert missed.state == "unresolved"
    assert missed.targets == ()


def test_parsed_source_records_bases_and_the_inherited_call() -> None:
    extract = parse_source(
        "app.py",
        "class Meta:\n"
        "    pass\n"
        "\n"
        "class Base:\n"
        "    def validate(self):\n"
        "        return 1\n"
        "\n"
        "class Token(Base, metaclass=Meta):\n"
        "    def run(self):\n"
        "        self.validate()\n"
        "\n"
        "class Spread(*bases):\n"
        "    pass\n"
        "\n"
        "class Called(Base()):\n"
        "    pass\n",
    )

    _, resolutions = resolve([extract])
    inherits = [item for item in resolutions if item.kind == "inherits"]
    calls = [item for item in resolutions if item.kind == "call"]

    assert [(item.detail, item.method, item.state) for item in inherits] == [
        ("Base", "local-name", "resolved"),
        ("Meta", "metaclass", "resolved"),
        ("*bases", "dynamic-base", "unresolved"),
        ("Base()", "dynamic-base", "unresolved"),
    ]
    assert inherits[0].targets[0].qualified_name == "app.Base"
    assert inherits[1].targets[0].qualified_name == "app.Meta"
    inherited = next(item for item in calls if item.detail == "self.validate")
    assert inherited.method == "inherited"
    assert inherited.targets[0].qualified_name == "app.Base.validate"

    graph = build_graph([extract], resolutions)
    edge = graph.edges_from("app::class::Token", kind="INHERITS")[0]
    assert edge.target_id == "app::class::Base"
    assert edge.evidence.method == "local-name"
    meta = graph.edges_from("app::class::Token", kind="INHERITS")[1]
    assert meta.target_id == "app::class::Meta"
    assert meta.evidence.method == "metaclass"
    called = graph.edges_from("app::method::Token.run", kind="CALLS")[0]
    assert called.target_id == "app::method::Base.validate"
    assert called.evidence.method == "inherited"
