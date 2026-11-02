"""Cross-file symbol resolver.

Input:  every module extract in the repository.
Output: a symbol index and one ``Resolution`` from ``symbols.models`` for each
        import, call, and base class.

Responsibilities:
    - Index modules and definitions by qualified name.
    - Resolve absolute and relative imports, aliases, and qualified references.
    - Resolve straightforward calls to local and imported callables.
    - Mark every reference resolved, candidate, or unresolved, and record how.

Does not traverse impact, read files, or talk to Git.

May import: ``symbols.models`` and the standard library.
Must not import: ``parsing``, ``graph``, ``analysis``, or ``integrations``.
"""
