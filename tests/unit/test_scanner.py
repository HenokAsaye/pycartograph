"""Scanner tests use a temporary directory and never build a graph."""

from pathlib import Path

import pytest

from pycartograph.repository.models import LanguageProfile, ScanOptions, ScanRootError
from pycartograph.repository.scanner import find_root, scan


def _options(**kwargs) -> ScanOptions:
    return ScanOptions(discover_root=False, **kwargs)


def _write(path: Path, text: str = "x = 1\n") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_scan_returns_parser_records_in_tree_order(tmp_path: Path) -> None:
    _write(tmp_path / "top.py", "top = True\n")
    _write(tmp_path / "src" / "auth.py", "def validate_token(token):\n    return True\n")
    _write(tmp_path / "src" / "api.py", "from src.auth import validate_token\n")
    _write(tmp_path / "README.md", "not python\n")

    result = scan(tmp_path, _options())

    assert result.root == tmp_path.resolve()
    assert [item.relative_path for item in result.files] == [
        "src/api.py",
        "src/auth.py",
        "top.py",
    ]
    auth = result.files[1]
    assert auth.text == "def validate_token(token):\n    return True\n"
    assert auth.absolute_path == (tmp_path / "src" / "auth.py").resolve()
    assert result.errors == ()

    assert result.tree.relative_path == ""
    assert [item.relative_path for item in result.tree.files] == ["top.py"]
    assert [child.relative_path for child in result.tree.children] == ["src"]
    src = result.tree.children[0]
    assert [item.relative_path for item in src.files] == ["src/api.py", "src/auth.py"]
    assert src.children == ()


def test_scan_does_not_read_excluded_directories(tmp_path: Path) -> None:
    _write(tmp_path / "pkg" / "mod.py", "value = 1\n")
    _write(tmp_path / "pkg" / "__init__.py", "")
    for folder in (".git", "venv", ".venv", "__pycache__", "build", "dist", "node_modules"):
        bad = tmp_path / folder / "hidden.py"
        bad.parent.mkdir(parents=True, exist_ok=True)
        bad.write_bytes(b"\xff")
    egg = tmp_path / "demo.egg-info"
    egg.mkdir()
    (egg / "skip.py").write_bytes(b"\xff")

    result = scan(tmp_path, _options())

    assert [item.relative_path for item in result.files] == ["pkg/__init__.py", "pkg/mod.py"]
    assert result.errors == ()
    assert result.tree.children[0].relative_path == "pkg"


def test_scan_keeps_python_files_whose_names_only_look_excluded(tmp_path: Path) -> None:
    _write(tmp_path / "venv_utils.py")
    _write(tmp_path / "src" / "build.py")

    result = scan(tmp_path, _options())

    assert [item.relative_path for item in result.files] == ["src/build.py", "venv_utils.py"]


def test_scan_reports_oversize_files_and_invalid_utf8(tmp_path: Path) -> None:
    _write(tmp_path / "ok.py", "ok = 1\n")
    (tmp_path / "big.py").write_text("x" * 20, encoding="utf-8")
    (tmp_path / "bad.py").write_bytes(b"\xff")

    result = scan(tmp_path, _options(max_bytes=10))

    assert [item.relative_path for item in result.files] == ["ok.py"]
    assert [(error.path, error.message) for error in result.errors] == [
        ("bad.py", "file is not valid utf-8"),
        ("big.py", "file exceeds size limit (20 bytes > 10)"),
    ]


def test_scan_reports_symlink_files_that_leave_the_root(tmp_path: Path) -> None:
    outside = tmp_path.parent / f"{tmp_path.name}-outside.py"
    outside.write_text("secret = True\n", encoding="utf-8")
    _write(tmp_path / "inside.py", "inside = True\n")
    try:
        (tmp_path / "escape.py").symlink_to(outside)
    except (OSError, NotImplementedError):
        outside.unlink()
        return

    try:
        result = scan(tmp_path, _options())
    finally:
        outside.unlink()

    assert [item.relative_path for item in result.files] == ["inside.py"]
    assert [(error.path, error.message) for error in result.errors] == [
        ("escape.py", "symlink points outside the project root"),
    ]


