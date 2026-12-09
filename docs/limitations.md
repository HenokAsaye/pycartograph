# Limitations

This file records the Python constructs PyCartograph does not resolve, and how each one appears in results. Entries are added as the parser and resolver are implemented.

## Graph construction

The graph builder does not decide what a name means. It creates a node for every definition and a `CONTAINS` edge for every nesting. `IMPORTS`, `CALLS`, and `INHERITS` edges appear only when a resolution record says so. A graph built from extracts alone has no call, import, or inheritance edges.

A reference recorded as `candidate` or `unresolved` stays in the graph with that state. The builder does not drop it and does not pick a winner.

Two definitions of the same name in one module stay separate nodes. The earlier one keeps the plain id, such as `src.auth::function::validate_token`. A later one appends its start line and column, such as `mod::function::f@4:0`.

## Parsing depends on the Python running PyCartograph

The parser reads source with the host interpreter's own `ast` module, so it can only parse syntax that interpreter understands. Running on Python 3.11 means PEP 695 generic syntax (`def f[T](...)`, `class C[T]:`, `type Alias = ...`), added in Python 3.12, fails to parse. The file is recorded with a parse error rather than silently dropped. Run PyCartograph on Python 3.12 or newer to read a repository that uses this syntax.
