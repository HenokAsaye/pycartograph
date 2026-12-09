from __future__ import annotations

import ast
from collections.abc import Iterable
from typing import Any

from pycartograph.symbols.models import (
    CallForm,
    CallRef,
    Definition,
    DefinitionKind,
    ImportRef,
    ModuleExtract,
    ParseError,
    SourceSpan,
)

_Function = ast.FunctionDef | ast.AsyncFunctionDef
_Scoped = ast.ClassDef | _Function


def _path_parts(relative_path: str) -> list[str]:
    parts: list[str] = []
    for part in relative_path.replace("\\", "/").split("/"):
        if part in ("", "."):
            continue
        if part == "..":
            if parts:
                parts.pop()
            continue
        parts.append(part)
    return parts


def import_module_names(
    relative_paths: Iterable[str],
    imported: Iterable[str] = (),
) -> dict[str, str]:
    """Name each file the way the repository's own imports name it.

    Directories with an ``__init__.py`` are packages and always stay in the
    name. The directories above the outermost package (such as ``src``) may or
    may not be part of it: a project can put ``src`` on the import path and
    write ``import pkg.mod``, or run from the root and write
    ``import src.pkg.mod``. ``imported`` holds the absolute module names the
    code imports (``from a import b`` counts as ``a`` and ``a.b``). For each
    such directory, the form those imports use most is chosen. With no import
    to go by, the name is the dotted path, as :func:`module_name_from_path`
    gives it. Two files may end up with one name.
    """

    cleaned = {path: _path_parts(path) for path in relative_paths}
    packages = {
        tuple(parts[:-1]) for parts in cleaned.values() if parts and parts[-1] == "__init__.py"
    }
    used: dict[str, int] = {}
    for name in imported:
        used[name] = used.get(name, 0) + 1

    starts: dict[str, int] = {}
    groups: dict[tuple[str, ...], list[str]] = {}
    for path, parts in cleaned.items():
        start = len(parts) - 1
        while start > 0 and tuple(parts[:start]) in packages:
            start -= 1
        starts[path] = start
        groups.setdefault(tuple(parts[:start]), []).append(path)

    names: dict[str, str] = {}
    for folder, members in groups.items():
        chosen = 0
        best = 0
        for cut in range(len(folder), -1, -1):
            score = 0
            for path in members:
                name = module_name_from_path("/".join(cleaned[path][cut:]))
                score += used.get(name, 0)
            if score > best:
                best = score
                chosen = cut
        for path in members:
            names[path] = module_name_from_path("/".join(cleaned[path][chosen:]))
    return names


def absolute_imports(extracts: Iterable[ModuleExtract]) -> tuple[str, ...]:
    """The absolute module names that ``import`` statements in ``extracts`` reach."""

    found: list[str] = []
    for extract in extracts:
        for imported in extract.imports:
            if imported.level != 0 or not imported.module:
                continue
            found.append(imported.module)
            if imported.name and imported.name != "*":
                found.append(f"{imported.module}.{imported.name}")
    return tuple(found)


def module_name_from_path(relative_path: str) -> str:
    parts = _path_parts(relative_path)
    if not parts:
        return ""
    filename = parts[-1]
    if filename == "__init__.py":
        parts.pop()
        if not parts:
            return "__init__"
        return ".".join(parts)
    if filename.endswith(".py"):
        stem = filename[:-3]
        parts[-1] = stem or filename
    return ".".join(parts)


def parse_source(relative_path: str, text: str, module_name: str | None = None) -> ModuleExtract:
    """Parse one file. ``module_name`` defaults to the name the path spells.

    Pass the name from :func:`import_module_names` when the whole file set is
    known, so qualified names match what other files import.
    """

    if text.startswith("\ufeff"):
        text = text[1:]
    if module_name is None:
        module_name = module_name_from_path(relative_path)
    try:
        tree = ast.parse(text, filename=relative_path)
    except SyntaxError as exc:
        return _failed_extract(relative_path, module_name, exc)
    except ValueError as exc:
        return _failed_message(relative_path, module_name, str(exc))
    except RecursionError:
        return _nested_too_deep(relative_path, module_name)

    is_entry_module, entry_names = _entrypoint_signals(relative_path, tree.body)
    extractor = _Extractor(relative_path, module_name, text, is_entry_module, entry_names)
    try:
        extractor.visit(tree)
    except RecursionError:
        return _nested_too_deep(relative_path, module_name)
    return extractor.result()