def test_scan_does_not_follow_symlinks_inside_the_root(tmp_path: Path) -> None:
    _write(tmp_path / "pkg" / "real.py", "real = True\n")
    outside = tmp_path.parent / f"{tmp_path.name}-linked-tree"
    _write(outside / "evil.py", "evil = True\n")
    try:
        (tmp_path / "pkg" / "alias.py").symlink_to(tmp_path / "pkg" / "real.py")
        (tmp_path / "linked").symlink_to(outside, target_is_directory=True)
    except (OSError, NotImplementedError):
        (outside / "evil.py").unlink()
        outside.rmdir()
        return

    try:
        result = scan(tmp_path, _options())
    finally:
        (outside / "evil.py").unlink()
        outside.rmdir()

    assert [item.relative_path for item in result.files] == ["pkg/real.py"]
    assert [(error.path, error.message) for error in result.errors] == [
        ("linked", "symlink points outside the project root"),
    ]


def test_scan_order_is_stable(tmp_path: Path) -> None:
    _write(tmp_path / "b.py")
    _write(tmp_path / "a.py")
    _write(tmp_path / "pkg" / "c.py")

    first = scan(tmp_path, _options())
    second = scan(tmp_path, _options())

    assert [item.relative_path for item in first.files] == [
        item.relative_path for item in second.files
    ]
    assert [item.text for item in first.files] == [item.text for item in second.files]


def test_find_root_uses_the_directory_you_enter(tmp_path: Path) -> None:
    outer = tmp_path / "outer"
    inner = outer / "inner"
    inner.mkdir(parents=True)
    (outer / "pyproject.toml").write_text("[project]\nname = 'outer'\n", encoding="utf-8")
    (inner / "pyproject.toml").write_text("[project]\nname = 'inner'\n", encoding="utf-8")
    _write(inner / "main.py", "def main():\n    pass\n")

    assert find_root(inner) == inner.resolve()
    assert find_root(outer) == outer.resolve()


def test_find_root_walks_up_from_a_subdirectory_or_file(tmp_path: Path) -> None:
    root = tmp_path / "proj"
    nested = root / "src" / "pkg"
    _write(nested / "mod.py", "value = 1\n")
    _write(root / "main.py", "def main():\n    pass\n")
    (root / ".git").mkdir()
    _write(root / "venv" / "skip.py", "skip = True\n")

    assert find_root(nested) == root.resolve()
    assert find_root(nested / "mod.py") == root.resolve()

    result = scan(nested / "mod.py")

    assert result.root == root.resolve()
    assert [item.relative_path for item in result.files] == ["main.py", "src/pkg/mod.py"]
    assert result.files[0].text.startswith("def main")


def test_find_root_without_a_marker_uses_the_given_directory(tmp_path: Path) -> None:
    assert find_root(tmp_path) == tmp_path.resolve()


def test_scan_follows_the_language_profile(tmp_path: Path) -> None:
    profile = LanguageProfile(
        name="example",
        suffixes=frozenset({".js"}),
        excluded_dir_names=frozenset({"vendor"}),
        excluded_dir_suffixes=(),
        root_markers=("package.json",),
    )
    _write(tmp_path / "app.js", "export {}\n")
    _write(tmp_path / "skip.py", "x = 1\n")
    _write(tmp_path / "vendor" / "lib.js", "hidden = true\n")
    _write(tmp_path / ".git" / "hidden.js", "hidden = true\n")
    (tmp_path / "package.json").write_text("{}\n", encoding="utf-8")

    result = scan(tmp_path / "app.js", ScanOptions(language=profile))

    assert result.root == tmp_path.resolve()
    assert [item.relative_path for item in result.files] == ["app.js"]
    assert result.files[0].text == "export {}\n"


def test_missing_path_raises(tmp_path: Path) -> None:
    missing = tmp_path / "missing"
    with pytest.raises(ScanRootError):
        find_root(missing)
    with pytest.raises(ScanRootError):
        scan(missing, _options())
