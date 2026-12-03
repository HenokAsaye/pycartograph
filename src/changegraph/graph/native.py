"""Access to the optional native builder.

``build`` is the compiled extension's entry point when it was built, and
``None`` otherwise. builder.py uses it when present and falls back to the pure
Python construction, so the extension is a speed-up, never a requirement.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

build: Callable[[Any, Any], Any] | None

try:
    from changegraph.graph._builder import build  # type: ignore[no-redef]
except ImportError:
    build = None
