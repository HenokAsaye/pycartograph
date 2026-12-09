"""Attribute calls are resolved from hand-written extracts and parsed files."""

from pycartograph.parsing import parse_source
from pycartograph.symbols.models import (
    CallRef,
    Definition,
    ImportRef,
    ModuleExtract,
    Resolution,
    ResolutionState,
    SourceSpan,
    SymbolRef,
)
from pycartograph.symbols.resolver import resolve_attribute_calls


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


def _call(caller: str, callee: str, path: str, line: int, form: str = "attribute") -> CallRef:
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


def _inherits(
    class_def: Definition,
    *bases: Definition,
    state: ResolutionState = "resolved",
) -> Resolution:
    return Resolution(
        "inherits",
        _ref(class_def),
        tuple(_ref(base) for base in bases),
        state,
        "base-name",
        class_def.span.path,
        class_def.span.start_line,
    )


def test_an_imported_module_attribute_points_at_the_module_definition() -> None:
    token = _function("validate_token", "src.auth.validate_token", "src/auth.py", 1, "src.auth", 3)
    auth = _extract("src/auth.py", "src.auth", (_module("src.auth", "src/auth.py"), token))
    run = _function("run", "app.run", "app.py", 2, "app", 4)
    imported = _import("src.auth", None, "auth", "app", "app.py", 1)
    call = _call("app.run", "auth.validate_token", "app.py", 3)
    app = _extract("app.py", "app", (_module("app", "app.py"), run), (imported,), (call,))

    resolution = resolve_attribute_calls([auth, app])[0]

    assert resolution.state == "resolved"
    assert resolution.method == "imported-name"
    assert resolution.detail == "auth.validate_token"
    assert resolution.owner == _ref(run)
    assert resolution.targets == (_ref(token),)


def test_a_member_called_on_an_imported_class_resolves_across_modules() -> None:
    lib = parse_source(
        "src/pkg/lib.py",
        "class Tool:\n    @staticmethod\n    def run():\n        pass\n",
        "pkg.lib",
    )
    app = parse_source(
        "src/pkg/app.py",
        "from pkg.lib import Tool\n\n\ndef go():\n    Tool.run()\n",
        "pkg.app",
    )

    resolution = next(r for r in resolve_attribute_calls([lib, app]) if r.detail == "Tool.run")

    assert resolution.state == "resolved"
    assert resolution.method == "imported-name"
    assert [ref.qualified_name for ref in resolution.targets] == ["pkg.lib.Tool.run"]
    # The call crosses a module boundary: caller is pkg.app, target is pkg.lib.
    assert resolution.owner.qualified_name == "pkg.app.go"


def test_two_definitions_on_the_imported_module_are_a_candidate() -> None:
    first = _function("validate_token", "src.auth.validate_token", "src/auth.py", 1, "src.auth", 2)
    second = _function("validate_token", "src.auth.validate_token", "src/auth.py", 4, "src.auth", 5)
    auth = _extract(
        "src/auth.py",
        "src.auth",
        (_module("src.auth", "src/auth.py"), first, second),
    )
    run = _function("run", "app.run", "app.py", 2, "app", 4)
    imported = _import("src.auth", None, "auth", "app", "app.py", 1)
    call = _call("app.run", "auth.validate_token", "app.py", 3)
    app = _extract("app.py", "app", (_module("app", "app.py"), run), (imported,), (call,))

    resolution = resolve_attribute_calls([auth, app])[0]

    assert resolution.state == "candidate"
    assert resolution.method == "imported-name"
    assert resolution.targets == (_ref(first), _ref(second))


def test_a_local_definition_hides_an_imported_module() -> None:
    token = _function("validate_token", "src.auth.validate_token", "src/auth.py", 1, "src.auth", 2)
    auth = _extract("src/auth.py", "src.auth", (_module("src.auth", "src/auth.py"), token))
    local = _function("auth", "app.run.auth", "app.py", 3, "app.run", 4)
    run = _function("run", "app.run", "app.py", 2, "app", 6)
    imported = _import("src.auth", None, "auth", "app", "app.py", 1)
    call = _call("app.run", "auth.validate_token", "app.py", 5)
    app = _extract(
        "app.py",
        "app",
        (_module("app", "app.py"), run, local),
        (imported,),
        (call,),
    )

    resolution = resolve_attribute_calls([auth, app])[0]

    assert resolution.state == "unresolved"
    assert resolution.method == ""
    assert resolution.targets == ()


