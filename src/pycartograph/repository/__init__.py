"""Repository access: discovering source files to analyze.

Python is the only language profile today. The scanner selects files through
that profile, so another language can be added without rewriting the walk.
"""

from pycartograph.repository.constants import (
    DEFAULT_MAX_BYTES,
    PYTHON_EXCLUDED_DIR_NAMES,
    PYTHON_ROOT_MARKERS,
    PYTHON_SUFFIXES,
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
from pycartograph.repository.scanner import find_root, scan

__all__ = [
    "DEFAULT_MAX_BYTES",
    "PYTHON",
    "PYTHON_EXCLUDED_DIR_NAMES",
    "PYTHON_ROOT_MARKERS",
    "PYTHON_SUFFIXES",
    "UNIVERSAL_EXCLUDED_DIR_NAMES",
    "UNIVERSAL_ROOT_MARKERS",
    "LanguageProfile",
    "ScanError",
    "ScanOptions",
    "ScanResult",
    "ScanRootError",
    "SourceDirectory",
    "SourceFile",
    "find_root",
    "scan",
]
