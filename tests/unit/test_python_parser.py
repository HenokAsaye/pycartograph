"""Parser tests use source strings. They do not build a graph."""

import sys
from pathlib import Path

import pytest

from pycartograph.parsing import parse_source
from pycartograph.parsing.python_parser import module_name_from_path
from pycartograph.repository.models import ScanOptions
from pycartograph.repository.scanner import scan


def _names(extract, kind: str) -> list[str]:
    return [item.qualified_name for item in extract.definitions if item.kind == kind]


def test_module_name_follows_the_path() -> None:
    assert module_name_from_path("src/auth.py") == "src.auth"
    assert module_name_from_path("src/pkg/__init__.py") == "src.pkg"
    assert module_name_from_path("top.py") == "top"
    assert module_name_from_path("__init__.py") == "__init__"


def test_parse_records_the_auth_example() -> None:
    text = (
        "from src.auth import validate_token\n"
        "\n"
        "def handle_request(token):\n"
        "    if validate_token(token):\n"
        '        return {"status": "accepted"}\n'
        '    return {"status": "rejected"}\n'
    )

    extract = parse_source("src/api.py", text)

    assert extract.errors == ()
    assert extract.module_name == "src.api"
    assert _names(extract, "module") == ["src.api"]
    assert _names(extract, "function") == ["src.api.handle_request"]
    module = extract.definitions[0]
    function = extract.definitions[1]
    assert (module.span.end_line, module.span.end_col) >= (
        function.span.end_line,
        function.span.end_col,
    )
    assert extract.imports[0].module == "src.auth"
    assert extract.imports[0].name == "validate_token"
    assert extract.imports[0].level == 0
    call = extract.calls[0]
    assert call.caller_qualified_name == "src.api.handle_request"
    assert call.callee == "validate_token"
    assert call.form == "name"
    assert call.span.start_line == 4


def test_parse_records_classes_methods_and_bases() -> None:
    text = (
        "class Token(Base):\n"
        "    def validate(self, token):\n"
        "        return len(token)\n"
        "\n"
        "    async def refresh(self):\n"
        "        self.validate(self.value)\n"
    )

    extract = parse_source("src/auth.py", text)
    token = next(item for item in extract.definitions if item.kind == "class")
    method = next(item for item in extract.definitions if item.name == "validate")
    refresh = next(item for item in extract.definitions if item.name == "refresh")

    assert token.qualified_name == "src.auth.Token"
    assert token.bases == ("Base",)
    assert token.parent == "src.auth"
    assert method.kind == "method"
    assert method.qualified_name == "src.auth.Token.validate"
    assert method.parent == "src.auth.Token"
    assert method.span.start_line == 2
    assert method.span.end_line == 3
    assert refresh.is_async is True
    assert extract.calls[0].callee == "len"
    assert extract.calls[1].callee == "self.validate"
    assert extract.calls[1].form == "attribute"
    assert extract.calls[1].caller_qualified_name == "src.auth.Token.refresh"


def test_nested_function_is_not_a_method() -> None:
    text = (
        "class Token:\n"
        "    def validate(self):\n"
        "        def inner():\n"
        "            helper()\n"
        "        return inner\n"
    )

    extract = parse_source("auth.py", text)
    inner = next(item for item in extract.definitions if item.name == "inner")

    assert inner.kind == "function"
    assert inner.qualified_name == "auth.Token.validate.inner"
    assert extract.calls[0].caller_qualified_name == "auth.Token.validate.inner"
    assert extract.calls[0].callee == "helper"


def test_imports_keep_aliases_and_relative_level() -> None:
    text = """\
import os.path as osp
from .auth import validate_token as vt
from ..pkg import *
"""

    extract = parse_source("src/api.py", text)

    assert (extract.imports[0].module, extract.imports[0].alias, extract.imports[0].level) == (
        "os.path",
        "osp",
        0,
    )
    assert (extract.imports[1].module, extract.imports[1].name, extract.imports[1].alias) == (
        "auth",
        "validate_token",
        "vt",
    )
    assert extract.imports[1].level == 1
    assert extract.imports[2].name == "*"
    assert extract.imports[2].level == 2
    assert extract.imports[2].module == "pkg"