def test_an_import_of_a_function_is_not_a_module_attribute() -> None:
    token = _function("validate_token", "src.auth.validate_token", "src/auth.py", 1, "src.auth", 2)
    auth = _extract("src/auth.py", "src.auth", (_module("src.auth", "src/auth.py"), token))
    run = _function("run", "app.run", "app.py", 2, "app", 4)
    imported = _import("src.auth", "validate_token", "auth", "app", "app.py", 1)
    call = _call("app.run", "auth.missing", "app.py", 3)
    app = _extract("app.py", "app", (_module("app", "app.py"), run), (imported,), (call,))

    resolution = resolve_attribute_calls([auth, app])[0]

    assert resolution.state == "unresolved"
    assert resolution.method == "imported-name"
    assert resolution.targets == ()


def test_self_and_cls_use_the_method_written_on_the_callers_class() -> None:
    box = _function("Token", "app.Token", "app.py", 1, "app", 8, kind="class")
    validate = _function(
        "validate", "app.Token.validate", "app.py", 2, "app.Token", 3, kind="method"
    )
    run = _function("run", "app.Token.run", "app.py", 4, "app.Token", 6, kind="method")
    build = _function("build", "app.Token.build", "app.py", 7, "app.Token", 8, kind="method")
    calls = (
        _call("app.Token.run", "self.validate", "app.py", 5),
        _call("app.Token.build", "cls.validate", "app.py", 8),
    )
    app = _extract(
        "app.py",
        "app",
        (_module("app", "app.py"), box, validate, run, build),
        calls=calls,
    )

    resolutions = resolve_attribute_calls([app])

    assert [item.method for item in resolutions] == ["local-name", "local-name"]
    assert resolutions[0].targets == (_ref(validate),)
    assert resolutions[1].targets == (_ref(validate),)
    assert resolutions[0].owner == _ref(run)


def test_a_missing_method_uses_one_resolved_base() -> None:
    left = _function("Left", "app.Left", "app.py", 1, "app", 3, kind="class")
    helper = _function("helper", "app.Left.helper", "app.py", 2, "app.Left", 3, kind="method")
    child = _function("Child", "app.Child", "app.py", 5, "app", 8, kind="class")
    run = _function("run", "app.Child.run", "app.py", 6, "app.Child", 8, kind="method")
    call = _call("app.Child.run", "self.helper", "app.py", 7)
    app = _extract(
        "app.py",
        "app",
        (_module("app", "app.py"), left, helper, child, run),
        calls=(call,),
    )

    resolution = resolve_attribute_calls([app], (_inherits(child, left),))[0]

    assert resolution.state == "resolved"
    assert resolution.method == "inherited"
    assert resolution.targets == (_ref(helper),)


def test_several_bases_that_define_the_method_are_a_candidate() -> None:
    left = _function("Left", "app.Left", "app.py", 1, "app", 3, kind="class")
    left_helper = _function("helper", "app.Left.helper", "app.py", 2, "app.Left", 3, kind="method")
    right = _function("Right", "app.Right", "app.py", 5, "app", 7, kind="class")
    right_helper = _function(
        "helper", "app.Right.helper", "app.py", 6, "app.Right", 7, kind="method"
    )
    child = _function("Child", "app.Child", "app.py", 9, "app", 12, kind="class")
    run = _function("run", "app.Child.run", "app.py", 10, "app.Child", 12, kind="method")
    call = _call("app.Child.run", "self.helper", "app.py", 11)
    app = _extract(
        "app.py",
        "app",
        (_module("app", "app.py"), left, left_helper, right, right_helper, child, run),
        calls=(call,),
    )
    bases = (_inherits(child, left), _inherits(child, right))

    resolution = resolve_attribute_calls([app], bases)[0]

    assert resolution.state == "candidate"
    assert resolution.method == "inherited"
    assert resolution.targets == (_ref(left_helper), _ref(right_helper))


