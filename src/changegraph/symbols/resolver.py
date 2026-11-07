from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from changegraph.symbols.models import (
    Definition,
    ImportRef,
    ModuleExtract,
    Resolution,
    ResolutionState,
    SourceSpan,
    SymbolRef,
)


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


@dataclass(frozen=True, slots=True)
class ImportBinding:
    holder_qualified_name: str
    local_name: str
    targets: tuple[Definition, ...]


class ImportBindings:
    def __init__(
        self,
        resolutions: tuple[Resolution, ...],
        bindings: tuple[ImportBinding, ...],
    ) -> None:
        self._resolutions = resolutions
        self._bindings = bindings

    def resolutions(self) -> tuple[Resolution, ...]:
        return self._resolutions

    def bindings(self) -> tuple[ImportBinding, ...]:
        return self._bindings

    def bound(
        self,
        holder_qualified_name: str,
        local_name: str,
    ) -> tuple[Definition, ...] | None:
        found: tuple[Definition, ...] | None = None
        for binding in self._bindings:
            if binding.holder_qualified_name != holder_qualified_name:
                continue
            if binding.local_name != local_name:
                continue
            found = binding.targets
        return found


def bind_imports(extracts: Sequence[ModuleExtract]) -> ImportBindings:

    index = build_index(extracts)
    resolutions: list[Resolution] = []
    bindings: list[ImportBinding] = []
    for extract in extracts:
        for imported in extract.imports:
            _bind_import(index, extract, imported, resolutions, bindings)
    return ImportBindings(tuple(resolutions), tuple(bindings))


def _bind_import(
    index: SymbolIndex,
    extract: ModuleExtract,
    imported: ImportRef,
    resolutions: list[Resolution],
    bindings: list[ImportBinding],
) -> None:
    owner = _owner(index, imported.holder_qualified_name, imported.span)
    if owner is None:
        return
    if imported.name == "*":
        _bind_star(index, extract, imported, owner, resolutions, bindings)
        return
    target_name = _target_name(extract, imported)
    targets = () if target_name is None else index.named(target_name)
    _record(owner, imported, _local_name(imported), targets, resolutions, bindings)


def _bind_star(
    index: SymbolIndex,
    extract: ModuleExtract,
    imported: ImportRef,
    owner: Definition,
    resolutions: list[Resolution],
    bindings: list[ImportBinding],
) -> None:
    module_name = _module_name(extract, imported)
    if module_name is None or not _module_is_known(index, module_name):
        resolutions.append(_resolution(owner, imported, "*", ()))
        return
    for name, targets in _public_names(index, module_name):
        _record(owner, imported, name, targets, resolutions, bindings)


def _owner(index: SymbolIndex, holder_name: str, span: SourceSpan) -> Definition | None:
    holders = index.named(holder_name)
    if len(holders) == 1:
        return holders[0]
    containing = [item for item in holders if _contains(item, span)]
    if not containing:
        return None
    return max(containing, key=_tightness)


def _contains(definition: Definition, span: SourceSpan) -> bool:
    own = definition.span
    if own.path != span.path:
        return False
    starts_before = (own.start_line, own.start_col) <= (span.start_line, span.start_col)
    ends_after = (own.end_line, own.end_col) >= (span.end_line, span.end_col)
    return starts_before and ends_after


def _tightness(definition: Definition) -> tuple[tuple[int, int], tuple[int, int]]:
    span = definition.span
    return ((span.start_line, span.start_col), (-span.end_line, -span.end_col))


def _local_name(imported: ImportRef) -> str:
    if imported.alias:
        return imported.alias
    if imported.name:
        return imported.name
    return (imported.module or "").split(".", 1)[0]


def _target_name(extract: ModuleExtract, imported: ImportRef) -> str | None:
    module_name = _module_name(extract, imported)
    if module_name is None:
        return None
    if imported.name is None:
        return module_name
    return _join(module_name, imported.name)


def _module_name(extract: ModuleExtract, imported: ImportRef) -> str | None:
    if imported.level == 0:
        return imported.module
    base = _relative_base(extract.module_name, extract.path, imported.level)
    if base is None:
        return None
    return _join(base, imported.module)


def _relative_base(module_name: str, path: str, level: int) -> str | None:

    package = _package_name(module_name, path)
    if package == "":
        return None
    parts = package.rsplit(".", level - 1)
    if len(parts) < level:
        return None
    return parts[0]


def _package_name(module_name: str, path: str) -> str:
    """The package a relative import is counted from."""

    normalized = path.replace("\\", "/")
    if normalized == "__init__.py" or normalized.endswith("/__init__.py"):
        return module_name
    return module_name.rpartition(".")[0]


def _join(base: str, name: str | None) -> str:
    if not name:
        return base
    if base == "":
        return name
    return f"{base}.{name}"


def _module_is_known(index: SymbolIndex, module_name: str) -> bool:
    if index.named(module_name):
        return True
    return any(item.parent == module_name for item in index.definitions())


def _public_names(
    index: SymbolIndex,
    module_name: str,
) -> tuple[tuple[str, tuple[Definition, ...]], ...]:
    grouped: dict[str, list[Definition]] = {}
    order: list[str] = []
    for definition in index.definitions():
        if definition.parent != module_name or definition.name.startswith("_"):
            continue
        if definition.name not in grouped:
            order.append(definition.name)
        grouped.setdefault(definition.name, []).append(definition)
    return tuple((name, tuple(grouped[name])) for name in order)


def _record(
    owner: Definition,
    imported: ImportRef,
    local_name: str,
    targets: Sequence[Definition],
    resolutions: list[Resolution],
    bindings: list[ImportBinding],
) -> None:
    chosen = tuple(targets)
    resolutions.append(_resolution(owner, imported, local_name, chosen))
    bindings.append(ImportBinding(owner.qualified_name, local_name, chosen))


def _resolution(
    owner: Definition,
    imported: ImportRef,
    local_name: str,
    targets: tuple[Definition, ...],
) -> Resolution:
    return Resolution(
        kind="import",
        owner=_symbol(owner),
        targets=tuple(_symbol(item) for item in targets),
        state=_state(len(targets)),
        method="import" if targets else "external",
        path=imported.span.path,
        line=imported.span.start_line,
        detail=local_name,
    )


def _state(count: int) -> ResolutionState:
    if count == 1:
        return "resolved"
    if count > 1:
        return "candidate"
    return "unresolved"


def _symbol(definition: Definition) -> SymbolRef:
    span = definition.span
    return SymbolRef(definition.qualified_name, span.path, span.start_line, span.start_col)
