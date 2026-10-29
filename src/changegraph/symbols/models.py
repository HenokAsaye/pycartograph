"""Parse-result models shared by the parser and the resolver.

The parser fills one module extract per source file: definitions, imports,
calls, and parse errors. Names are recorded as written. Deciding which
definition a name points to is the resolver's job, and these records are not
graph nodes.

May import: the standard library only.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

DefinitionKind = Literal["module", "class", "function", "method"]
CallForm = Literal["name", "attribute", "other"]


@dataclass(frozen=True, slots=True)
class SourceSpan:
    """Where a definition, import, or call appears.

    Lines are 1-based, matching the file. Columns are 0-based, matching
    ``ast`` offsets.
    """

    path: str
    start_line: int
    start_col: int
    end_line: int
    end_col: int


@dataclass(frozen=True, slots=True)
class Definition:
    """A module, class, function, or method.

    ``qualified_name`` is the path-derived module name plus the nested names,
    such as ``src.auth.Token.validate``. ``bases`` holds the base expressions
    of a class as written, and is empty for every other kind. ``parent`` is
    the qualified name of the enclosing scope, or ``None`` for the module.
    """

    kind: DefinitionKind
    name: str
    qualified_name: str
    span: SourceSpan
    parent: str | None
    bases: tuple[str, ...] = ()
    is_async: bool = False


@dataclass(frozen=True, slots=True)
class ImportRef:
    """One imported name, as written.

    ``import os.path as osp`` stores ``module="os.path"`` and ``alias="osp"``.
    ``from .auth import validate_token`` stores ``name="validate_token"`` and
    ``level=1``. ``module`` is ``None`` for ``from . import name``.
    """

    module: str | None
    name: str | None
    alias: str | None
    level: int
    span: SourceSpan


@dataclass(frozen=True, slots=True)
class CallRef:
    """One call expression, without a resolved target.

    ``form`` is ``name`` for ``helper()``, ``attribute`` for ``self.helper()``
    or ``auth.validate_token()``, and ``other`` for anything else, such as
    ``funcs[0]()``. ``callee`` is the expression text in every case.
    """

    caller_qualified_name: str
    callee: str
    form: CallForm
    span: SourceSpan


@dataclass(frozen=True, slots=True)
class ParseError:
    """A syntax error from one file. ``column`` is 0-based when present."""

    path: str
    message: str
    line: int | None
    column: int | None


@dataclass(frozen=True, slots=True)
class ModuleExtract:
    """Everything the parser found in one source file."""

    path: str
    module_name: str
    definitions: tuple[Definition, ...]
    imports: tuple[ImportRef, ...]
    calls: tuple[CallRef, ...]
    errors: tuple[ParseError, ...]
