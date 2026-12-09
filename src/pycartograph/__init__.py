"""PyCartograph: program graphs and change-impact analysis for Python repositories.

The public API is exposed from this package. Callers are expected to go through
``Project`` rather than assembling the pipeline stages themselves.
"""

from __future__ import annotations

from importlib.metadata import PackageNotFoundError, version

from pycartograph.project import (
    ChangedFile,
    Project,
    ProjectAuthError,
    ProjectError,
    PullRequest,
    RevisionReport,
)

try:
    __version__ = version("pycartograph")
except PackageNotFoundError:
    __version__ = "0.0.0"

__all__ = [
    "ChangedFile",
    "Project",
    "ProjectAuthError",
    "ProjectError",
    "PullRequest",
    "RevisionReport",
    "__version__",
]