def test_decorators_and_defaults_belong_to_the_enclosing_scope() -> None:
    text = """\
def deco(fn):
    return fn

@deco()
def target(value=helper()):
    return value
"""

    extract = parse_source("mod.py", text)
    callers = [call.caller_qualified_name for call in extract.calls]

    assert callers == ["mod", "mod"]
    assert [call.callee for call in extract.calls] == ["deco", "helper"]
    assert extract.calls[0].span.start_line == 4


def test_other_call_forms_are_kept_unresolved() -> None:
    text = "def run(funcs):\n    return funcs[0]()\n"

    extract = parse_source("mod.py", text)

    assert extract.calls[0].form == "other"
    assert extract.calls[0].callee == "funcs[0]"
    assert extract.calls[0].caller_qualified_name == "mod.run"


def test_syntax_error_is_recorded_and_does_not_raise() -> None:
    extract = parse_source("src/broken.py", "def broken(\n")

    assert extract.definitions == ()
    assert extract.calls == ()
    assert extract.module_name == "src.broken"
    assert extract.errors[0].path == "src/broken.py"
    assert extract.errors[0].line == 1
    assert extract.errors[0].message


def test_parser_accepts_a_scanner_record(tmp_path: Path) -> None:
    source = tmp_path / "src" / "auth.py"
    source.parent.mkdir()
    source.write_text("def validate_token(token):\n    return token\n", encoding="utf-8")

    scanned = scan(tmp_path, ScanOptions(discover_root=False))
    extract = parse_source(scanned.files[0].relative_path, scanned.files[0].text)

    assert extract.path == "src/auth.py"
    assert _names(extract, "function") == ["src.auth.validate_token"]


def _calls(extract) -> list[tuple[str, str, str]]:
    return [(call.caller_qualified_name, call.form, call.callee) for call in extract.calls]


def test_module_names_cover_packages_and_windows_separators() -> None:
    assert module_name_from_path("pkg/__main__.py") == "pkg.__main__"
    assert module_name_from_path("src\\auth.py") == "src.auth"
    assert module_name_from_path("pkg\\__init__.py") == "pkg"
    assert module_name_from_path("./src/../pkg/auth.py") == "pkg.auth"
    assert module_name_from_path(".py") == ".py"


def test_empty_file_is_a_module_with_no_error() -> None:
    extract = parse_source("empty.py", "")

    assert extract.errors == ()
    assert _names(extract, "module") == ["empty"]
    assert extract.calls == ()
    assert extract.imports == ()


def test_imports_cover_several_names_and_import_inside_a_function() -> None:
    text = """\
import a, b as c
from m import x, y as z
from . import local

def load():
    import hidden
    return hidden.go()
"""
    extract = parse_source("pkg/api.py", text)

    assert [
        (item.module, item.name, item.alias, item.level, item.holder_qualified_name)
        for item in extract.imports
    ] == [
        ("a", None, None, 0, "pkg.api"),
        ("b", None, "c", 0, "pkg.api"),
        ("m", "x", None, 0, "pkg.api"),
        ("m", "y", "z", 0, "pkg.api"),
        (None, "local", None, 1, "pkg.api"),
        ("hidden", None, None, 0, "pkg.api.load"),
    ]
    assert ("pkg.api.load", "attribute", "hidden.go") in _calls(extract)


def test_each_imported_name_keeps_its_own_span() -> None:
    text = """\
import alpha, beta as b
from pkg import (
    x,
    y as z,
)
"""
    extract = parse_source("mod.py", text)
    recorded = [
        (item.name or item.module, item.span.start_line, item.span.start_col, item.span.end_col)
        for item in extract.imports
    ]

    assert recorded == [
        ("alpha", 1, 7, 12),
        ("beta", 1, 14, 23),
        ("x", 3, 4, 5),
        ("y", 4, 4, 10),
    ]


