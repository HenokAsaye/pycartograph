"""Bare-name calls are resolved from hand-written extracts and parsed files."""

from pycartograph.parsing import parse_source
from pycartograph.symbols.models import (
    CallRef,
    Definition,
    ImportRef,
    ModuleExtract,
    SourceSpan,
    SymbolRef,
)
from pycartograph.symbols.resolver import resolve_name_calls


def _span(path: str, line: int, end_line: int | None = None, end_col: int = 1) -> SourceSpan:
    return SourceSpan(path, line, 0, line if end_line is None else end_line, end_col)


def _module(module_name: str, path: str, end_line: int = 40) -> Definition:
    name = module_name.rsplit(".", 1)[-1]
    return Definition("module", name, module_name, _span(path, 1, end_line, 0), None)


def _function(
    name: str,
    qualified: str,
    path: str,
    line: int,
    parent: str,
    end_line: int | None = None,
    kind: str = "function",
) -> Definition:
    return Definition(kind, name, qualified, _span(path, line, end_line), parent)


def _import(
    module: str | None,
    name: str | None,
    alias: str | None,
    holder: str,
    path: str,
    line: int,
) -> ImportRef:
    return ImportRef(module, name, alias, 0, holder, _span(path, line, line, 20))


def _call(caller: str, callee: str, path: str, line: int, form: str = "name") -> CallRef:
    return CallRef(caller, callee, form, _span(path, line, line, 20))


def _extract(
    path: str,
    module_name: str,
    definitions: tuple[Definition, ...],
    imports: tuple[ImportRef, ...] = (),
    calls: tuple[CallRef, ...] = (),
) -> ModuleExtract:
    return ModuleExtract(path, module_name, definitions, imports, calls, ())


def _ref(definition: Definition) -> SymbolRef:
    span = definition.span
    return SymbolRef(definition.qualified_name, span.path, span.start_line, span.start_col)


def test_a_nested_definition_wins_and_an_import_is_used_at_the_module() -> None:
    token = _function("validate_token", "src.auth.validate_token", "src/auth.py", 1, "src.auth", 3)
    auth = _extract("src/auth.py", "src.auth", (_module("src.auth", "src/auth.py"), token))
    helper = _function(
        "helper",
        "src.api.handle_request.helper",
        "src/api.py",
        4,
        "src.api.handle_request",
        5,
    )
    handle = _function(
        "handle_request",
        "src.api.handle_request",
        "src/api.py",
        3,
        "src.api",
        8,
    )
    imported = _import("src.auth", "validate_token", "vt", "src.api", "src/api.py", 1)
    calls = (
        _call("src.api.handle_request", "helper", "src/api.py", 6),
        _call("src.api.handle_request", "vt", "src/api.py", 7),
    )
    api = _extract(
        "src/api.py",
        "src.api",
        (_module("src.api", "src/api.py"), handle, helper),
        (imported,),
        calls,
    )

    resolutions = resolve_name_calls([auth, api])

    assert resolutions[0].state == "resolved"
    assert resolutions[0].method == "local-name"
    assert resolutions[0].detail == "helper"
    assert resolutions[0].owner == _ref(handle)
    assert resolutions[0].targets == (_ref(helper),)
    assert resolutions[1].state == "resolved"
    assert resolutions[1].method == "imported-name"
    assert resolutions[1].detail == "vt"
    assert resolutions[1].targets == (_ref(token),)


def test_a_call_before_the_nested_definition_still_sees_it() -> None:
    helper = _function("helper", "app.outer.helper", "app.py", 4, "app.outer", 5)
    outer = _function("outer", "app.outer", "app.py", 1, "app", 6)
    call = _call("app.outer", "helper", "app.py", 2)
    app = _extract("app.py", "app", (_module("app", "app.py"), outer, helper), calls=(call,))

    resolution = resolve_name_calls([app])[0]

    assert resolution.method == "local-name"
    assert resolution.targets == (_ref(helper),)


def test_an_enclosing_function_is_used_and_a_class_body_is_skipped() -> None:
    helper = _function("helper", "app.outer.helper", "app.py", 2, "app.outer", 3)
    module_helper = _function("helper", "app.helper", "app.py", 10, "app", 11)
    box = _function("Box", "app.outer.Box", "app.py", 4, "app.outer", 8, kind="class")
    run = _function("run", "app.outer.Box.run", "app.py", 5, "app.outer.Box", 7, kind="method")
    sibling = _function(
        "helper",
        "app.outer.Box.helper",
        "app.py",
        6,
        "app.outer.Box",
        6,
        kind="method",
    )
    outer = _function("outer", "app.outer", "app.py", 1, "app", 9)
    body = _call("app.outer.Box.run", "helper", "app.py", 6)
    attribute = _call("app.outer.Box.run", "self.helper", "app.py", 7, form="attribute")
    app = _extract(
        "app.py",
        "app",
        (_module("app", "app.py"), outer, helper, box, run, sibling, module_helper),
        calls=(body, attribute),
    )

    resolutions = resolve_name_calls([app])

    assert len(resolutions) == 1
    assert resolutions[0].method == "local-name"
    assert resolutions[0].owner == _ref(run)
    assert resolutions[0].targets == (_ref(helper),)


