from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from pycartograph.repository.constants import DEFAULT_MAX_BYTES


class ScanRootError(ValueError):
    """The starting path does not exist, or it is not a directory when root discovery is off."""


@dataclass(frozen=True, slots=True)
class LanguageProfile:
    name: str
    suffixes: frozenset[str]
    excluded_dir_names: frozenset[str]
    excluded_dir_suffixes: tuple[str, ...]
    root_markers: tuple[str, ...]
    encoding: str = "utf-8"


def _default_language() -> LanguageProfile:
    from pycartograph.repository.python import PYTHON

    return PYTHON


@dataclass(frozen=True, slots=True)
class SourceFile:
    relative_path: str
    absolute_path: Path
    text: str


@dataclass(frozen=True, slots=True)
class SourceDirectory:
    relative_path: str
    files: tuple[SourceFile, ...]
    children: tuple[SourceDirectory, ...]


@dataclass(frozen=True, slots=True)
class ScanError:
    path: str
    message: str


@dataclass(frozen=True, slots=True)
class ScanOptions:
    language: LanguageProfile = field(default_factory=_default_language)
    max_bytes: int = DEFAULT_MAX_BYTES
    discover_root: bool = True
    extra_excluded_dir_names: frozenset[str] = frozenset()


@dataclass(frozen=True, slots=True)
class ScanResult:
    root: Path
    files: tuple[SourceFile, ...]
    tree: SourceDirectory
    errors: tuple[ScanError, ...]