def test_form_feed_stays_on_the_same_line_as_the_module() -> None:
    extract = parse_source("mod.py", "def f():\n    pass\f\n")
    module = extract.definitions[0]
    function = next(item for item in extract.definitions if item.kind == "function")

    assert module.span.end_line == function.span.end_line == 2
    assert module.span.end_col == len("    pass\f")


@pytest.mark.skipif(
    sys.version_info < (3, 12),
    reason="PEP 695 generic syntax (def f[T]) only parses on Python 3.12+",
)
def test_bare_decorators_annotations_and_type_bounds_are_calls() -> None:
    text = """\
@deco
@a.b.c
def f[T: bound()](value: helper(), /) -> ret():
    pass

class Box(Base, metaclass=Meta):
    @property
    def value(self):
        return 1
"""
    extract = parse_source("mod.py", text)
    function = next(item for item in extract.definitions if item.name == "f")
    box = next(item for item in extract.definitions if item.name == "Box")

    assert function.span.start_line == 1
    assert function.is_async is False
    assert ("mod", "name", "deco") in _calls(extract)
    assert ("mod", "attribute", "a.b.c") in _calls(extract)
    assert ("mod", "name", "bound") in _calls(extract)
    assert ("mod", "name", "helper") in _calls(extract)
    assert ("mod", "name", "ret") in _calls(extract)
    assert box.bases == ("Base",)
    assert box.keywords == ("metaclass=Meta",)
    assert box.span.start_line == 6
    assert ("mod.Box", "name", "property") in _calls(extract)


def test_async_nested_classes_and_repeated_names() -> None:
    text = """\
async def main():
    await helper()

class Outer:
    class Inner(Base):
        def m(self):
            self.n()

def f():
    pass

def f():
    a.b.c()
    super().method()
"""
    extract = parse_source("pkg/mod.py", text)
    main = next(item for item in extract.definitions if item.name == "main")
    method = next(item for item in extract.definitions if item.qualified_name.endswith(".m"))
    functions = [item for item in extract.definitions if item.name == "f"]

    assert main.is_async is True
    assert main.kind == "function"
    assert method.kind == "method"
    assert method.qualified_name == "pkg.mod.Outer.Inner.m"
    assert len(functions) == 2
    assert functions[0].span.start_line != functions[1].span.start_line
    assert ("pkg.mod.f", "attribute", "a.b.c") in _calls(extract)
    assert ("pkg.mod.f", "other", "super().method") in _calls(extract)
    assert ("pkg.mod.f", "name", "super") in _calls(extract)


def test_calls_inside_strings_matches_and_assignments_stay_with_the_function() -> None:
    text = """\
def f(items):
    if (flag := ready()):
        pass
    label = f"{format(items)}"
    match items:
        case _:
            helper()
    return [render(item) for item in items]
"""
    extract = parse_source("mod.py", text)
    callees = [call.callee for call in extract.calls]

    assert callees == ["ready", "format", "helper", "render"]
    assert {call.caller_qualified_name for call in extract.calls} == {"mod.f"}


def test_unicode_names_and_non_syntax_failures_do_not_raise() -> None:
    named = parse_source("mod.py", "def naïve():\n    return 1\n")
    assert _names(named, "function") == ["mod.naïve"]

    broken = parse_source("mod.py", "\x00")
    assert broken.definitions == ()
    assert broken.errors[0].message

    indented = parse_source("mod.py", "def f():\npass\n")
    assert indented.errors[0].line == 2
    assert indented.errors[0].column == 0


