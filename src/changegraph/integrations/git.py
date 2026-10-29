"""Git integration.

Input:  a repository root and two revisions.
Output: a change set of added, removed, and modified files with changed line ranges.

Responsibilities:
    - Run Git to compare revisions.
    - Parse diff output into files and line ranges.
    - Map changed ranges onto graph node spans to find changed symbol ids.

Does not parse Python source.

May import: ``graph.models`` and the standard library.
Must not import: ``parsing``, ``symbols``, or ``analysis``.
"""
