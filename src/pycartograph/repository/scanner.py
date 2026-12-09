from __future__ import annotations

import os
from pathlib import Path

from pycartograph.repository.constants import (
    UNIVERSAL_EXCLUDED_DIR_NAMES,
    UNIVERSAL_ROOT_MARKERS,
)
from pycartograph.repository.models import (
    LanguageProfile,
    ScanError,
    ScanOptions,
    ScanResult,
    ScanRootError,
    SourceDirectory,
    SourceFile,
)
from pycartograph.repository.python import PYTHON


def find_root(start: Path | str, language: LanguageProfile | None = None) -> Path:
    profile = PYTHON if language is None else language
    raw = Path(start).expanduser()
    if not raw.exists():
        raise ScanRootError(f"path does not exist: {raw}")

    current = raw.resolve()
    if current.is_file():
        current = current.parent

    for candidate in (current, *current.parents):
        if _is_project_root(candidate, profile):
            return candidate
    return current


def scan(start: Path | str, options: ScanOptions | None = None) -> ScanResult:
    """Find the project root and collect source files for ``options.language``."""

    options = options or ScanOptions()
    if options.discover_root:
        root = find_root(start, options.language)
    else:
        root = _directory_root(start)
    return _collect(root, options)


def _directory_root(start: Path | str) -> Path:
    raw = Path(start).expanduser()
    if not raw.exists():
        raise ScanRootError(f"path does not exist: {raw}")
    if not raw.is_dir():
        raise ScanRootError(f"not a directory: {raw}")
    return raw.resolve()


def _is_project_root(directory: Path, language: LanguageProfile) -> bool:
    markers = UNIVERSAL_ROOT_MARKERS + language.root_markers
    return any((directory / marker).exists() for marker in markers)


def _excluded_dir(name: str, options: ScanOptions) -> bool:
    language = options.language
    if name in UNIVERSAL_EXCLUDED_DIR_NAMES or name in language.excluded_dir_names:
        return True
    if name in options.extra_excluded_dir_names:
        return True
    return any(name.endswith(suffix) for suffix in language.excluded_dir_suffixes)


def _is_source_name(name: str, language: LanguageProfile) -> bool:
    return Path(name).suffix in language.suffixes


def _collect(root: Path, options: ScanOptions) -> ScanResult:
    files: list[SourceFile] = []
    errors: list[ScanError] = []
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        current = Path(dirpath)
        kept: list[str] = []
        for name in dirnames:
            if _prune_directory(root, current / name, name, options, errors):
                continue
            kept.append(name)
        dirnames[:] = sorted(kept)
        for name in sorted(filenames):
            if not _is_source_name(name, options.language):
                continue
            _consider_file(root, current / name, options, files, errors)

    files.sort(key=lambda item: item.relative_path)
    errors.sort(key=lambda item: (item.path, item.message))
    return ScanResult(
        root=root,
        files=tuple(files),
        tree=_build_tree(files),
        errors=tuple(errors),
    )


def _prune_directory(
    root: Path,
    path: Path,
    name: str,
    options: ScanOptions,
    errors: list[ScanError],
) -> bool:
    """Return True when ``path`` must not be entered."""

    if _excluded_dir(name, options):
        return True
    if not path.is_symlink():
        return False

    display = _display(root, path)
    try:
        target = path.resolve()
    except OSError as exc:
        errors.append(ScanError(display, f"cannot resolve symlink: {_os_message(exc)}"))
        return True
    if not _is_inside(root, target):
        errors.append(ScanError(display, "symlink points outside the project root"))
    return True


def _consider_file(
    root: Path,
    path: Path,
    options: ScanOptions,
    files: list[SourceFile],
    errors: list[ScanError],
) -> None:
    display = _display(root, path)
    if path.is_symlink():
        _consider_symlink(root, path, display, errors)
        return
    if not path.is_file():
        return

    try:
        real = path.resolve()
    except OSError as exc:
        errors.append(ScanError(display, f"cannot resolve path: {_os_message(exc)}"))
        return
    if not _is_inside(root, real):
        errors.append(ScanError(display, "path resolves outside the project root"))
        return

    try:
        size = path.stat().st_size
    except OSError as exc:
        errors.append(ScanError(display, f"cannot stat file: {_os_message(exc)}"))
        return
    if size > options.max_bytes:
        errors.append(
            ScanError(
                display,
                f"file exceeds size limit ({size} bytes > {options.max_bytes})",
            )
        )
        return

    try:
        text = path.read_text(encoding=options.language.encoding)
    except UnicodeDecodeError:
        errors.append(ScanError(display, f"file is not valid {options.language.encoding}"))
        return
    except OSError as exc:
        errors.append(ScanError(display, f"cannot read file: {_os_message(exc)}"))
        return

    files.append(SourceFile(relative_path=display, absolute_path=real, text=text))


def _consider_symlink(root: Path, path: Path, display: str, errors: list[ScanError]) -> None:
    try:
        target = path.resolve()
    except OSError as exc:
        errors.append(ScanError(display, f"cannot resolve symlink: {_os_message(exc)}"))
        return
    if not _is_inside(root, target):
        errors.append(ScanError(display, "symlink points outside the project root"))


def _build_tree(files: list[SourceFile]) -> SourceDirectory:
    nodes: dict[str, dict] = {}
    for source in files:
        cursor = nodes
        parts = source.relative_path.split("/")
        for part in parts[:-1]:
            cursor = cursor.setdefault(part, {})
        cursor.setdefault("__files__", []).append(source)
    return _freeze(nodes, "")


def _freeze(nodes: dict[str, dict], relative_path: str) -> SourceDirectory:
    direct = nodes.get("__files__", [])
    children = tuple(
        _freeze(child, f"{relative_path}/{name}" if relative_path else name)
        for name, child in sorted(nodes.items())
        if name != "__files__"
    )
    return SourceDirectory(
        relative_path=relative_path,
        files=tuple(direct),
        children=children,
    )


def _display(root: Path, path: Path) -> str:
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return path.as_posix()


def _is_inside(root: Path, candidate: Path) -> bool:
    try:
        candidate.relative_to(root)
    except ValueError:
        return False
    return True


def _os_message(exc: OSError) -> str:
    return exc.strerror or str(exc)
