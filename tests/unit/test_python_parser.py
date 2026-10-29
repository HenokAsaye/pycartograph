"""Parser tests use source strings. They do not build a graph."""

from pathlib import Path

from changegraph.parsing import parse_source
from changegraph.parsing.python_parser import module_name_from_path
from changegraph.repository.models import ScanOptions
from changegraph.repository.scanner import scan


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
