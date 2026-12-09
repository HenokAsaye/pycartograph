"""The Python language profile.

This is the only language PyCartograph scans today. Adding another language means
a new profile module next to this one, using its own constants. Nothing in the
walker is Python-specific.
"""

from pycartograph.repository.constants import (
    PYTHON_EXCLUDED_DIR_NAMES,
    PYTHON_EXCLUDED_DIR_SUFFIXES,
    PYTHON_ROOT_MARKERS,
    PYTHON_SUFFIXES,
)
from pycartograph.repository.models import LanguageProfile

PYTHON = LanguageProfile(
    name="python",
    suffixes=PYTHON_SUFFIXES,
    excluded_dir_names=PYTHON_EXCLUDED_DIR_NAMES,
    excluded_dir_suffixes=PYTHON_EXCLUDED_DIR_SUFFIXES,
    root_markers=PYTHON_ROOT_MARKERS,
    encoding="utf-8",
)
