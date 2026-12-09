from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from pycartograph.symbols.models import (
    CallRef,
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
        members: dict[tuple[str, str], list[Definition]] = {}
        for extract in extracts:
            for definition in extract.definitions:
                ordered.append(definition)
                named.setdefault(definition.qualified_name, []).append(definition)
                placed.setdefault(_place(definition), definition)
                if definition.parent is not None:
                    key = (definition.parent, definition.name)
                    members.setdefault(key, []).append(definition)
        self._ordered = tuple(ordered)
        self._named = {name: tuple(items) for name, items in named.items()}
        self._placed = placed
        self._members = {key: tuple(items) for key, items in members.items()}

    def definitions(self) -> tuple[Definition, ...]:
        return self._ordered

    def named(self, qualified_name: str) -> tuple[Definition, ...]:
        return self._named.get(qualified_name, ())

    def at(self, ref: SymbolRef) -> Definition | None:
        key = (ref.path, ref.qualified_name, ref.start_line, ref.start_col)
        return self._placed.get(key)

    def members(self, parent_qualified_name: str, name: str) -> tuple[Definition, ...]:
        """Definitions called ``name`` whose parent is that qualified name, in order."""

        return self._members.get((parent_qualified_name, name), ())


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


def _path_module_name(path: str) -> str:
    """The dotted name a path spells, such as ``src.pkg.mod`` for src/pkg/mod.py."""

    pieces = path.replace("\\", "/").split("/")
    parts = [part for part in pieces if part not in ("", ".")]
    if not parts or not parts[-1].endswith(".py"):
        return ""
    if parts[-1] == "__init__.py":
        parts.pop()
    else:
        parts[-1] = parts[-1][:-3]
    return ".".join(parts)


class _Exports:
    """Where a module-level name really lives.

    ``from pkg import name`` finds ``name`` defined in ``pkg``, or follows an
    import at the top of ``pkg`` that brought ``name`` in (a re-export, such as
    ``from pkg.impl import name`` in ``pkg/__init__.py``). A module may also be
    reached by the dotted form of its path (``src.pkg.mod`` for ``pkg.mod``),
    as code run from the repository root sometimes imports it.
    """

    def __init__(self, index: SymbolIndex, extracts: Sequence[ModuleExtract]) -> None:
        self._index = index
        self._by_module: dict[str, list[ModuleExtract]] = {}
        aliases: dict[str, set[str]] = {}
        for extract in extracts:
            self._by_module.setdefault(extract.module_name, []).append(extract)
            spelled = _path_module_name(extract.path)
            if spelled and spelled != extract.module_name:
                aliases.setdefault(spelled, set()).add(extract.module_name)
        self._aliases = {
            name: next(iter(found)) for name, found in aliases.items() if len(found) == 1
        }

    def canonical(self, module_name: str) -> str:
        if module_name in self._by_module or not self._aliases:
            return module_name
        parts = module_name.split(".")
        for cut in range(len(parts), 0, -1):
            alias = self._aliases.get(".".join(parts[:cut]))
            if alias is not None:
                return _join(alias, ".".join(parts[cut:]))
        return module_name

    def find(
        self,
        module_name: str,
        name: str,
        seen: frozenset[tuple[str, str]] = frozenset(),
    ) -> tuple[Definition, ...]:
        direct = self._index.named(_join(module_name, name))
        if direct:
            return direct
        key = (module_name, name)
        if key in seen:
            return ()
        seen = seen | {key}
        found: tuple[Definition, ...] = ()
        for extract in self._by_module.get(module_name, ()):
            for imported in extract.imports:
                if imported.holder_qualified_name != module_name:
                    continue
                source = _module_name(extract, imported)
                if source is None:
                    continue
                source = self.canonical(source)
                if imported.name == "*":
                    if name.startswith("_"):
                        continue
                    targets = self.find(source, name, seen)
                elif _local_name(imported) != name:
                    continue
                elif imported.name is None:
                    whole = source if imported.alias else source.split(".", 1)[0]
                    targets = self._index.named(whole)
                else:
                    targets = self.find(source, imported.name, seen)
                if targets:
                    # A later import of the same name replaces an earlier one.
                    found = targets
        return found


class ImportBindings:
    def __init__(
        self,
        resolutions: tuple[Resolution, ...],
        bindings: tuple[ImportBinding, ...],
        exports: _Exports | None = None,
    ) -> None:
        self._resolutions = resolutions
        self._bindings = bindings
        self.exports = exports
        # A later import of a name replaces an earlier one, so the last wins.
        self._by_owner: dict[tuple[SymbolRef, str], tuple[SymbolRef, ...]] = {}
        for resolution in resolutions:
            if resolution.kind == "import":
                self._by_owner[(resolution.owner, resolution.detail)] = resolution.targets
        self._by_holder: dict[tuple[str, str], tuple[Definition, ...]] = {}
        for binding in bindings:
            self._by_holder[(binding.holder_qualified_name, binding.local_name)] = binding.targets

    def resolutions(self) -> tuple[Resolution, ...]:
        return self._resolutions

    def bindings(self) -> tuple[ImportBinding, ...]:
        return self._bindings

    def bound(
        self,
        holder_qualified_name: str,
        local_name: str,
    ) -> tuple[Definition, ...] | None:
        return self._by_holder.get((holder_qualified_name, local_name))

    def imported_by(self, owner: SymbolRef, local_name: str) -> tuple[SymbolRef, ...] | None:
        """What the last import of ``local_name`` held by ``owner`` names, if any."""

        return self._by_owner.get((owner, local_name))


def bind_imports(extracts: Sequence[ModuleExtract]) -> ImportBindings:

    index = build_index(extracts)
    exports = _Exports(index, extracts)
    resolutions: list[Resolution] = []
    bindings: list[ImportBinding] = []
    for extract in extracts:
        for imported in extract.imports:
            _bind_import(index, exports, extract, imported, resolutions, bindings)
    return ImportBindings(tuple(resolutions), tuple(bindings), exports)


def _bind_import(
    index: SymbolIndex,
    exports: _Exports,
    extract: ModuleExtract,
    imported: ImportRef,
    resolutions: list[Resolution],
    bindings: list[ImportBinding],
) -> None:
    owner = _owner(index, imported.holder_qualified_name, imported.span)
    if owner is None:
        return
    if imported.name == "*":
        _bind_star(index, exports, extract, imported, owner, resolutions, bindings)
        return
    module_name = _module_name(extract, imported)
    canonical = exports.canonical(module_name) if module_name is not None else None
    if canonical is None:
        targets: tuple[Definition, ...] = ()
    elif imported.name is None:
        targets = index.named(canonical)
    else:
        targets = exports.find(canonical, imported.name)
    local_name = _local_name(imported)
    if targets:
        _record(owner, imported, local_name, targets, resolutions, bindings)
        return
    module = _in_repo_module(index, canonical, extract.module_name)
    if module is not None:
        # The imported name has no node of its own (a module-level constant,
        # type alias, or singleton), but its module is in the repository. Point
        # the IMPORTS edge at that module so the architectural map shows the
        # dependency. The name stays unbound, so calls never mis-resolve to it.
        resolutions.append(_resolution(owner, imported, local_name, (module,), "module"))
        bindings.append(ImportBinding(owner.qualified_name, local_name, ()))
        return
    _record(owner, imported, local_name, (), resolutions, bindings)


def _in_repo_module(
    index: SymbolIndex,
    module_name: str | None,
    home: str,
) -> Definition | None:
    """The single in-repo module named ``module_name``, unless it is ``home``.

    ``home`` is the module the import lives in; it guards against an import that
    would otherwise point a module at itself.
    """

    if module_name is None or module_name == home:
        return None
    modules = [item for item in index.named(module_name) if item.kind == "module"]
    if len(modules) == 1:
        return modules[0]
    return None


def _bind_star(
    index: SymbolIndex,
    exports: _Exports,
    extract: ModuleExtract,
    imported: ImportRef,
    owner: Definition,
    resolutions: list[Resolution],
    bindings: list[ImportBinding],
) -> None:
    module_name = _module_name(extract, imported)
    if module_name is not None:
        module_name = exports.canonical(module_name)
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
    method: str | None = None,
) -> Resolution:
    if method is None:
        method = "import" if targets else "external"
    return Resolution(
        kind="import",
        owner=_symbol(owner),
        targets=tuple(_symbol(item) for item in targets),
        state=_state(len(targets)),
        method=method,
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


_BUILTINS = frozenset({"len", "print"})


def resolve_name_calls(extracts: Sequence[ModuleExtract]) -> tuple[Resolution, ...]:

    index = build_index(extracts)
    imported = bind_imports(extracts)
    resolutions: list[Resolution] = []
    for extract in extracts:
        for call in extract.calls:
            if call.form != "name":
                continue
            _resolve_name_call(index, imported, call, resolutions)
    return tuple(resolutions)


def _resolve_name_call(
    index: SymbolIndex,
    imported: ImportBindings,
    call: CallRef,
    resolutions: list[Resolution],
) -> None:
    owner = _owner(index, call.caller_qualified_name, call.span)
    if owner is None:
        return
    scope: Definition | None = owner
    while scope is not None:
        # A class body is not a scope for a bare name.
        if scope.kind != "class":
            defined = _defined_in(index, scope, call.callee)
            if defined:
                _record_call(owner, call, defined, "local-name", resolutions)
                return
            brought_in = _imported_in(index, imported, scope, call.callee)
            if brought_in is not None:
                _record_call(owner, call, brought_in, "imported-name", resolutions)
                return
        scope = _parent_of(index, scope)
    method = "builtin" if call.callee in _BUILTINS else ""
    _record_call(owner, call, (), method, resolutions)


def _defined_in(index: SymbolIndex, scope: Definition, name: str) -> tuple[Definition, ...]:
    members = index.members(scope.qualified_name, name)
    return tuple(item for item in members if _contains(scope, item.span))


def _imported_in(
    index: SymbolIndex,
    imported: ImportBindings,
    scope: Definition,
    name: str,
) -> tuple[Definition, ...] | None:
    targets = imported.imported_by(_symbol(scope), name)
    if targets is None:
        return None
    found: list[Definition] = []
    for ref in targets:
        definition = index.at(ref)
        if definition is not None:
            found.append(definition)
    return tuple(found)


def _parent_of(index: SymbolIndex, definition: Definition) -> Definition | None:
    if definition.parent is None:
        return None
    holders = [
        item for item in index.named(definition.parent) if item.span.path == definition.span.path
    ]
    containing = [item for item in holders if _contains(item, definition.span)]
    if containing:
        return max(containing, key=_tightness)
    if len(holders) == 1:
        return holders[0]
    return None


def _record_call(
    owner: Definition,
    call: CallRef,
    targets: Sequence[Definition],
    method: str,
    resolutions: list[Resolution],
) -> None:
    chosen = tuple(targets)
    resolutions.append(
        Resolution(
            kind="call",
            owner=_symbol(owner),
            targets=tuple(_symbol(item) for item in chosen),
            state=_state(len(chosen)),
            method=method,
            path=call.span.path,
            line=call.span.start_line,
            detail=call.callee,
        )
    )


def resolve_attribute_calls(
    extracts: Sequence[ModuleExtract],
    inherits: Sequence[Resolution] = (),
) -> tuple[Resolution, ...]:

    index = build_index(extracts)
    imported = bind_imports(extracts)
    resolutions: list[Resolution] = []
    for extract in extracts:
        for call in extract.calls:
            if call.form == "name":
                continue
            _resolve_attribute_call(index, imported, inherits, call, resolutions)
    return tuple(resolutions)


def _resolve_attribute_call(
    index: SymbolIndex,
    imported: ImportBindings,
    inherits: Sequence[Resolution],
    call: CallRef,
    resolutions: list[Resolution],
) -> None:
    owner = _owner(index, call.caller_qualified_name, call.span)
    if owner is None:
        return
    if call.form == "other":
        _record_call(owner, call, (), "dynamic", resolutions)
        return
    if call.form != "attribute":
        return
    receiver, _, attribute = call.callee.partition(".")
    if not attribute or "." in attribute:
        _record_call(owner, call, (), "", resolutions)
        return
    if receiver in {"self", "cls"}:
        _resolve_method_call(index, inherits, owner, call, attribute, resolutions)
        return
    _resolve_imported_attribute(index, imported, owner, call, receiver, attribute, resolutions)


def _resolve_method_call(
    index: SymbolIndex,
    inherits: Sequence[Resolution],
    owner: Definition,
    call: CallRef,
    attribute: str,
    resolutions: list[Resolution],
) -> None:
    class_def = _parent_of(index, owner) if owner.kind == "method" else None
    if class_def is None or class_def.kind != "class":
        _record_call(owner, call, (), "", resolutions)
        return
    defined = _defined_in(index, class_def, attribute)
    if defined:
        _record_call(owner, call, defined, "local-name", resolutions)
        return
    inherited = _methods_on_bases(index, class_def, attribute, inherits)
    if inherited:
        _record_call(owner, call, inherited, "inherited", resolutions)
        return
    _record_call(owner, call, (), "", resolutions)


def _methods_on_bases(
    index: SymbolIndex,
    class_def: Definition,
    attribute: str,
    inherits: Sequence[Resolution],
) -> tuple[Definition, ...]:
    owner = _symbol(class_def)
    found: list[Definition] = []
    seen: set[SymbolRef] = set()
    for resolution in inherits:
        if resolution.kind != "inherits" or resolution.owner != owner:
            continue
        if resolution.state == "unresolved":
            continue
        for ref in resolution.targets:
            base = index.at(ref)
            if base is None or base.kind != "class":
                continue
            for method in _defined_in(index, base, attribute):
                symbol = _symbol(method)
                if symbol in seen:
                    continue
                seen.add(symbol)
                found.append(method)
    return tuple(found)


def _resolve_imported_attribute(
    index: SymbolIndex,
    imported: ImportBindings,
    owner: Definition,
    call: CallRef,
    receiver: str,
    attribute: str,
    resolutions: list[Resolution],
) -> None:
    scope: Definition | None = owner
    while scope is not None:
        if scope.kind != "class":
            if _defined_in(index, scope, receiver):
                _record_call(owner, call, (), "", resolutions)
                return
            brought_in = _imported_in(index, imported, scope, receiver)
            if brought_in is not None:
                found = _attributes_on_targets(index, brought_in, attribute, imported.exports)
                _record_call(owner, call, found, "imported-name", resolutions)
                return
        scope = _parent_of(index, scope)
    _record_call(owner, call, (), "", resolutions)


def _attributes_on_targets(
    index: SymbolIndex,
    brought_in: Sequence[Definition],
    attribute: str,
    exports: _Exports | None = None,
) -> tuple[Definition, ...]:
    """Where ``receiver.attribute`` lands when ``receiver`` was imported.

    ``receiver`` may be an imported module (``mod.func()``) or an imported class
    (``Cls.classmethod()``, ``Cls.Nested()``). For a module the attribute is one
    of its top-level definitions, following a re-export when needed. For a class
    it is one of the class's own members.
    """

    found: list[Definition] = []
    seen: set[SymbolRef] = set()
    for target in brought_in:
        if target.kind == "module":
            items = _defined_in(index, target, attribute)
            if not items and exports is not None:
                # ``pkg.name`` where pkg/__init__.py imports name from a submodule.
                items = exports.find(target.qualified_name, attribute)
        elif target.kind == "class":
            items = _defined_in(index, target, attribute)
        else:
            continue
        for item in items:
            symbol = _symbol(item)
            if symbol in seen:
                continue
            seen.add(symbol)
            found.append(item)
    return tuple(found)


def resolve_bases(extracts: Sequence[ModuleExtract]) -> tuple[Resolution, ...]:

    index = build_index(extracts)
    imported = bind_imports(extracts)
    resolutions: list[Resolution] = []
    for extract in extracts:
        for definition in extract.definitions:
            if definition.kind != "class":
                continue
            scope = _parent_of(index, definition)
            for base in definition.bases:
                _resolve_base(index, imported, definition, scope, base, resolutions)
            for keyword in definition.keywords:
                expression = _metaclass_expression(keyword)
                if expression is None:
                    continue
                _resolve_base(
                    index,
                    imported,
                    definition,
                    scope,
                    expression,
                    resolutions,
                    method="metaclass",
                )
    return tuple(resolutions)


def _resolve_base(
    index: SymbolIndex,
    imported: ImportBindings,
    class_def: Definition,
    scope: Definition | None,
    expression: str,
    resolutions: list[Resolution],
    method: str = "",
) -> None:
    form = _base_form(expression)
    if form == "dynamic":
        _record_inherits(class_def, expression, (), "dynamic-base", resolutions)
        return
    if form == "name":
        targets, found = _lookup_name_outside(index, imported, scope, expression)
    elif form == "attribute":
        receiver, _, attribute = expression.partition(".")
        targets, found = _lookup_attribute_outside(index, imported, scope, receiver, attribute)
    else:
        targets, found = (), ""
    _record_inherits(class_def, expression, targets, method or found, resolutions)


def _base_form(expression: str) -> str:
    text = expression.strip()
    if text.isidentifier():
        return "name"
    receiver, dot, rest = text.partition(".")
    if dot and receiver.isidentifier() and rest.isidentifier():
        return "attribute"
    if dot and all(part.isidentifier() for part in text.split(".")):
        return "chain"
    return "dynamic"


def _metaclass_expression(keyword: str) -> str | None:
    name, separator, value = keyword.partition("=")
    if separator and name == "metaclass":
        return value
    return None


def _lookup_name_outside(
    index: SymbolIndex,
    imported: ImportBindings,
    scope: Definition | None,
    name: str,
) -> tuple[tuple[Definition, ...], str]:
    current = scope
    while current is not None:
        defined = _defined_in(index, current, name)
        if defined:
            return defined, "local-name"
        brought_in = _imported_in(index, imported, current, name)
        if brought_in is not None:
            return brought_in, "imported-name"
        current = _parent_of(index, current)
    return (), ""


def _lookup_attribute_outside(
    index: SymbolIndex,
    imported: ImportBindings,
    scope: Definition | None,
    receiver: str,
    attribute: str,
) -> tuple[tuple[Definition, ...], str]:
    current = scope
    while current is not None:
        if _defined_in(index, current, receiver):
            return (), ""
        brought_in = _imported_in(index, imported, current, receiver)
        if brought_in is not None:
            found = _attributes_on_targets(index, brought_in, attribute, imported.exports)
            return found, "imported-name"
        current = _parent_of(index, current)
    return (), ""


def _record_inherits(
    class_def: Definition,
    expression: str,
    targets: Sequence[Definition],
    method: str,
    resolutions: list[Resolution],
) -> None:
    chosen = tuple(targets)
    resolutions.append(
        Resolution(
            kind="inherits",
            owner=_symbol(class_def),
            targets=tuple(_symbol(item) for item in chosen),
            state=_state(len(chosen)),
            method=method,
            path=class_def.span.path,
            line=class_def.span.start_line,
            detail=expression,
        )
    )


def resolve(
    extracts: Sequence[ModuleExtract],
) -> tuple[SymbolIndex, tuple[Resolution, ...]]:
    index = build_index(extracts)
    imported = bind_imports(extracts)
    name_calls = resolve_name_calls(extracts)
    bases = resolve_bases(extracts)
    attribute_calls = resolve_attribute_calls(extracts, bases)
    resolutions = imported.resolutions() + name_calls + attribute_calls + bases
    return index, resolutions
