from __future__ import annotations

from collections.abc import Sequence

from changegraph.symbols.models import Definition, ModuleExtract, SymbolRef


class SymbolIndex:
    def __init__(self, extracts: Sequence[ModuleExtract]) -> None:
        ordered: list[Definition] = []
        named: dict[str, list[Definition]] = {}
        placed: dict[tuple[str, str, int, int], Definition] = {}
        for extract in extracts:
            for definition in extract.definitions:
                ordered.append(definition)
                named.setdefault(definition.qualified_name, []).append(definition)
                placed.setdefault(_place(definition), definition)
        self._ordered = tuple(ordered)
        self._named = {name: tuple(items) for name, items in named.items()}
        self._placed = placed

    def definitions(self) -> tuple[Definition, ...]:
        return self._ordered

    def named(self, qualified_name: str) -> tuple[Definition, ...]:
        return self._named.get(qualified_name, ())

    def at(self, ref: SymbolRef) -> Definition | None:
        key = (ref.path, ref.qualified_name, ref.start_line, ref.start_col)
        return self._placed.get(key)


def build_index(extracts: Sequence[ModuleExtract]) -> SymbolIndex:
    """Index every definition. This does not resolve imports, calls, or bases."""

    return SymbolIndex(extracts)


def _place(definition: Definition) -> tuple[str, str, int, int]:
    span = definition.span
    return (span.path, definition.qualified_name, span.start_line, span.start_col)
