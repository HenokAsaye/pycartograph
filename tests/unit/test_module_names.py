"""Files are named the way the code imports them, so links cross files."""

from pathlib import Path

from pycartograph.graph.builder import build_graph
from pycartograph.parsing import absolute_imports, import_module_names, parse_source
from pycartograph.project import Project
from pycartograph.symbols.resolver import bind_imports, resolve


def test_a_src_layout_package_drops_the_folder_its_imports_leave_out() -> None:
    paths = [
        "src/pkg/__init__.py",
        "src/pkg/core.py",
        "src/pkg/sub/__init__.py",
        "src/pkg/sub/deep.py",
    ]

    names = import_module_names(paths, ["pkg.core", "pkg.sub.deep"])

    assert names == {
        "src/pkg/__init__.py": "pkg",
        "src/pkg/core.py": "pkg.core",
        "src/pkg/sub/__init__.py": "pkg.sub",
        "src/pkg/sub/deep.py": "pkg.sub.deep",
    }


def test_code_that_imports_through_the_folder_keeps_it_in_the_name() -> None:
    names = import_module_names(["src/auth.py", "src/api.py"], ["src.auth"])

    assert names == {"src/auth.py": "src.auth", "src/api.py": "src.api"}


def test_without_an_import_to_go_by_the_name_is_the_dotted_path() -> None:
    names = import_module_names(["tests/unit/test_a.py", "src/pkg/__init__.py"], [])

    assert names == {"tests/unit/test_a.py": "tests.unit.test_a", "src/pkg/__init__.py": "src.pkg"}


def test_absolute_imports_count_the_module_and_the_imported_name() -> None:
    text = "import x.y\nfrom p import q\nfrom . import r\nfrom s import *\n"
    extract = parse_source("a.py", text)

    assert absolute_imports([extract]) == ("x.y", "p", "p.q", "s")


def test_a_name_reexported_by_a_package_reaches_its_definition() -> None:
    init_text = "from pkg.core import helper\nfrom .util import *\n"
    init = parse_source("src/pkg/__init__.py", init_text, "pkg")
    core = parse_source("src/pkg/core.py", "def helper():\n    pass\n", "pkg.core")
    util_text = "def tool():\n    pass\ndef _private():\n    pass\n"
    util = parse_source("src/pkg/util.py", util_text, "pkg.util")
    app = parse_source("src/pkg/app.py", "from pkg import helper, tool, _private\n", "pkg.app")

    bound = bind_imports((init, core, util, app))

    assert [ref.qualified_name for ref in bound.bound("pkg.app", "helper")] == ["pkg.core.helper"]
    assert [ref.qualified_name for ref in bound.bound("pkg.app", "tool")] == ["pkg.util.tool"]
    assert bound.bound("pkg.app", "_private") == ()


def test_a_reexport_cycle_ends_unresolved() -> None:
    first = parse_source("a.py", "from b import thing\n", "a")
    second = parse_source("b.py", "from a import thing\n", "b")

    bound = bind_imports((first, second))

    assert bound.bound("a", "thing") == ()
    assert bound.bound("b", "thing") == ()


def test_an_import_spelled_with_the_folder_reaches_the_renamed_module() -> None:
    core = parse_source("src/pkg/core.py", "def helper():\n    pass\n", "pkg.core")
    app = parse_source("src/pkg/app.py", "from src.pkg.core import helper\n", "pkg.app")

    bound = bind_imports((core, app))

    assert [ref.qualified_name for ref in bound.bound("pkg.app", "helper")] == ["pkg.core.helper"]


def test_calls_through_a_package_resolve_across_files(tmp_path: Path) -> None:
    package = tmp_path / "src" / "pkg"
    package.mkdir(parents=True)
    (tmp_path / "pyproject.toml").write_text("", encoding="utf-8")
    (package / "__init__.py").write_text("from pkg.core import helper\n", encoding="utf-8")
    (package / "core.py").write_text("def helper():\n    return 1\n", encoding="utf-8")
    (package / "app.py").write_text(
        "import pkg\nfrom pkg import helper\n\n"
        "def run():\n    helper()\n    pkg.helper()\n    unknown()\n",
        encoding="utf-8",
    )

    graph = Project.open(tmp_path).graph()
    calls = {
        (edge.evidence.detail, edge.target_id, edge.evidence.state)
        for edge in graph.edges
        if edge.kind == "CALLS" and edge.source_id == "pkg.app::function::run"
    }

    assert calls == {
        ("helper", "pkg.core::function::helper", "resolved"),
        ("pkg.helper", "pkg.core::function::helper", "resolved"),
        ("unknown", None, "unresolved"),
    }


def test_resolution_still_works_on_path_names() -> None:
    auth = parse_source("src/auth.py", "def check():\n    pass\n")
    api = parse_source("src/api.py", "from src.auth import check\n\ndef handle():\n    check()\n")

    _index, found = resolve((auth, api))
    calls = [item for item in found if item.kind == "call"]

    assert [(item.state, [ref.qualified_name for ref in item.targets]) for item in calls] == [
        ("resolved", ["src.auth.check"]),
    ]


def test_importing_a_module_level_constant_points_at_its_module() -> None:
    models = parse_source("src/pkg/models.py", "EdgeKind = int\n", "pkg.models")
    app = parse_source("src/pkg/app.py", "from pkg.models import EdgeKind\n", "pkg.app")

    bound = bind_imports((models, app))
    imports = [r for r in bound.resolutions() if r.kind == "import" and r.detail == "EdgeKind"]
    resolution = imports[0]

    assert resolution.state == "resolved"
    assert resolution.method == "module"
    assert [ref.qualified_name for ref in resolution.targets] == ["pkg.models"]
    # The constant has no node, so the name stays unbound and calls never
    # mis-resolve to the module.
    assert bound.bound("pkg.app", "EdgeKind") == ()


def test_a_relative_import_of_a_constant_points_at_the_submodule() -> None:
    constants = parse_source("src/pkg/constants.py", "WIDTH = 80\n", "pkg.constants")
    init = parse_source("src/pkg/__init__.py", "from .constants import WIDTH\n", "pkg")

    bound = bind_imports((constants, init))
    resolution = next(r for r in bound.resolutions() if r.kind == "import" and r.detail == "WIDTH")

    assert resolution.state == "resolved"
    assert resolution.method == "module"
    assert [ref.qualified_name for ref in resolution.targets] == ["pkg.constants"]


def test_an_external_name_import_stays_unresolved() -> None:
    app = parse_source("src/pkg/app.py", "from elsewhere import THING\n", "pkg.app")

    bound = bind_imports((app,))
    resolution = next(r for r in bound.resolutions() if r.kind == "import" and r.detail == "THING")

    assert resolution.state == "unresolved"
    assert resolution.method == "external"
    assert resolution.targets == ()


def test_the_graph_links_a_constant_import_to_its_module() -> None:
    constants = parse_source("src/pkg/constants.py", "WIDTH = 80\n", "pkg.constants")
    app = parse_source("src/pkg/app.py", "from pkg.constants import WIDTH\n", "pkg.app")

    _index, resolutions = resolve((constants, app))
    graph = build_graph((constants, app), resolutions)
    edge = next(e for e in graph.edges if e.kind == "IMPORTS" and e.evidence.detail == "WIDTH")
    target = next(node for node in graph.nodes if node.id == edge.target_id)

    assert edge.evidence.state == "resolved"
    assert edge.evidence.method == "module"
    assert target.kind == "module"
    assert target.qualified_name == "pkg.constants"
    assert edge.source_id.startswith("pkg.app::module::")
