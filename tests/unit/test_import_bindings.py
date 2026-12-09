"""Import bindings are built from hand-written extracts. Calls stay unresolved."""

from pycartograph.symbols.models import (
    CallRef,
    Definition,
    ImportRef,
    ModuleExtract,
    SourceSpan,
    SymbolRef,
)
from pycartograph.symbols.resolver import bind_imports


def _span(path: str, line: int, end_line: int | None = None, end_col: int = 1) -> SourceSpan:
    return SourceSpan(path, line, 0, line if end_line is None else end_line, end_col)


def _module(module_name: str, path: str, end_line: int = 20) -> Definition:
    name = module_name.rsplit(".", 1)[-1]
    return Definition("module", name, module_name, _span(path, 1, end_line, 0), None)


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
    level: int,
    holder: str,
    path: str,
    line: int,
) -> ImportRef:
    return ImportRef(module, name, alias, level, holder, _span(path, line, line, 20))


def _extract(
    path: str,
    module_name: str,
    definitions: tuple[Definition, ...],
    imports: tuple[ImportRef, ...] = (),
    calls: tuple[CallRef, ...] = (),
) -> ModuleExtract:
    return ModuleExtract(path, module_name, definitions, imports, calls, ())


def test_alias_binds_the_local_name_to_one_definition() -> None:
    function = _function(
        "validate_token",
        "src.auth.validate_token",
        "src/auth.py",
        2,
        "src.auth",
    )
    auth = _extract("src/auth.py", "src.auth", (_module("src.auth", "src/auth.py"), function))
    imported = _import(
        "src.auth",
        "validate_token",
        "vt",
        0,
        "src.api",
        "src/api.py",
        1,
    )
    api = _extract(
        "src/api.py",
        "src.api",
        (_module("src.api", "src/api.py"),),
        (imported,),
    )

    bindings = bind_imports([auth, api])

    resolution = bindings.resolutions()[0]
    assert resolution.kind == "import"
    assert resolution.state == "resolved"
    assert resolution.method == "import"
    assert resolution.detail == "vt"
    assert resolution.owner.qualified_name == "src.api"
    assert resolution.targets[0].qualified_name == "src.auth.validate_token"
    assert bindings.bound("src.api", "vt") == (function,)


def test_relative_import_uses_the_current_package() -> None:
    local = _module("src.local", "src/local.py")
    sibling = _import(None, "local", None, 1, "src.api", "src/api.py", 1)
    api = _extract("src/api.py", "src.api", (_module("src.api", "src/api.py"),), (sibling,))
    package_local = _import(None, "local", None, 1, "src.pkg", "src/pkg/__init__.py", 1)
    package = _extract(
        "src/pkg/__init__.py",
        "src.pkg",
        (_module("src.pkg", "src/pkg/__init__.py"),),
        (package_local,),
    )
    nested = _module("src.pkg.local", "src/pkg/local.py")

    bindings = bind_imports(
        [
            _extract("src/local.py", "src.local", (local,)),
            api,
            package,
            _extract("src/pkg/local.py", "src.pkg.local", (nested,)),
        ]
    )

    assert bindings.resolutions()[0].targets[0].qualified_name == "src.local"
    assert bindings.resolutions()[1].targets[0].qualified_name == "src.pkg.local"


def test_dotted_import_binds_the_first_name_to_the_whole_module() -> None:
    module = _module("a.b.c", "a/b/c.py")
    plain = _import("a.b.c", None, None, 0, "app", "app.py", 1)
    aliased = _import("a.b.c", None, "c", 0, "app", "app.py", 2)
    app = _extract("app.py", "app", (_module("app", "app.py"),), (plain, aliased))

    bindings = bind_imports([_extract("a/b/c.py", "a.b.c", (module,)), app])

    assert [item.detail for item in bindings.resolutions()] == ["a", "c"]
    assert bindings.bound("app", "a") == (module,)
    assert bindings.bound("app", "c") == (module,)


def test_a_missing_module_is_external_and_has_no_target() -> None:
    imported = _import("os", None, None, 0, "app", "app.py", 1)
    app = _extract("app.py", "app", (_module("app", "app.py"),), (imported,))

    bindings = bind_imports([app])

    resolution = bindings.resolutions()[0]
    assert resolution.state == "unresolved"
    assert resolution.method == "external"
    assert resolution.targets == ()
    assert bindings.bound("app", "os") == ()