def _entrypoint_signals(path: str, body: list[ast.stmt]) -> tuple[bool, frozenset[str]]:

    names: set[str] = set()
    has_guard = False
    for statement in body:
        if isinstance(statement, ast.If) and _is_main_guard(statement.test):
            has_guard = True
            for inner in ast.walk(statement):
                if isinstance(inner, ast.Call) and isinstance(inner.func, ast.Name):
                    names.add(inner.func.id)
    is_main_file = path.replace("\\", "/").rsplit("/", 1)[-1] == "__main__.py"
    return (has_guard or is_main_file), frozenset(names)


def _is_main_guard(test: ast.expr) -> bool:
    if not isinstance(test, ast.Compare) or len(test.ops) != 1:
        return False
    if not isinstance(test.ops[0], ast.Eq):
        return False
    left, right = test.left, test.comparators[0]
    return (_is_name_dunder(left) and _is_main_literal(right)) or (
        _is_main_literal(left) and _is_name_dunder(right)
    )


def _is_name_dunder(node: ast.expr) -> bool:
    return isinstance(node, ast.Name) and node.id == "__name__"


def _is_main_literal(node: ast.expr) -> bool:
    return isinstance(node, ast.Constant) and node.value == "__main__"


class _Extractor:
    def __init__(
        self,
        path: str,
        module_name: str,
        text: str,
        is_entry_module: bool = False,
        entry_names: frozenset[str] = frozenset(),
    ) -> None:
        self.path = path
        self.module_name = module_name
        self.text = text
        self.is_entry_module = is_entry_module
        self.entry_names = entry_names
        self.stack: list[tuple[str, str]] = [("module", module_name)]
        self.definitions: list[Definition] = []
        self.imports: list[ImportRef] = []
        self.calls: list[CallRef] = []

    def result(self) -> ModuleExtract:
        return ModuleExtract(
            path=self.path,
            module_name=self.module_name,
            definitions=tuple(self.definitions),
            imports=tuple(self.imports),
            calls=tuple(self.calls),
            errors=(),
        )

    def visit(self, node: ast.AST) -> None:
        work: list[ast.AST | tuple[Any, ...]] = [node]
        while work:
            item = work.pop()
            if isinstance(item, tuple):
                self._apply(item)
            else:
                self._dispatch(item, work)

    def _apply(self, step: tuple[Any, ...]) -> None:
        tag = step[0]
        if tag == "pop":
            self.stack.pop()
        elif tag == "bare":
            self._record_bare_decorator(step[1])
        elif tag == "class":
            self._define_class(step[1])
        elif tag == "function":
            self._define_function(step[1], is_async=step[2])

    def _dispatch(self, node: ast.AST, work: list[ast.AST | tuple[Any, ...]]) -> None:
        if isinstance(node, ast.Module):
            self._queue_module(node, work)
        elif isinstance(node, ast.ClassDef):
            self._queue_class(node, work)
        elif isinstance(node, ast.FunctionDef):
            self._queue_function(node, work, is_async=False)
        elif isinstance(node, ast.AsyncFunctionDef):
            self._queue_function(node, work, is_async=True)
        elif isinstance(node, ast.Import):
            self._record_import(node)
        elif isinstance(node, ast.ImportFrom):
            self._record_import_from(node)
        elif isinstance(node, ast.Call):
            self._record_call(node)
            _queue_children(node, work)
        elif isinstance(node, ast.Attribute):
            current = node.value
            while isinstance(current, ast.Attribute):
                current = current.value
            work.append(current)
        else:
            _queue_children(node, work)

    def _queue_module(self, node: ast.Module, work: list[ast.AST | tuple[Any, ...]]) -> None:
        self.definitions.append(
            Definition(
                kind="module",
                name=_module_short_name(self.module_name),
                qualified_name=self.module_name,
                span=_module_span(self.path, self.text),
                parent=None,
                is_entrypoint=self.is_entry_module,
                doc=_docstring(node),
            )
        )
        _queue_nodes(node.body, work)

    def _queue_class(self, node: ast.ClassDef, work: list[ast.AST | tuple[Any, ...]]) -> None:
        work.append(("pop",))
        _queue_nodes(node.body, work)
        work.append(("class", node))
        _queue_nodes(getattr(node, "type_params", ()), work)
        _queue_nodes([keyword.value for keyword in node.keywords], work)
        _queue_nodes(node.bases, work)
        for decorator in reversed(node.decorator_list):
            self._queue_decorator(decorator, work)

    def _queue_function(
        self,
        node: _Function,
        work: list[ast.AST | tuple[Any, ...]],
        *,
        is_async: bool,
    ) -> None:
        work.append(("pop",))
        _queue_nodes(node.body, work)
        work.append(("function", node, is_async))
        _queue_nodes(getattr(node, "type_params", ()), work)
        _queue_nodes(_annotations(node), work)
        _queue_nodes(_defaults(node.args), work)
        for decorator in reversed(node.decorator_list):
            self._queue_decorator(decorator, work)

    def _queue_decorator(self, decorator: ast.expr, work: list[ast.AST | tuple[Any, ...]]) -> None:
        # ``@deco`` has no Call node, but Python still calls deco with the definition.
        work.append(decorator)
        if not isinstance(decorator, ast.Call):
            work.append(("bare", decorator))

    def _define_class(self, node: ast.ClassDef) -> None:
        qualified_name = self._qualify(node.name)
        self.definitions.append(
            Definition(
                kind="class",
                name=node.name,
                qualified_name=qualified_name,
                span=self._definition_span(node),
                parent=self.stack[-1][1],
                bases=tuple(_safe_unparse(base) for base in node.bases),
                keywords=_class_keywords(node),
                signature=_class_signature(node),
                doc=_docstring(node),
            )
        )
        self.stack.append(("class", qualified_name))

    def _define_function(self, node: _Function, *, is_async: bool) -> None:
        parent_kind, parent_name = self.stack[-1]
        kind: DefinitionKind = "method" if parent_kind == "class" else "function"
        qualified_name = self._qualify(node.name)
        is_entrypoint = parent_kind == "module" and node.name in self.entry_names
        self.definitions.append(
            Definition(
                kind=kind,
                name=node.name,
                qualified_name=qualified_name,
                span=self._definition_span(node),
                parent=parent_name,
                is_async=is_async,
                is_entrypoint=is_entrypoint,
                signature=_function_signature(node, is_async=is_async),
                doc=_docstring(node),
            )
        )
        self.stack.append((kind, qualified_name))

    def _record_bare_decorator(self, decorator: ast.expr) -> None:
        form, callee = _callee(decorator)
        self.calls.append(
            CallRef(
                caller_qualified_name=self.stack[-1][1],
                callee=callee,
                form=form,
                span=self._span(decorator),
            )
        )

    def _record_call(self, node: ast.Call) -> None:
        form, callee = _callee(node.func)
        self.calls.append(
            CallRef(
                caller_qualified_name=self.stack[-1][1],
                callee=callee,
                form=form,
                span=self._span(node),
            )
        )

    def _record_import(self, node: ast.Import) -> None:
        statement = self._span(node)
        holder = self.stack[-1][1]
        for alias in node.names:
            self.imports.append(
                ImportRef(
                    module=alias.name,
                    name=None,
                    alias=alias.asname,
                    level=0,
                    holder_qualified_name=holder,
                    span=self._alias_span(alias, statement),
                )
            )

    def _record_import_from(self, node: ast.ImportFrom) -> None:
        statement = self._span(node)
        holder = self.stack[-1][1]
        for alias in node.names:
            self.imports.append(
                ImportRef(
                    module=node.module,
                    name=alias.name,
                    alias=alias.asname,
                    level=node.level,
                    holder_qualified_name=holder,
                    span=self._alias_span(alias, statement),
                )
            )

    def _alias_span(self, alias: ast.alias, statement: SourceSpan) -> SourceSpan:
        start_line = getattr(alias, "lineno", None)
        start_col = getattr(alias, "col_offset", None)
        end_line = getattr(alias, "end_lineno", None)
        end_col = getattr(alias, "end_col_offset", None)
        if None in (start_line, start_col, end_line, end_col):
            return statement
        return SourceSpan(
            path=self.path,
            start_line=start_line,
            start_col=start_col,
            end_line=end_line,
            end_col=end_col,
        )

    def _definition_span(self, node: _Scoped) -> SourceSpan:
        span = self._span(node)
        if not node.decorator_list:
            return span
        first = node.decorator_list[0]
        return SourceSpan(
            path=span.path,
            start_line=first.lineno,
            start_col=first.col_offset,
            end_line=span.end_line,
            end_col=span.end_col,
        )

    def _qualify(self, name: str) -> str:
        parent = self.stack[-1][1]
        if parent == "":
            return name
        return f"{parent}.{name}"

    def _span(self, node: ast.AST) -> SourceSpan:
        end_line = getattr(node, "end_lineno", None) or node.lineno
        end_col = getattr(node, "end_col_offset", None)
        if end_col is None:
            end_col = node.col_offset
        return SourceSpan(
            path=self.path,
            start_line=node.lineno,
            start_col=node.col_offset,
            end_line=end_line,
            end_col=end_col,
        )


