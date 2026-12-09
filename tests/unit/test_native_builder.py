"""The native builder, when built, must match the pure Python builder exactly."""

from __future__ import annotations

import pytest

from pycartograph.graph import native
from pycartograph.graph.builder import _build_graph_native, _build_graph_python
from pycartograph.parsing.python_parser import parse_source
from pycartograph.symbols.models import Resolution, SymbolRef

pytestmark = pytest.mark.skipif(native.build is None, reason="native builder not compiled")

SOURCE = """
import os


class Service:
    def start(self):
        return run()


def run():
    return Service()


async def main():
    return await run()
"""


def _ref(qualified_name: str, line: int, col: int) -> SymbolRef:
    return SymbolRef(qualified_name=qualified_name, path="app.py", start_line=line, start_col=col)


def test_native_matches_python_on_a_module() -> None:
    extract = parse_source("app.py", SOURCE)

    native_graph = _build_graph_native([extract], ())
    python_graph = _build_graph_python([extract], ())

    assert native_graph.nodes == python_graph.nodes
    assert native_graph.edges == python_graph.edges


def test_native_matches_python_with_resolutions() -> None:
    extract = parse_source("app.py", SOURCE)
    run_def = next(d for d in extract.definitions if d.qualified_name == "app.run")
    service_def = next(d for d in extract.definitions if d.qualified_name == "app.Service")
    resolutions = (
        Resolution(
            kind="call",
            owner=_ref("app.run", run_def.span.start_line, run_def.span.start_col),
            targets=(_ref("app.Service", service_def.span.start_line, service_def.span.start_col),),
            state="resolved",
            method="name",
            path="app.py",
            line=run_def.span.start_line,
        ),
    )

    native_graph = _build_graph_native([extract], resolutions)
    python_graph = _build_graph_python([extract], resolutions)

    assert native_graph.nodes == python_graph.nodes
    assert native_graph.edges == python_graph.edges


def test_native_reports_unknown_symbol_like_python() -> None:
    extract = parse_source("app.py", SOURCE)
    bad = Resolution(
        kind="call",
        owner=_ref("app.nope", 2, 0),
        targets=(),
        state="unresolved",
        method="name",
        path="app.py",
        line=2,
    )

    with pytest.raises(Exception) as native_error:
        _build_graph_native([extract], (bad,))
    with pytest.raises(Exception) as python_error:
        _build_graph_python([extract], (bad,))

    assert str(native_error.value) == str(python_error.value)
