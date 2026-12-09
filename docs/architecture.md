# Architecture

PyCartograph is a pipeline of independent stages. Each stage accepts a typed input and returns a typed output, so it can be built and tested without the stages around it.

```text
Repository → scanner → parser → resolver → graph builder → graph
                                                            │
Git revisions → change set → changed symbol ids ────────────┤
                                                            ▼
                                                     impact analysis → report → CLI / Python caller
```

`Project` is the public facade. Callers open a repository, build the graph, and run queries through it; they do not assemble the stages themselves.

## Stage contracts

| Stage | Module | Input | Output |
|---|---|---|---|
| Scanner | `repository/scanner.py` | A starting path and exclusion rules | `ScanResult.files`, one `SourceFile` per module, for the parser |
| Parser | `parsing/python_parser.py` | One source-file record | Module extract |
| Resolver | `symbols/resolver.py` | All module extracts | Symbol index and resolution results |
| Graph builder | `graph/builder.py` | Extracts and resolution results | Program graph |
| Impact analysis | `analysis/impact.py` | Graph and changed symbol ids | Impact report |
| Git | `integrations/git.py` | Two revisions | Change set and changed symbol ids |
| Serialization | `graph/serialization.py` | Program graph | JSON, and back |
| CLI | `cli.py` | Command-line arguments | Text or JSON report |

## Scanner

The scanner is split so the walk does not own Python's names or the records it returns:

| Module | Owns |
|---|---|
| `repository/constants.py` | Size limit, universal directory names, and the Python names |
| `repository/python.py` | The Python `LanguageProfile`, the only language shipped now |
| `repository/models.py` | `SourceFile`, `ScanResult`, and the other scan records |
| `repository/scanner.py` | Root discovery and the directory walk |

`find_root` starts at the path it is given. When that directory already contains a version-control directory or a marker from the active language (for Python: `pyproject.toml`, `setup.py`, or `setup.cfg`), it is the project root. That is the usual case: the directory you enter the project from. A file path or a subdirectory walks upward to the nearest directory with one of those markers. With no marker, the given directory is the root.

`scan` walks that root and prunes excluded directories before descending, so virtual environments, caches, build output, and version-control metadata are never read. Eligible files are regular files whose suffix belongs to the language profile. Python accepts `.py`. Files must be at or under the size limit, and their resolved path must stay inside the root. Symlinks are not followed. A symlink that resolves outside the root is reported in `ScanResult.errors` and is not returned as a file. Another language adds a profile and its constants; it does not add a second walker.

`ScanResult.files` is the parser input, sorted by repository-relative path. Each `SourceFile` carries `relative_path`, `absolute_path`, and the UTF-8 `text`. The parser consumes those records and does not walk the filesystem. `ScanResult.tree` groups the same records into the directories that contain them. Syntax errors are not decided here.

## Parser

`parse_source(relative_path, text)` reads one scanner record and returns a `ModuleExtract`. By default the module name comes from the path: `src/auth.py` is `src.auth`, and `src/pkg/__init__.py` is `src.pkg`. When the whole file set is known, `import_module_names` names each file the way the repository's own imports name it: folders with an `__init__.py` always stay in the name, and the folders above the outermost package (such as `src`) are kept or dropped depending on which form the absolute imports in the code use (`pkg.mod` or `src.pkg.mod`). With no import to go by, the path name is kept. `Project` parses once, picks the names, and re-parses only the files whose name changed. The resolver also follows re-exports (`from pkg import name` where `pkg/__init__.py` imports `name` from a submodule, including `from .sub import *`) and accepts the path spelling of a renamed module. Backslashes count as separators, and `.` and `..` segments are collapsed. A leading byte-order mark is ignored. The extract contains the module itself, its classes, functions, and methods, each with a qualified name and a source span. A function directly inside a class is a method. A function inside a method stays a function.

Imports and calls are stored as written. An import also records the module, class, or function it sits inside, and each imported name keeps its own span. The module span counts a line only at a Python line break, so a form feed stays on its line. `from .auth import validate_token as vt` keeps the relative level and the alias. `validate_token()` is a name call, `self.validate()` is an attribute call, and `funcs[0]()` is recorded as other. A bare decorator such as `@deco` is recorded as a call in the enclosing scope, because Python calls it with the definition. Calls in defaults, annotations, and type-parameter bounds are recorded in that same enclosing scope. A class keeps its base expressions and keywords such as `metaclass=Meta` and `**extra`. A definition span starts at its first decorator. The parser does not choose a target for any of these names.

