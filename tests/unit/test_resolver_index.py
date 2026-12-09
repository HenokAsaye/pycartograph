"""The symbol index is built from hand-written extracts. It does not resolve names."""

from pycartograph.symbols.models import Definition, ModuleExtract, SourceSpan, SymbolRef
from pycartograph.symbols.resolver import build_index


def _span(path: str, line: int, col: int = 0) -> SourceSpan:
    return SourceSpan(path, line, col, line, col + 1)


def _module(module_name: str, path: str) -> Definition:
    return Definition("module", module_name.rsplit(".", 1)[-1], module_name, _span(path, 1), None)


def _function(name: str, qualified: str, path: str, line: int, parent: str) -> Definition:
    return Definition("function", name, qualified, _span(path, line), parent)


def _extract(path: str, module_name: str, *definitions: Definition) -> ModuleExtract:
    return ModuleExtract(path, module_name, definitions, (), (), ())


def _ref(definition: Definition) -> SymbolRef:
    span = definition.span
    return SymbolRef(definition.qualified_name, span.path, span.start_line, span.start_col)


def test_index_finds_a_definition_by_qualified_name() -> None:
    module = _module("src.auth", "src/auth.py")
    function = _function("validate_token", "src.auth.validate_token", "src/auth.py", 2, "src.auth")
    index = build_index([_extract("src/auth.py", "src.auth", module, function)])

    assert index.named("src.auth.validate_token") == (function,)
    assert index.at(_ref(function)) is function
    assert index.definitions() == (module, function)


def test_duplicate_names_stay_in_source_order() -> None:
    module = _module("mod", "mod.py")
    first = _function("f", "mod.f", "mod.py", 2, "mod")
    second = _function("f", "mod.f", "mod.py", 5, "mod")
    index = build_index([_extract("mod.py", "mod", module, first, second)])

    assert index.named("mod.f") == (first, second)
    assert index.at(_ref(first)) is first
    assert index.at(_ref(second)) is second


def test_a_name_or_place_that_was_not_defined_is_missing() -> None:
    index = build_index([])

    assert index.named("src.auth.validate_token") == ()
    assert index.at(SymbolRef("src.auth.validate_token", "src/auth.py", 1, 0)) is None


def test_definitions_from_later_files_follow_earlier_files() -> None:
    auth = _function("validate_token", "src.auth.validate_token", "src/auth.py", 1, "src.auth")
    api = _function("handle_request", "src.api.handle_request", "src/api.py", 1, "src.api")
    index = build_index(
        [
            _extract("src/auth.py", "src.auth", _module("src.auth", "src/auth.py"), auth),
            _extract("src/api.py", "src.api", _module("src.api", "src/api.py"), api),
        ]
    )

    assert [item.qualified_name for item in index.definitions()] == [
        "src.auth",
        "src.auth.validate_token",
        "src.api",
        "src.api.handle_request",
    ]
