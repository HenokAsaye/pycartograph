from __future__ import annotations

import ast
from pathlib import PurePosixPath

from changegraph.symbols.models import (
    CallForm,
    CallRef,
    Definition,
    DefinitionKind,
    ImportRef,
    ModuleExtract,
    ParseError,
    SourceSpan,
)


def module_name_from_path(relative_path: str) -> str:
    path = PurePosixPath(relative_path)
    if path.name == "__init__.py":
        if path.parent.parts == ():
            return "__init__"
        return ".".join(path.parent.parts)
    if path.suffix == ".py":
        path = path.with_suffix("")
    return ".".join(path.parts)


def parse_source(relative_path: str, text: str) -> ModuleExtract:

    module_name = module_name_from_path(relative_path)
    try:
        tree = ast.parse(text, filename=relative_path)
    except SyntaxError as exc:
        column = None if exc.offset is None else exc.offset - 1
        return ModuleExtract(
            path=relative_path,
            module_name=module_name,
            definitions=(),
            imports=(),
            calls=(),
            errors=(
                ParseError(
                    path=relative_path,
                    message=exc.msg,
                    line=exc.lineno,
                    column=column,
                ),
            ),
        )

    extractor = _Extractor(relative_path, module_name, text)
    extractor.visit(tree)
    return extractor.result()


class _Extractor(ast.NodeVisitor):
    def __init__(self, path: str, module_name: str, text: str) -> None:
        self.path = path
        self.module_name = module_name
        self.text = text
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

    def visit_Module(self, node: ast.Module) -> None:
        self.definitions.append(
            Definition(
                kind="module",
                name=_module_short_name(self.module_name),
                qualified_name=self.module_name,
                span=_module_span(self.path, node, self.text),
                parent=None,
            )
        )
        for statement in node.body:
            self.visit(statement)

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        for decorator in node.decorator_list:
            self.visit(decorator)
        for base in node.bases:
            self.visit(base)
        for keyword in node.keywords:
            self.visit(keyword.value)

        qualified_name = self._qualify(node.name)
        self.definitions.append(
            Definition(
                kind="class",
                name=node.name,
                qualified_name=qualified_name,
                span=self._span(node),
                parent=self.stack[-1][1],
                bases=tuple(ast.unparse(base) for base in node.bases),
            )
        )
        self.stack.append(("class", qualified_name))
        for statement in node.body:
            self.visit(statement)
        self.stack.pop()

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._visit_function(node, is_async=False)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self._visit_function(node, is_async=True)

    def visit_Import(self, node: ast.Import) -> None:
        span = self._span(node)
        for alias in node.names:
            self.imports.append(
                ImportRef(
                    module=alias.name,
                    name=None,
                    alias=alias.asname,
                    level=0,
                    span=span,
                )
            )

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        span = self._span(node)
        for alias in node.names:
            self.imports.append(
                ImportRef(
                    module=node.module,
                    name=alias.name,
                    alias=alias.asname,
                    level=node.level,
                    span=span,
                )
            )

    def visit_Call(self, node: ast.Call) -> None:
        form, callee = _callee(node.func)
        self.calls.append(
            CallRef(
                caller_qualified_name=self.stack[-1][1],
                callee=callee,
                form=form,
                span=self._span(node),
            )
        )
        self.generic_visit(node)

    def _visit_function(self, node: ast.FunctionDef | ast.AsyncFunctionDef, is_async: bool) -> None:
        for decorator in node.decorator_list:
            self.visit(decorator)
        self._visit_defaults(node.args)

        parent_kind, parent_name = self.stack[-1]
        kind: DefinitionKind = "method" if parent_kind == "class" else "function"
        qualified_name = self._qualify(node.name)
        self.definitions.append(
            Definition(
                kind=kind,
                name=node.name,
                qualified_name=qualified_name,
                span=self._span(node),
                parent=parent_name,
                is_async=is_async,
            )
        )
        self.stack.append((kind, qualified_name))
        for statement in node.body:
            self.visit(statement)
        self.stack.pop()

    def _visit_defaults(self, arguments: ast.arguments) -> None:
        for default in (*arguments.defaults, *arguments.kw_defaults):
            if default is not None:
                self.visit(default)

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


def _callee(expr: ast.expr) -> tuple[CallForm, str]:
    if isinstance(expr, ast.Name):
        return "name", expr.id
    if isinstance(expr, ast.Attribute):
        form, inner = _callee(expr.value)
        if form in {"name", "attribute"}:
            return "attribute", f"{inner}.{expr.attr}"
        return "other", ast.unparse(expr)
    return "other", ast.unparse(expr)


def _module_short_name(module_name: str) -> str:
    if module_name == "":
        return "__init__"
    return module_name.rsplit(".", 1)[-1]


def _module_span(path: str, node: ast.Module, text: str) -> SourceSpan:
    end_line = getattr(node, "end_lineno", None)
    if getattr(node, "lineno", None) and end_line:
        return SourceSpan(
            path=path,
            start_line=node.lineno,
            start_col=node.col_offset,
            end_line=end_line,
            end_col=node.end_col_offset or 0,
        )
    if text.endswith("\n"):
        line_count = max(text.count("\n"), 1)
    else:
        line_count = max(text.count("\n") + 1, 1)
    return SourceSpan(path=path, start_line=1, start_col=0, end_line=line_count, end_col=0)