def test_a_method_on_the_class_wins_over_a_base() -> None:
    left = _function("Left", "app.Left", "app.py", 1, "app", 3, kind="class")
    base_helper = _function("helper", "app.Left.helper", "app.py", 2, "app.Left", 3, kind="method")
    child = _function("Child", "app.Child", "app.py", 5, "app", 9, kind="class")
    own = _function("helper", "app.Child.helper", "app.py", 6, "app.Child", 7, kind="method")
    run = _function("run", "app.Child.run", "app.py", 8, "app.Child", 9, kind="method")
    call = _call("app.Child.run", "self.helper", "app.py", 9)
    app = _extract(
        "app.py",
        "app",
        (_module("app", "app.py"), left, base_helper, child, own, run),
        calls=(call,),
    )

    resolution = resolve_attribute_calls([app], (_inherits(child, left),))[0]

    assert resolution.method == "local-name"
    assert resolution.targets == (_ref(own),)


def test_an_unresolved_base_is_not_searched() -> None:
    left = _function("Left", "app.Left", "app.py", 1, "app", 3, kind="class")
    helper = _function("helper", "app.Left.helper", "app.py", 2, "app.Left", 3, kind="method")
    child = _function("Child", "app.Child", "app.py", 5, "app", 8, kind="class")
    run = _function("run", "app.Child.run", "app.py", 6, "app.Child", 8, kind="method")
    call = _call("app.Child.run", "self.helper", "app.py", 7)
    app = _extract(
        "app.py",
        "app",
        (_module("app", "app.py"), left, helper, child, run),
        calls=(call,),
    )

    resolution = resolve_attribute_calls([app], (_inherits(child, state="unresolved"),))[0]

    assert resolution.state == "unresolved"
    assert resolution.targets == ()


def test_other_calls_are_dynamic_and_plain_names_are_left_untouched() -> None:
    run = _function("run", "app.run", "app.py", 1, "app", 5)
    calls = (
        _call("app.run", "helper", "app.py", 2, form="name"),
        _call("app.run", "funcs[0]", "app.py", 3, form="other"),
        _call("app.run", "super().method", "app.py", 4, form="other"),
        _call("app.run", "obj.helper", "app.py", 5),
    )
    app = _extract("app.py", "app", (_module("app", "app.py"), run), calls=calls)

    resolutions = resolve_attribute_calls([app])

    assert [(item.detail, item.method, item.state) for item in resolutions] == [
        ("funcs[0]", "dynamic", "unresolved"),
        ("super().method", "dynamic", "unresolved"),
        ("obj.helper", "", "unresolved"),
    ]


def test_parsed_source_resolves_the_module_attribute_and_marks_other_dynamic() -> None:
    auth = parse_source("src/auth.py", "def validate_token(token):\n    return token\n")
    api = parse_source(
        "src/api.py",
        "import src.auth as auth\n"
        "\n"
        "class Token:\n"
        "    def validate(self):\n"
        "        return 1\n"
        "\n"
        "    def run(self):\n"
        "        self.validate()\n"
        "        return auth.validate_token(1)\n"
        "\n"
        "def other():\n"
        "    funcs[0]()\n"
        "    super().method()\n",
    )

    resolutions = resolve_attribute_calls([auth, api])
    by_detail = {item.detail: item for item in resolutions}

    assert by_detail["self.validate"].method == "local-name"
    assert by_detail["self.validate"].targets[0].qualified_name == "src.api.Token.validate"
    assert by_detail["auth.validate_token"].method == "imported-name"
    assert by_detail["auth.validate_token"].state == "resolved"
    assert by_detail["auth.validate_token"].targets[0].qualified_name == "src.auth.validate_token"
    assert by_detail["funcs[0]"].method == "dynamic"
    assert by_detail["super().method"].method == "dynamic"
    assert "super" not in by_detail
