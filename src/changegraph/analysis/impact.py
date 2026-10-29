"""Change-impact analysis.

Input:  a program graph and one or more changed symbol ids.
Output: an impact report.

Responsibilities:
    - Direct-caller and reverse-dependency queries.
    - Transitive traversal with depth limits, edge-kind filters, and cycle handling.
    - Classify each result as direct, transitive, or uncertain.
    - Attach the dependency path and edge evidence that explain each result.

Absence of a path means no known impact within the model, not proof of safety.

May import: ``graph.models`` and the standard library.
Must not import: ``repository``, ``parsing``, ``symbols``, or ``integrations``.
"""