def _queue_nodes(nodes: Any, work: list[ast.AST | tuple[Any, ...]]) -> None:
    work.extend(reversed(tuple(nodes)))


def _queue_children(node: ast.AST, work: list[ast.AST | tuple[Any, ...]]) -> None:
    _queue_nodes(ast.iter_child_nodes(node), work)


def _defaults(arguments: ast.arguments) -> list[ast.expr]:
    return [item for item in (*arguments.defaults, *arguments.kw_defaults) if item is not None]


def _annotations(node: _Function) -> list[ast.expr]:
    arguments = node.args
    parameters = [*arguments.posonlyargs, *arguments.args, *arguments.kwonlyargs]
    if arguments.vararg is not None:
        parameters.append(arguments.vararg)
    if arguments.kwarg is not None:
        parameters.append(arguments.kwarg)
    found = [parameter.annotation for parameter in parameters if parameter.annotation is not None]
    if node.returns is not None:
        found.append(node.returns)
    return found


def _callee(expr: ast.expr) -> tuple[CallForm, str]:
    if isinstance(expr, ast.Name):
        return "name", expr.id
    names: list[str] = []
    current = expr
    while isinstance(current, ast.Attribute):
        names.append(current.attr)
        current = current.value
    if names and isinstance(current, ast.Name):
        names.append(current.id)
        names.reverse()
        return "attribute", ".".join(names)
    return "other", _safe_unparse(expr)