def test_deeply_nested_source_is_reported_instead_of_raising(monkeypatch) -> None:
    expression = "0"
    for _ in range(400):
        expression = f"({expression})"
    extract = parse_source("mod.py", f"value = {expression}\n")

    assert extract.definitions == ()
    assert extract.errors[0].message == "too many nested parentheses"

    from pycartograph.parsing import python_parser

    def _too_deep(self, node) -> None:
        raise RecursionError

    monkeypatch.setattr(python_parser._Extractor, "visit", _too_deep)
    nested = parse_source("mod.py", "value = 1\n")

    assert nested.definitions == ()
    assert nested.errors[0].message == "source is nested too deeply to parse"

    def _reject(*args, **kwargs):
        raise ValueError("source code string cannot contain null bytes")

    monkeypatch.setattr(python_parser.ast, "parse", _reject)
    rejected = parse_source("mod.py", "value = 1\n")

    assert rejected.definitions == ()
    assert rejected.errors[0].message == "source code string cannot contain null bytes"


def test_leading_bom_is_ignored_and_signature_calls_stay_outside() -> None:
    text = """\
\ufeff#!/usr/bin/env python3
class C(*bases, metaclass=Meta(), **extra()):
    @bare
    def m(self, x: helper() = fallback()) -> ret():
        body()
"""
    extract = parse_source("mod.py", text)
    method = next(item for item in extract.definitions if item.name == "m")
    box = next(item for item in extract.definitions if item.name == "C")

    assert extract.errors == ()
    assert method.kind == "method"
    assert method.span.start_line == 3
    assert box.bases == ("*bases",)
    assert box.keywords == ("metaclass=Meta()", "**extra()")
    assert [call.callee for call in extract.calls] == [
        "Meta",
        "extra",
        "bare",
        "fallback",
        "helper",
        "ret",
        "body",
    ]
    assert [call.caller_qualified_name for call in extract.calls] == [
        "mod",
        "mod",
        "mod.C",
        "mod.C",
        "mod.C",
        "mod.C",
        "mod.C.m",
    ]


def test_long_chains_do_not_drop_the_module() -> None:
    names = ["obj", *(f"a{index}" for index in range(1500))]
    added = "+".join(["1"] * 1500) + "+tail()"
    text = f"def f():\n    return {'.'.join(names)}()\n    return {added}\n"
    extract = parse_source("mod.py", text)

    assert extract.errors == ()
    assert _names(extract, "function") == ["mod.f"]
    assert [(call.form, call.callee) for call in extract.calls] == [
        ("attribute", ".".join(names)),
        ("name", "tail"),
    ]


def _by_name(extract, name: str):
    return next(item for item in extract.definitions if item.name == name)


def test_a_main_guard_marks_the_module_and_the_function_it_calls() -> None:
    text = (
        "def main():\n    pass\n\n\ndef other():\n    pass\n\n\n"
        "if __name__ == '__main__':\n    main()\n"
    )
    extract = parse_source("app.py", text)

    assert _by_name(extract, "app").is_entrypoint is True
    assert _by_name(extract, "main").is_entrypoint is True
    assert _by_name(extract, "other").is_entrypoint is False


def test_a_main_guard_reads_the_function_wrapped_in_sys_exit() -> None:
    text = (
        "import sys\n\n\ndef run():\n    pass\n\n\n"
        "if __name__ == '__main__':\n    sys.exit(run())\n"
    )
    extract = parse_source("app.py", text)

    assert _by_name(extract, "run").is_entrypoint is True


def test_a_module_without_a_guard_has_no_entry_point() -> None:
    extract = parse_source("lib.py", "def helper():\n    pass\n")

    assert all(item.is_entrypoint is False for item in extract.definitions)


def test_a_dunder_main_file_is_an_entry_module() -> None:
    extract = parse_source("pkg/__main__.py", "def go():\n    pass\n")

    assert _by_name(extract, "__main__").is_entrypoint is True


def test_the_module_contains_a_last_line_with_non_ascii_text() -> None:
    from pycartograph.graph.builder import build_graph

    text = "def f():\n    return 'à' == 'é'\n"
    extract = parse_source("mod.py", text)
    module, function = extract.definitions

    assert module.span.end_col == len("    return 'à' == 'é'".encode())
    end = (function.span.end_line, function.span.end_col)
    assert (module.span.end_line, module.span.end_col) >= end
    build_graph([extract])