def test_a_method_does_not_see_another_method_of_its_class() -> None:
    box = _function("Token", "app.Token", "app.py", 1, "app", 6, kind="class")
    helper = _function("helper", "app.Token.helper", "app.py", 2, "app.Token", 3, kind="method")
    run = _function("run", "app.Token.run", "app.py", 4, "app.Token", 6, kind="method")
    call = _call("app.Token.run", "helper", "app.py", 5)
    app = _extract(
        "app.py",
        "app",
        (_module("app", "app.py"), box, helper, run),
        calls=(call,),
    )

    resolution = resolve_name_calls([app])[0]

    assert resolution.state == "unresolved"
    assert resolution.method == ""
    assert resolution.targets == ()
    assert resolution.owner == _ref(run)


def test_a_call_written_in_the_class_body_does_not_see_the_methods() -> None:
    box = _function("Token", "app.Token", "app.py", 1, "app", 4, kind="class")
    helper = _function("helper", "app.Token.helper", "app.py", 3, "app.Token", 4, kind="method")
    call = _call("app.Token", "helper", "app.py", 2)
    app = _extract("app.py", "app", (_module("app", "app.py"), box, helper), calls=(call,))

    resolution = resolve_name_calls([app])[0]

    assert resolution.state == "unresolved"
    assert resolution.owner == _ref(box)
    assert resolution.targets == ()


def test_two_definitions_of_one_name_are_a_candidate() -> None:
    first = _function("f", "app.f", "app.py", 1, "app", 2)
    second = _function("f", "app.f", "app.py", 4, "app", 5)
    run = _function("run", "app.run", "app.py", 7, "app", 9)
    call = _call("app.run", "f", "app.py", 8)
    app = _extract(
        "app.py",
        "app",
        (_module("app", "app.py"), first, second, run),
        calls=(call,),
    )

    resolution = resolve_name_calls([app])[0]

    assert resolution.state == "candidate"
    assert resolution.method == "local-name"
    assert resolution.targets == (_ref(first), _ref(second))


def test_two_nested_definitions_stop_the_walk() -> None:
    module_helper = _function("helper", "app.helper", "app.py", 1, "app", 2)
    first = _function("helper", "app.outer.helper", "app.py", 4, "app.outer", 5)
    second = _function("helper", "app.outer.helper", "app.py", 6, "app.outer", 7)
    run = _function("run", "app.outer.run", "app.py", 8, "app.outer", 10)
    outer = _function("outer", "app.outer", "app.py", 3, "app", 11)
    call = _call("app.outer.run", "helper", "app.py", 9)
    app = _extract(
        "app.py",
        "app",
        (_module("app", "app.py"), module_helper, outer, first, second, run),
        calls=(call,),
    )

    resolution = resolve_name_calls([app])[0]

    assert resolution.state == "candidate"
    assert resolution.method == "local-name"
    assert resolution.targets == (_ref(first), _ref(second))


def test_len_and_print_are_builtins_and_another_missing_name_is_unresolved() -> None:
    run = _function("run", "app.run", "app.py", 1, "app", 5)
    calls = (
        _call("app.run", "len", "app.py", 2),
        _call("app.run", "print", "app.py", 3),
        _call("app.run", "missing", "app.py", 4),
    )
    app = _extract("app.py", "app", (_module("app", "app.py"), run), calls=calls)

    resolutions = resolve_name_calls([app])

    assert [(item.detail, item.method, item.state) for item in resolutions] == [
        ("len", "builtin", "unresolved"),
        ("print", "builtin", "unresolved"),
        ("missing", "", "unresolved"),
    ]
    assert all(item.targets == () for item in resolutions)


def test_a_local_definition_named_len_is_not_a_builtin() -> None:
    defined = _function("len", "app.len", "app.py", 1, "app", 2)
    run = _function("run", "app.run", "app.py", 4, "app", 6)
    call = _call("app.run", "len", "app.py", 5)
    app = _extract("app.py", "app", (_module("app", "app.py"), defined, run), calls=(call,))

    resolution = resolve_name_calls([app])[0]

    assert resolution.method == "local-name"
    assert resolution.targets == (_ref(defined),)


