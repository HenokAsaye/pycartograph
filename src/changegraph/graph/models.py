"""Graph data model.

Defines:
    - Node kinds: MODULE, CLASS, FUNCTION, METHOD.
    - Edge kinds: CONTAINS, IMPORTS, CALLS, INHERITS (directed, source depends on target).
    - Node: stable id (e.g. ``src.auth::function::validate_token``), qualified name,
      file path, source span, metadata.
    - Evidence: file, line, resolution method, resolution state, ambiguity.
    - Edge: kind, source id, target id (or candidates / none when unresolved), evidence.
    - The graph container and its lookup operations.

May import: the standard library only.
"""
