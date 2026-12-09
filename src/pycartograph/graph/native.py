"""Access to the optional native builder.

``build`` is the compiled extension's entry point when it was built, and
``None`` otherwise. The pure Python builder is the default; builder.py uses this
one only when ``PYCARTOGRAPH_NATIVE_BUILDER=1`` opts into it and it was built.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

build: Callable[[Any, Any], Any] | None

try:
    from pycartograph.graph._builder import build  # type: ignore[no-redef]
except ImportError:
    build = None
