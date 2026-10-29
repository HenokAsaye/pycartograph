"""Public facade for opening a repository and running the analysis pipeline.

Responsibilities:
    - Validate and hold the repository root.
    - Run scanner -> parser -> resolver -> graph builder, and keep the built graph.
    - Expose dependency and impact queries without rescanning the repository.
    - Combine Git change detection with impact analysis for revision comparison.

May import: every core subpackage.
Must not be imported by: any core subpackage.
"""
