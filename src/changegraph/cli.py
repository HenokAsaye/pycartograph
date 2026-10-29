"""Command-line interface.

Responsibilities:
    - Parse command-line arguments.
    - Call ``Project`` to build graphs, query impact, and compare revisions.
    - Render impact reports as readable text or as JSON.

Formatting lives here; analysis results stay structured objects.

May import: ``project`` and result types from ``analysis``.
Must not import: ``repository``, ``parsing``, ``symbols``, or ``integrations`` directly.
"""
