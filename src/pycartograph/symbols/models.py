from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

DefinitionKind = Literal["module", "class", "function", "method"]
CallForm = Literal["name", "attribute", "other"]


@dataclass(frozen=True, slots=True)
class SourceSpan:
    path: str
    start_line: int
    start_col: int
    end_line: int
    end_col: int


@dataclass(frozen=True, slots=True)
class Definition:
    kind: DefinitionKind
    name: str
    qualified_name: str
    span: SourceSpan
    parent: str | None
    bases: tuple[str, ...] = ()
    keywords: tuple[str, ...] = ()
    is_async: bool = False
    is_entrypoint: bool = False
    signature: str = ""
    doc: str = ""


@dataclass(frozen=True, slots=True)
class ImportRef:
    module: str | None
    name: str | None
    alias: str | None
    level: int
    holder_qualified_name: str
    span: SourceSpan


@dataclass(frozen=True, slots=True)
class CallRef:
    caller_qualified_name: str
    callee: str
    form: CallForm
    span: SourceSpan


@dataclass(frozen=True, slots=True)
class ParseError:
    path: str
    message: str
    line: int | None
    column: int | None


@dataclass(frozen=True, slots=True)
class ModuleExtract:
    path: str
    module_name: str
    definitions: tuple[Definition, ...]
    imports: tuple[ImportRef, ...]
    calls: tuple[CallRef, ...]
    errors: tuple[ParseError, ...]


ResolutionState = Literal["resolved", "candidate", "unresolved"]
ResolutionKind = Literal["import", "call", "inherits"]


@dataclass(frozen=True, slots=True)
class SymbolRef:
    qualified_name: str
    path: str
    start_line: int
    start_col: int


@dataclass(frozen=True, slots=True)
class Resolution:
    kind: ResolutionKind
    owner: SymbolRef
    targets: tuple[SymbolRef, ...]
    state: ResolutionState
    method: str
    path: str
    line: int
    detail: str = ""
