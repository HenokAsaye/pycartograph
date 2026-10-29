"""Names and limits used while scanning a repository.

Universal values apply to every language. The Python block applies only to the
Python profile in ``python.py``. Another language gets its own block here and
its own profile; the walker does not change.
"""

DEFAULT_MAX_BYTES = 1024 * 1024

UNIVERSAL_EXCLUDED_DIR_NAMES = frozenset(
    {
        ".git",
        ".hg",
        ".svn",
        "node_modules",
        "build",
        "dist",
        "htmlcov",
    }
)

UNIVERSAL_ROOT_MARKERS = (".git", ".hg", ".svn")

PYTHON_SUFFIXES = frozenset({".py"})

PYTHON_EXCLUDED_DIR_NAMES = frozenset(
    {
        ".tox",
        ".nox",
        ".venv",
        "venv",
        "env",
        ".env",
        "__pycache__",
        ".mypy_cache",
        ".ruff_cache",
        ".pytest_cache",
        ".hypothesis",
        "site-packages",
        ".eggs",
    }
)

PYTHON_EXCLUDED_DIR_SUFFIXES = (".egg-info",)

PYTHON_ROOT_MARKERS = ("pyproject.toml", "setup.py", "setup.cfg")
