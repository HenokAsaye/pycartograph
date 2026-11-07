"""Analysis: dependency and change-impact queries over a built graph."""

from changegraph.analysis.impact import Impact, ImpactError, ImpactHop, ImpactReport, impact

__all__ = [
    "Impact",
    "ImpactError",
    "ImpactHop",
    "ImpactReport",
    "impact",
]
