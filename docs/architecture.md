# Architecture

CodeGraph is a pipeline of independent stages. Each stage accepts a typed input and returns a typed output, so it can be built and tested without the stages around it.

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

`parse_source(relative_path, text)` reads one scanner record and returns a `ModuleExtract`. The module name comes from the path: `src/auth.py` is `src.auth`, and `src/pkg/__init__.py` is `src.pkg`. The extract contains the module itself, its classes, functions, and methods, each with a qualified name and a source span. A function directly inside a class is a method. A function inside a method stays a function.

Imports and calls are stored as written. `from .auth import validate_token as vt` keeps the relative level and the alias. `validate_token()` is a name call, `self.validate()` is an attribute call, and `funcs[0]()` is recorded as other. Decorator calls and default-argument calls belong to the enclosing scope, because that is where Python evaluates them. The parser does not choose a target for any of these names.

`ast.parse` stops at the first syntax error. That error is returned on the extract, the definitions stay empty, and parsing the next file continues.

The intermediate models live in two places:

- `symbols/models.py` holds what the parser extracts: definitions, imports, call sites, and parse errors. The resolver will add resolution results later.
- `graph/models.py` holds the graph: nodes, edges, evidence, and their kinds.

Keeping these separate lets the resolver be tested on hand-written extracts and impact analysis be tested on hand-built graphs.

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

## Graph model

Node kinds are `MODULE`, `CLASS`, `FUNCTION`, and `METHOD`. Node ids are stable within a repository and take the form `module.path::kind::qualified.name`, for example `src.auth::function::validate_token`.

Edge kinds are `CONTAINS`, `IMPORTS`, `CALLS`, and `INHERITS`. Edges are directed from the dependent symbol to the symbol it depends on: a `CALLS` edge from `handle_request` to `validate_token` means `handle_request` calls `validate_token`. Impact analysis therefore walks edges in reverse.

Every edge carries evidence: file, line, resolution method, and resolution state.

| State | Meaning |
|---|---|
| Resolved | One target was identified from static evidence |
| Candidate | Several plausible targets; none established uniquely |
| Unresolved | A reference was recognized but no reliable target found |

Candidate and unresolved references stay in the graph so reports can show uncertainty instead of hiding it.

## Impact results

Each reported symbol is classified as direct, transitive, or uncertain, and includes the dependency path and edge evidence that connect it to the changed symbol. A symbol with no path has no known impact within the model; that is not proof that the change is safe for it.

## Execution model

CodeGraph reads source text and parses it with `ast`. It never imports or executes repository code. The scanner also enforces file-size limits and refuses paths that resolve outside the repository root.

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
