"""Compile the optional native graph builder in place.

Run ``python build_native.py`` with a C++ compiler and pybind11 available.
The resulting extension lands beside builder.py; builder.py imports it when
present and falls back to pure Python otherwise, so this step is never
required to use CodeGraph. It only makes graph construction faster.
"""

from __future__ import annotations

import subprocess
import sys
import sysconfig
from pathlib import Path

HERE = Path(__file__).resolve().parent
SOURCE = HERE / "src" / "changegraph" / "graph" / "_builder.cpp"


def main() -> int:
    try:
        import pybind11
    except ImportError:
        print("pybind11 is not installed. Run: pip install pybind11", file=sys.stderr)
        return 1

    suffix = sysconfig.get_config_var("EXT_SUFFIX") or ".so"
    output = SOURCE.with_name("_builder" + suffix)
    includes = [sysconfig.get_path("include"), pybind11.get_include()]
    command = [
        _compiler(),
        "-O3",
        "-Wall",
        "-shared",
        "-std=c++17",
        "-fPIC",
        *(f"-I{path}" for path in includes),
        str(SOURCE),
        "-o",
        str(output),
    ]
    print(" ".join(command))
    result = subprocess.run(command)
    if result.returncode != 0:
        return result.returncode
    print(f"built {output.relative_to(HERE)}")
    return 0


def _compiler() -> str:
    import os

    return os.environ.get("CXX", "c++")


if __name__ == "__main__":
    raise SystemExit(main())