`ast.parse` stops at the first syntax error. That error is returned on the extract, the definitions stay empty, and parsing the next file continues. A source string Python rejects before building a tree, including one nested too deeply to parse, is returned the same way, as a parse error, instead of crashing the scan.

The intermediate models live in two places:

- `symbols/models.py` holds the parser extract and the `Resolution` records the graph builder consumes. A resolution names the definition that contains a reference, the targets, and whether that reference is resolved, a candidate, or unresolved. The resolver fills those records. The builder does not invent them.
- `graph/models.py` holds the graph: nodes, edges, evidence, and their kinds.

Keeping these separate lets the resolver be tested on hand-written extracts and the graph builder be tested on extracts plus resolution records.

## Dependency rules

Imports point down the pipeline. A module may only import what is listed for it.

| Module | May import |
|---|---|
| `repository` | Standard library |
| `symbols.models` | Standard library |
| `parsing` | `symbols.models` |
| `symbols.resolver` | `symbols.models` |
| `graph.models` | Standard library |
| `graph.builder` | `graph.models`, `symbols.models` |
| `graph.serialization` | `graph.models` |
| `analysis` | `graph.models` |
| `integrations` | `graph.models` |
| `project` | Every core subpackage |
| `cli` | `project`, result types from `analysis` |

No core subpackage imports `project` or `cli`. A future research layer reads serialized graphs and is never imported by the core, so the deterministic pipeline has no machine-learning dependency.

## Graph

`build_graph(extracts, resolutions)` turns module extracts into a program graph. Every definition becomes a node. The id is `module.path::kind::name`, and the kind word is the same one the parser uses: `src.auth::function::validate_token`, `src.auth::method::Token.validate`, and `src.auth::module::src.auth`. A later definition with the same id keeps its own node. The id gains `@line:column`, and if that is still taken, the file path. Nodes are ordered by file, then by source position.

A `CONTAINS` edge runs from a module, class, or function to each definition nested directly inside it. The parent name and the source span pick the container, so two classes with the same name stay distinct. `IMPORTS`, `CALLS`, and `INHERITS` edges are copied from resolution records, in the order those records were given. The builder does not read a call and choose a target.

Every edge carries evidence: file, line, method, state, and an optional detail. A resolved edge has one target. A candidate edge has one or more targets and no single winner. An unresolved edge names the reference and has no target. Those edges stay in the graph.

`CALLS`, `IMPORTS`, and `INHERITS` point from the dependent symbol to the symbol it depends on. A `CALLS` edge from `handle_request` to `validate_token` means `handle_request` calls `validate_token`. Impact analysis walks those edges in reverse. `CONTAINS` points from the container to the definition inside it.

An `IMPORTS` edge normally points at the imported definition, such as the class `from pkg.models import EdgeKind` names. When that name has no node of its own — a module-level constant, type alias, or singleton, which the parser does not record as a definition — but its module is in the repository, the edge instead points at that module and its evidence method is `module`. This keeps the repository overview's module-to-module dependency lines complete. The imported name stays unbound, so calls never mis-resolve to the module, and an import whose module is not in the repository (standard library or third party) stays unresolved with method `external`.

The graph is a custom structure with lookup by id, by qualified name, and in either direction. NetworkX is not a dependency. The core has no runtime libraries, and every edge has to carry evidence. `to_json` and `from_json` write version 1 of this structure and read it back. Loading checks that every endpoint exists.

| State | Meaning |
|---|---|
| Resolved | One target was identified from static evidence |
| Candidate | One or more plausible targets; none established uniquely |
| Unresolved | A reference was recognized but no reliable target found |

Candidate and unresolved references stay in the graph so reports can show uncertainty instead of hiding it.

## Impact results

Each reported symbol is classified as direct, transitive, or uncertain, and includes the dependency path and edge evidence that connect it to the changed symbol. A symbol with no path has no known impact within the model; that is not proof that the change is safe for it.

## Execution model

PyCartograph reads source text and parses it with `ast`. It never imports or executes repository code. The scanner also enforces file-size limits and refuses paths that resolve outside the repository root.

## Testing boundaries

| Layer | Tested with |
|---|---|
| Scanner | A temporary directory tree |
| Parser | Source strings |
| Resolver | Hand-written module extracts |
| Graph builder | Extracts and resolution results |
| Impact analysis | Hand-built graphs |
| Git | A temporary Git repository |
| Full pipeline | Small fixture repositories under `tests/fixtures` |
