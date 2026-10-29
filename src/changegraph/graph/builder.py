"""Graph builder.

Input:  module extracts and resolver output.
Output: a validated program graph.

Responsibilities:
    - Create one node per definition.
    - Create CONTAINS edges from modules and classes to their definitions.
    - Create IMPORTS, CALLS, and INHERITS edges from resolution results.
    - Keep candidate and unresolved references as edges with their resolution state.
    - Validate ids and edge endpoints.

May import: ``graph.models`` and ``symbols.models``.
Must not import: ``parsing``, ``symbols.resolver``, ``analysis``, or ``integrations``.
"""