def _safe_unparse(node: ast.AST) -> str:
    try:
        return ast.unparse(node)
    except RecursionError:
        return type(node).__name__


_DOC_LIMIT = 200


def _docstring(node: ast.Module | _Scoped) -> str:
    """The first paragraph of the docstring, whitespace-collapsed and truncated.

    Empty when the node has no docstring. Recorded verbatim; nothing is invented.
    """

    raw = ast.get_docstring(node, clean=True)
    if not raw:
        return ""
    paragraph = " ".join(raw.strip().split("\n\n", 1)[0].split())
    if len(paragraph) > _DOC_LIMIT:
        paragraph = paragraph[: _DOC_LIMIT - 1].rstrip() + "…"
    return paragraph


def _function_signature(node: _Function, *, is_async: bool) -> str:
    prefix = "async def" if is_async else "def"
    signature = f"{prefix} {node.name}({_safe_unparse(node.args)})"
    if node.returns is not None:
        signature += f" -> {_safe_unparse(node.returns)}"
    return signature


def _class_signature(node: ast.ClassDef) -> str:
    parts = [_safe_unparse(base) for base in node.bases]
    parts.extend(_class_keywords(node))
    if parts:
        return f"class {node.name}({', '.join(parts)})"
    return f"class {node.name}"


def _class_keywords(node: ast.ClassDef) -> tuple[str, ...]:
    rendered: list[str] = []
    for keyword in node.keywords:
        value = _safe_unparse(keyword.value)
        if keyword.arg is None:
            rendered.append(f"**{value}")
        else:
            rendered.append(f"{keyword.arg}={value}")
    return tuple(rendered)


def _failed_message(path: str, module_name: str, message: str) -> ModuleExtract:
    return ModuleExtract(
        path=path,
        module_name=module_name,
        definitions=(),
        imports=(),
        calls=(),
        errors=(ParseError(path=path, message=message, line=None, column=None),),
    )


def _failed_extract(path: str, module_name: str, exc: SyntaxError) -> ModuleExtract:
    column = None if not exc.offset else exc.offset - 1
    return ModuleExtract(
        path=path,
        module_name=module_name,
        definitions=(),
        imports=(),
        calls=(),
        errors=(
            ParseError(
                path=path,
                message=exc.msg or "invalid syntax",
                line=exc.lineno,
                column=column,
            ),
        ),
    )


def _nested_too_deep(path: str, module_name: str) -> ModuleExtract:
    return ModuleExtract(
        path=path,
        module_name=module_name,
        definitions=(),
        imports=(),
        calls=(),
        errors=(
            ParseError(
                path=path,
                message="source is nested too deeply to parse",
                line=None,
                column=None,
            ),
        ),
    )


def _module_short_name(module_name: str) -> str:
    if module_name == "":
        return "__init__"
    return module_name.rsplit(".", 1)[-1]


def _module_span(path: str, text: str) -> SourceSpan:
    lines = _python_lines(text)
    return SourceSpan(
        path=path,
        start_line=1,
        start_col=0,
        end_line=len(lines),
        # ``ast`` columns count UTF-8 bytes, so the module end must too, or a
        # definition ending on a last line with non-ASCII text overruns it.
        end_col=len(lines[-1].encode("utf-8")),
    )


def _python_lines(text: str) -> list[str]:
    """Split on Python line breaks. A form feed stays on its line."""

    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    if normalized.endswith("\n"):
        normalized = normalized[:-1]
    if normalized == "":
        return [""]
    return normalized.split("\n")