def test_star_import_keeps_public_names_and_a_later_import_replaces_one() -> None:
    helper = _function("helper", "pkg.helper", "pkg.py", 2, "pkg")
    hidden = _function("_hidden", "pkg._hidden", "pkg.py", 4, "pkg")
    other = _function("helper", "other.helper", "other.py", 2, "other")
    star = _import("pkg", "*", None, 0, "app", "app.py", 1)
    later = _import("other", "helper", None, 0, "app", "app.py", 2)
    app = _extract("app.py", "app", (_module("app", "app.py"),), (star, later))

    bindings = bind_imports(
        [
            _extract("pkg.py", "pkg", (_module("pkg", "pkg.py"), helper, hidden)),
            _extract("other.py", "other", (_module("other", "other.py"), other)),
            app,
        ]
    )

    assert [item.detail for item in bindings.resolutions()] == ["helper", "helper"]
    assert bindings.resolutions()[0].targets[0].qualified_name == "pkg.helper"
    assert bindings.bound("app", "helper") == (other,)
    assert bindings.bound("app", "_hidden") is None


def test_two_definitions_of_one_name_are_a_candidate() -> None:
    first = _function("validate_token", "src.auth.validate_token", "src/a.py", 2, "src.auth")
    second = _function("validate_token", "src.auth.validate_token", "src/b.py", 2, "src.auth")
    imported = _import("src.auth", "validate_token", None, 0, "app", "app.py", 1)
    app = _extract("app.py", "app", (_module("app", "app.py"),), (imported,))

    bindings = bind_imports(
        [
            _extract("src/a.py", "src.auth", (_module("src.auth", "src/a.py"), first)),
            _extract("src/b.py", "src.auth", (_module("src.auth", "src/b.py"), second)),
            app,
        ]
    )

    resolution = bindings.resolutions()[0]
    assert resolution.state == "candidate"
    assert resolution.method == "import"
    assert resolution.targets == (_ref(first), _ref(second))


def test_duplicate_holders_use_the_span_that_contains_the_import() -> None:
    first = _function("load", "pkg.api.load", "pkg/api.py", 1, "pkg.api", end_line=3)
    second = _function("load", "pkg.api.load", "pkg/api.py", 5, "pkg.api", end_line=8)
    imported = _import("hidden", None, None, 0, "pkg.api.load", "pkg/api.py", 6)
    api = _extract(
        "pkg/api.py",
        "pkg.api",
        (_module("pkg.api", "pkg/api.py"), first, second),
        (imported,),
    )
    hidden = _module("hidden", "hidden.py")

    bindings = bind_imports([_extract("hidden.py", "hidden", (hidden,)), api])

    assert bindings.resolutions()[0].owner.start_line == 5


def test_a_relative_import_above_the_top_package_is_unresolved() -> None:
    imported = _import("pkg", "x", None, 2, "src.api", "src/api.py", 1)
    api = _extract("src/api.py", "src.api", (_module("src.api", "src/api.py"),), (imported,))

    bindings = bind_imports([api])

    resolution = bindings.resolutions()[0]
    assert resolution.state == "unresolved"
    assert resolution.method == "external"
    assert resolution.detail == "x"
    assert bindings.bound("src.api", "x") == ()


def test_a_deeper_relative_import_stops_at_the_parent_package() -> None:
    target = _function("item", "app.pkg.item", "app/pkg.py", 2, "app.pkg")
    imported = _import("pkg", "item", None, 2, "app.src.api", "app/src/api.py", 1)
    api = _extract(
        "app/src/api.py",
        "app.src.api",
        (_module("app.src.api", "app/src/api.py"),),
        (imported,),
    )

    bindings = bind_imports(
        [_extract("app/pkg.py", "app.pkg", (_module("app.pkg", "app/pkg.py"), target)), api]
    )

    assert bindings.resolutions()[0].targets[0].qualified_name == "app.pkg.item"


def test_an_import_inside_a_function_is_owned_by_that_function() -> None:
    load = _function("load", "pkg.api.load", "pkg/api.py", 3, "pkg.api", end_line=6)
    imported = _import("hidden", None, None, 0, "pkg.api.load", "pkg/api.py", 4)
    api = _extract(
        "pkg/api.py",
        "pkg.api",
        (_module("pkg.api", "pkg/api.py"), load),
        (imported,),
    )

    bindings = bind_imports([api])

    assert bindings.resolutions()[0].owner.qualified_name == "pkg.api.load"
    assert bindings.bound("pkg.api.load", "hidden") == ()


def test_calls_are_not_resolved() -> None:
    call = CallRef("app", "helper", "name", _span("app.py", 2, 2, 12))
    app = _extract("app.py", "app", (_module("app", "app.py"),), calls=(call,))

    bindings = bind_imports([app])

    assert bindings.resolutions() == ()
    assert bindings.bound("app", "helper") is None


def _ref(definition: Definition) -> SymbolRef:
    span = definition.span
    return SymbolRef(definition.qualified_name, span.path, span.start_line, span.start_col)