def test_an_import_inside_a_function_is_visible_only_there() -> None:
    other = _function("helper", "other.helper", "other.py", 1, "other", 2)
    run = _function("run", "app.run", "app.py", 1, "app", 4)
    sibling = _function("sibling", "app.sibling", "app.py", 6, "app", 8)
    imported = _import("other", "helper", None, "app.run", "app.py", 2)
    inside = _call("app.run", "helper", "app.py", 3)
    outside = _call("app.sibling", "helper", "app.py", 7)
    app = _extract(
        "app.py",
        "app",
        (_module("app", "app.py"), run, sibling),
        (imported,),
        (inside, outside),
    )
    other_module = _extract("other.py", "other", (_module("other", "other.py"), other))

    resolutions = resolve_name_calls([other_module, app])

    assert resolutions[0].method == "imported-name"
    assert resolutions[0].state == "resolved"
    assert resolutions[0].owner == _ref(run)
    assert resolutions[0].targets == (_ref(other),)
    assert resolutions[1].method == ""
    assert resolutions[1].state == "unresolved"
    assert resolutions[1].owner == _ref(sibling)


def test_an_unresolved_import_inside_a_function_hides_the_outer_name() -> None:
    defined = _function("helper", "app.helper", "app.py", 1, "app", 2)
    run = _function("run", "app.run", "app.py", 4, "app", 7)
    imported = _import("missing", "helper", None, "app.run", "app.py", 5)
    call = _call("app.run", "helper", "app.py", 6)
    app = _extract(
        "app.py",
        "app",
        (_module("app", "app.py"), defined, run),
        (imported,),
        (call,),
    )

    resolution = resolve_name_calls([app])[0]

    assert resolution.method == "imported-name"
    assert resolution.state == "unresolved"
    assert resolution.targets == ()


def test_two_imported_definitions_make_the_call_a_candidate() -> None:
    shared_first = _function("helper", "pkg.helper", "left.py", 1, "pkg", 2)
    shared_second = _function("helper", "pkg.helper", "right.py", 1, "pkg", 2)
    run = _function("run", "app.run", "app.py", 2, "app", 4)
    imported = _import("pkg", "helper", None, "app", "app.py", 1)
    call = _call("app.run", "helper", "app.py", 3)
    app = _extract(
        "app.py",
        "app",
        (_module("app", "app.py"), run),
        (imported,),
        (call,),
    )

    resolution = resolve_name_calls(
        [
            _extract("left.py", "pkg", (_module("pkg", "left.py"), shared_first)),
            _extract("right.py", "pkg", (_module("pkg", "right.py"), shared_second)),
            app,
        ]
    )[0]

    assert resolution.state == "candidate"
    assert resolution.method == "imported-name"
    assert resolution.targets == (_ref(shared_first), _ref(shared_second))


def test_a_later_import_replaces_the_name_the_call_sees() -> None:
    early = _function("helper", "early.helper", "early.py", 1, "early", 2)
    late = _function("helper", "late.helper", "late.py", 1, "late", 2)
    run = _function("run", "app.run", "app.py", 3, "app", 5)
    imports = (
        _import("early", "helper", None, "app", "app.py", 1),
        _import("late", "helper", None, "app", "app.py", 2),
    )
    call = _call("app.run", "helper", "app.py", 4)
    app = _extract("app.py", "app", (_module("app", "app.py"), run), imports, (call,))

    resolution = resolve_name_calls(
        [
            _extract("early.py", "early", (_module("early", "early.py"), early)),
            _extract("late.py", "late", (_module("late", "late.py"), late)),
            app,
        ]
    )[0]

    assert resolution.method == "imported-name"
    assert resolution.targets == (_ref(late),)


def test_attribute_and_other_calls_are_left_untouched() -> None:
    run = _function("run", "app.run", "app.py", 1, "app", 4)
    calls = (
        _call("app.run", "self.helper", "app.py", 2, form="attribute"),
        _call("app.run", "funcs[0]", "app.py", 3, form="other"),
    )
    app = _extract("app.py", "app", (_module("app", "app.py"), run), calls=calls)

    assert resolve_name_calls([app]) == ()


def test_parsed_source_resolves_the_nested_call_and_the_imported_call() -> None:
    auth = parse_source("src/auth.py", "def validate_token(token):\n    return len(token)\n")
    api = parse_source(
        "src/api.py",
        "from src.auth import validate_token as vt\n"
        "\n"
        "def handle_request(token):\n"
        "    def helper(value):\n"
        "        return value\n"
        "\n"
        "    if vt(token):\n"
        "        return helper(token)\n",
    )

    resolutions = resolve_name_calls([auth, api])
    by_line = {item.line: item for item in resolutions}

    assert by_line[2].detail == "len"
    assert by_line[2].method == "builtin"
    assert by_line[2].state == "unresolved"
    assert by_line[7].detail == "vt"
    assert by_line[7].method == "imported-name"
    assert by_line[7].targets[0].qualified_name == "src.auth.validate_token"
    assert by_line[8].detail == "helper"
    assert by_line[8].method == "local-name"
    assert by_line[8].targets[0].qualified_name == "src.api.handle_request.helper"
