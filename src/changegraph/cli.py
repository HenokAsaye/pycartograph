from __future__ import annotations

import contextlib
import json
import os
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, NoReturn

import typer
from rich.console import Console, Group
from rich.panel import Panel
from rich.prompt import Confirm, Prompt
from rich.table import Table

from changegraph.analysis import Impact, ImpactReport
from changegraph.project import (
    ChangedFile,
    Project,
    ProjectAuthError,
    ProjectError,
    RevisionReport,
)

app = typer.Typer(
    name="codegraph",
    help=(
        "[bold]Read a Python repository and see what a change can reach.[/bold]\n\n"
        "Run it with no command and paste a repository link. "
        "The GitHub name, email, and token stay on this machine."
    ),
    rich_markup_mode="rich",
    invoke_without_command=True,
    no_args_is_help=False,
    context_settings={"help_option_names": ["-h", "--help"]},
)
console = Console(highlight=False)
err = Console(stderr=True, highlight=False)


@dataclass(frozen=True, slots=True)
class Identity:
    username: str
    email: str


def main() -> None:
    app()


@app.callback(invoke_without_command=True)
def _start(ctx: typer.Context) -> None:
    """Open the guided session when no command is given."""

    if ctx.invoked_subcommand is not None:
        return
    if sys.stdin.isatty() and sys.stdout.isatty():
        try:
            _session()
        except (KeyboardInterrupt, EOFError):
            console.print("\nBye.")
        return
    console.print(ctx.get_help())


@app.command()
def config(
    username: Annotated[
        str | None,
        typer.Option("--username", help="GitHub username to save on this machine."),
    ] = None,
    email: Annotated[
        str | None,
        typer.Option("--email", help="Email to save on this machine."),
    ] = None,
) -> None:
    """Save the GitHub name and email in the CLI's own file."""

    current = _load_identity()
    if username is None and email is None and current is not None and not _interactive():
        _show_identity(current)
        return
    if username is None and email is None and current is None and not _interactive():
        _fail(
            "No saved name. Pass --username and --email, or run this in a terminal. "
            f"File: {_config_path()}"
        )
    saved = _collect_identity(username, email, current)
    path = _save_identity(saved)
    console.print(
        Panel(
            f"[bold]{saved.username}[/bold] <{saved.email}>\n[dim]{path}[/dim]",
            title="Saved on this machine",
            border_style="green",
        )
    )


@app.command()
def graph(
    output: Annotated[
        Path | None,
        typer.Option("--output", "-o", help="File for the graph JSON. Use - for the terminal."),
    ] = None,
    root: Annotated[
        Path | None,
        typer.Option("--root", help="Local folder to read. The default is the current directory."),
    ] = None,
    url: Annotated[
        str | None,
        typer.Option(
            "--url", help="Repository link to clone, such as https://github.com/owner/name."
        ),
    ] = None,
) -> None:
    """Write the whole repository graph as JSON for the visualizer."""

    if url and root is not None:
        _fail("Pass a repository link or a local folder, not both.")
    _write_whole_graph(
        Path("graph.json") if output is None else output,
        root,
        url=url,
        confirm=False,
    )


@app.command("impact")
def impact_report(
    before: Annotated[
        str | None,
        typer.Argument(help="Earlier revision, such as [bold]HEAD~1[/bold]."),
    ] = None,
    after: Annotated[
        str | None,
        typer.Argument(help="Later revision, such as [bold]HEAD[/bold]."),
    ] = None,
    as_json: Annotated[
        bool,
        typer.Option("--json", help="Print the summary as JSON."),
    ] = False,
    output: Annotated[
        Path | None,
        typer.Option("--output", "-o", help="Also write the summary JSON to this file."),
    ] = None,
    graph_output: Annotated[
        Path | None,
        typer.Option("--graph", help="File for the impact graph JSON."),
    ] = None,
    full_graph: Annotated[
        Path | None,
        typer.Option("--full-graph", help="Also write the whole repository graph."),
    ] = None,
    root: Annotated[
        Path | None,
        typer.Option("--root", help="Local folder to read. The default is the current directory."),
    ] = None,
    url: Annotated[
        str | None,
        typer.Option(
            "--url", help="Repository link to clone, such as https://github.com/owner/name."
        ),
    ] = None,
) -> None:
    """Print what a change can reach, as text or JSON, and write the impact graph."""

    if url and root is not None:
        _fail("Pass a repository link or a local folder, not both.")

    if before is None or after is None:
        if not _interactive():
            _fail("Pass the earlier revision and the later revision.")
        before, after = _ask_revisions(before, after)
    _run_impact(
        before,
        after,
        root=root,
        as_json=as_json,
        output=output,
        graph_output=Path("impact-graph.json") if graph_output is None else graph_output,
        full_graph=full_graph,
        confirm=False,
        url=url,
    )


@dataclass
class _Workspace:
    project: Project | None = None


def _session() -> None:
    console.print("Run [bold]codegraph graph[/bold] or [bold]codegraph impact[/bold].")


def _session_turn(workspace: _Workspace, line: str) -> str:
    lowered = line.lower()
    if lowered in {"/help", "help"}:
        return (
            "Paste a link such as https://github.com/owner/name or owner/name.\n"
            "/graph    write graph.json in this folder\n"
            "/impact   compare HEAD~1 with HEAD\n"
            "/config   save your GitHub name and email on this machine\n"
            "/quit     leave"
        )
    if lowered in {"/config", "config"}:
        saved = _collect_identity(None, None, _load_identity())
        path = _save_identity(saved)
        return f"Saved {saved.username} <{saved.email}> to {path}"
    if lowered in {"/graph", "graph"}:
        nodes, edges, path = _save_graph(_require_project(workspace), Path("graph.json"))
        return f"Saved {nodes} symbols and {edges} edges to {path}"
    if lowered in {"/impact", "impact"} or lowered.startswith(("/impact ", "impact ")):
        parts = line.split()
        before = parts[1] if len(parts) > 1 else "HEAD~1"
        after = parts[2] if len(parts) > 2 else "HEAD"
        return _session_impact(_require_project(workspace), before, after)
    location = Path(line).expanduser()
    if location.exists():
        workspace.project = Project.open(location)
        return _opened(workspace.project, line, cloned=False)
    workspace.project = _open_link(line, stop=False)
    return _opened(workspace.project, workspace.project.label, cloned=True)


def _ask_revisions(before: str | None, after: str | None) -> tuple[str, str]:
    earlier = before or Prompt.ask("Earlier revision", default="HEAD~1")
    later = after or Prompt.ask("Later revision", default="HEAD")
    return earlier.strip(), later.strip()


def _write_whole_graph(
    output: Path,
    root: Path | None,
    *,
    url: str | None,
    confirm: bool,
) -> None:
    with _working("Cloning the repository" if url else "Reading the repository"):
        project = _open_link(url, stop=True) if url else _open(root)
        nodes, edges, saved = _save_graph(project, output, confirm=confirm)
    if str(output) == "-":
        return
    console.print(
        Panel(
            f"{nodes} symbols, {edges} edges",
            title="Repository graph",
            border_style="cyan",
        )
    )
    console.print(f"Saved to {saved}")


def _run_impact(
    before: str,
    after: str,
    *,
    root: Path | None,
    as_json: bool,
    output: Path | None,
    graph_output: Path,
    full_graph: Path | None,
    confirm: bool,
    url: str | None = None,
) -> None:
    with _working("Cloning the repository" if url else "Comparing the revisions"):
        project = _open_link(url, stop=True) if url else _open(root)
        try:
            report = project.compare(before, after)
        except ProjectError as exc:
            _fail(str(exc))
        impact_json = project.impact_graph_json(report.impact)
        whole_json = project.graph_json() if full_graph is not None else None
    identity = _load_identity()
    body = _summary_json(report, identity)
    if as_json:
        sys.stdout.write(body)
    else:
        _show_report(report, identity)
    if output is not None and _store(output, body, confirm=confirm):
        err.print(f"[green]Summary JSON[/green] {output.resolve()}")
    if _store(graph_output, impact_json, confirm=confirm):
        err.print(f"[green]Impact graph[/green] {graph_output.resolve()}")
    wrote_whole = (
        full_graph is not None
        and whole_json is not None
        and _store(full_graph, whole_json, confirm=confirm)
    )
    if wrote_whole and full_graph is not None:
        err.print(f"[green]Repository graph[/green] {full_graph.resolve()}")


def _require_project(workspace: _Workspace) -> Project:
    if workspace.project is None:
        raise ProjectError("Paste a repository link first.")
    return workspace.project


def _opened(project: Project, label: str, *, cloned: bool) -> str:
    for note in project.notices:
        err.print(f"[yellow]{note}[/yellow]")
    nodes, edges, path = _save_graph(project, Path("graph.json"), confirm=False)
    cloned_line = f"Cloned to {project.root}\n" if cloned else ""
    return f"Opened {label}\n{cloned_line}Saved {nodes} symbols and {edges} edges to {path}"


def _session_impact(project: Project, before: str, after: str) -> str:
    try:
        report = project.compare(before, after)
    except ProjectError as exc:
        raise ProjectError(str(exc)) from None
    identity = _load_identity()
    summary = Path.cwd() / "impact.json"
    graph_path = Path.cwd() / "impact-graph.json"
    _store(summary, _summary_json(report, identity), confirm=False)
    _store(graph_path, project.impact_graph_json(report.impact), confirm=False)
    _show_report(report, identity)
    return (
        f"Saved the summary to {summary.resolve()}\n"
        f"Saved the impact graph to {graph_path.resolve()}"
    )


def _save_graph(
    project: Project,
    output: Path,
    *,
    confirm: bool,
) -> tuple[int, int, Path]:
    text = project.graph_json()
    payload = json.loads(text)
    nodes = len(payload["nodes"])
    edges = len(payload["edges"])
    if str(output) == "-":
        sys.stdout.write(text)
        return nodes, edges, output
    if not _store(output, text, confirm=confirm):
        raise ProjectError(f"Left {output} unchanged.")
    return nodes, edges, output.resolve()


def _open_link(url: str, *, stop: bool) -> Project:
    try:
        return Project.open_link(url, token=_load_token())
    except ProjectAuthError:
        if not _interactive():
            _fail(
                "This repository needs a token. Save it in "
                f"{_token_path()} or set CODEGRAPH_GITHUB_TOKEN."
            )
        token = _ask_token()
        if not token:
            message = "No token was saved, so the repository stays closed."
            if stop:
                _fail(message)
            raise ProjectError(message) from None
        try:
            return Project.open_link(url, token=token)
        except ProjectError as exc:
            if stop:
                _fail(str(exc))
            raise
    except ProjectError as exc:
        if stop:
            _fail(str(exc))
        raise


def _open(root: Path | None) -> Project:
    try:
        project = Project.open(root)
    except ProjectError as exc:
        _fail(str(exc))
    for note in project.notices:
        err.print(f"[yellow]{note}[/yellow]")
    return project


def _show_report(report: RevisionReport, identity: Identity | None) -> None:
    who = "GitHub name is not saved yet. Run codegraph config."
    if identity is not None:
        who = f"{identity.username} <{identity.email}>"
    note = "The graph is built from the files on disk."
    if not report.files:
        note = "No files changed."
    console.print(
        Panel(
            f"{who}\n{report.before} → {report.after}\n[dim]{note}[/dim]",
            title="Change",
            border_style="cyan",
        )
    )
    if report.files:
        console.print(_file_table(report.files))
    console.print(_count_table(report.impact))
    if not report.impact.results and not report.impact.changed_ids:
        console.print("No symbol span overlaps this diff. That is not proof the change is safe.")
    for result in report.impact.results:
        console.print(_result_block(result))
    console.print(
        Panel(
            "Uncertain means the path uses a candidate or an unresolved edge. "
            "A symbol that is absent has no known impact in the model. "
            "That is not proof the change is safe.",
            title="How to read this",
            border_style="yellow",
        )
    )


def _file_table(files: tuple[ChangedFile, ...]) -> Table:
    table = Table(title="Files", header_style="bold", expand=False)
    table.add_column("Path")
    table.add_column("Change")
    table.add_column("Lines")
    colors = {"added": "green", "removed": "red", "modified": "yellow"}
    for item in files:
        color = colors.get(item.status, "white")
        table.add_row(item.path, f"[{color}]{item.status}[/{color}]", _line_text(item.ranges))
    return table


def _count_table(report: ImpactReport) -> Table:
    counts = {label: 0 for label in ("direct", "transitive", "uncertain")}
    for result in report.results:
        counts[result.classification] += 1
    table = Table(title="Symbols the change can reach", header_style="bold")
    table.add_column("Direct", style="green")
    table.add_column("Transitive", style="cyan")
    table.add_column("Uncertain", style="yellow")
    table.add_column("Changed")
    table.add_row(
        str(counts["direct"]),
        str(counts["transitive"]),
        str(counts["uncertain"]),
        str(len(report.changed_ids)),
    )
    return table


def _result_block(result: Impact) -> Panel:
    colors = {"direct": "green", "transitive": "cyan", "uncertain": "yellow"}
    color = colors[result.classification]
    lines = [f"[bold]{result.symbol_id}[/bold]"]
    if result.changed_id is not None:
        lines.append(f"reaches {result.changed_id}")
    for hop in result.path:
        target = hop.target_id or hop.evidence.detail or "(no target)"
        lines.append(f"{hop.kind}  {hop.source_id} → {target}")
        evidence = hop.evidence
        lines.append(f"  {evidence.path}:{evidence.line}  {evidence.method}  {evidence.state}")
    title = f"[{color}]{result.classification}[/{color}]"
    return Panel(Group(*lines), title=title, border_style=color)


def _summary_json(report: RevisionReport, identity: Identity | None) -> str:
    counts = {label: 0 for label in ("direct", "transitive", "uncertain")}
    for result in report.impact.results:
        counts[result.classification] += 1
    payload = {
        "github_username": None if identity is None else identity.username,
        "github_email": None if identity is None else identity.email,
        "before": report.before,
        "after": report.after,
        "files": [
            {
                "path": item.path,
                "status": item.status,
                "ranges": [list(span) for span in item.ranges],
            }
            for item in report.files
        ],
        "changed_ids": list(report.impact.changed_ids),
        "counts": counts,
        "results": [_result_payload(result) for result in report.impact.results],
    }
    return json.dumps(payload, indent=2, ensure_ascii=False) + "\n"


def _result_payload(result: Impact) -> dict[str, object]:
    return {
        "symbol_id": result.symbol_id,
        "classification": result.classification,
        "changed_id": result.changed_id,
        "path": [
            {
                "kind": hop.kind,
                "source_id": hop.source_id,
                "target_id": hop.target_id,
                "candidate_ids": list(hop.candidate_ids),
                "evidence": {
                    "path": hop.evidence.path,
                    "line": hop.evidence.line,
                    "method": hop.evidence.method,
                    "state": hop.evidence.state,
                    "detail": hop.evidence.detail,
                },
            }
            for hop in result.path
        ],
    }


def _line_text(ranges: tuple[tuple[int, int], ...]) -> str:
    parts = [str(start) if start == end else f"{start}-{end}" for start, end in ranges]
    return ", ".join(parts)


def _collect_identity(
    username: str | None,
    email: str | None,
    current: Identity | None,
) -> Identity:
    if username is None or email is None:
        if not _interactive():
            _fail("Pass both --username and --email.")
    chosen_name = username if username is not None else _ask_name(current)
    chosen_email = email if email is not None else _ask_email(current)
    if not _acceptable_name(chosen_name) or not _acceptable_email(chosen_email):
        _fail("The username and email need to be usable. The email needs an @ and a domain.")
    return Identity(chosen_name, chosen_email)


def _ask_name(current: Identity | None) -> str:
    while True:
        if current is None:
            value = Prompt.ask("GitHub username").strip()
        else:
            value = Prompt.ask("GitHub username", default=current.username).strip()
        if _acceptable_name(value):
            return value
        console.print("[yellow]Enter a username without spaces.[/yellow]")


def _ask_email(current: Identity | None) -> str:
    while True:
        if current is None:
            value = Prompt.ask("Email").strip()
        else:
            value = Prompt.ask("Email", default=current.email).strip()
        if _acceptable_email(value):
            return value
        console.print("[yellow]Enter an email with an @ and a domain.[/yellow]")


def _acceptable_name(value: str) -> bool:
    return bool(value) and " " not in value


def _acceptable_email(value: str) -> bool:
    local, mark, domain = value.partition("@")
    return bool(mark and local and "." in domain and " " not in value)


def _show_identity(identity: Identity) -> None:
    console.print(
        Panel(
            f"[bold]{identity.username}[/bold] <{identity.email}>\n[dim]{_config_path()}[/dim]",
            title="Saved on this machine",
            border_style="cyan",
        )
    )


def _load_identity() -> Identity | None:
    path = _config_path()
    if not path.is_file():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        username = payload["github_username"]
        email = payload["github_email"]
    except (OSError, json.JSONDecodeError, KeyError, TypeError):
        err.print(f"[yellow]Could not read {path}. Save the name again.[/yellow]")
        return None
    if not isinstance(username, str) or not isinstance(email, str):
        return None
    if not _acceptable_name(username) or not _acceptable_email(email):
        return None
    return Identity(username, email)


def _save_identity(identity: Identity) -> Path:
    path = _config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.parent.chmod(0o700)
    path.write_text(
        json.dumps(
            {"github_username": identity.username, "github_email": identity.email},
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    path.chmod(0o600)
    return path


def _config_path() -> Path:
    configured = os.environ.get("XDG_CONFIG_HOME")
    home = Path(configured) if configured else Path.home() / ".config"
    return home / "codegraph" / "config.json"


def _token_path() -> Path:
    return _config_path().parent / "token"


def _load_token() -> str | None:
    env = os.environ.get("CODEGRAPH_GITHUB_TOKEN", "").strip()
    if env:
        return env
    path = _token_path()
    if not path.is_file():
        return None
    text = path.read_text(encoding="utf-8").strip()
    return text or None


def _ask_token() -> str | None:
    console.print(
        "I cannot see that repository yet.\n"
        "Paste the token value itself. It starts with ghp_ or github_pat_.\n"
        "It will show on this screen while you paste it, then it is saved at\n"
        f"{_token_path()}"
    )
    value = Prompt.ask("GitHub token").strip()
    if not value:
        return None
    _save_token(value)
    return value


def _save_token(value: str) -> Path:
    path = _token_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.parent.chmod(0o700)
    path.write_text(value + "\n", encoding="utf-8")
    path.chmod(0o600)
    return path


def _store(path: Path, text: str, *, confirm: bool) -> bool:
    question = f"{path} already exists. Replace it?"
    if confirm and path.exists() and not Confirm.ask(question, default=False):
        err.print(f"Left {path} unchanged.")
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return True


def _interactive() -> bool:
    return sys.stdin.isatty() and sys.stdout.isatty()


def _fail(message: str) -> NoReturn:
    err.print(Panel(message, title="Could not finish", border_style="red"))
    raise typer.Exit(code=1)


@contextlib.contextmanager
def _working(message: str) -> Iterator[None]:
    if err.is_terminal:
        with err.status(f"[bold cyan]{message}[/bold cyan]"):
            yield
        return
    yield


if __name__ == "__main__":
    main()
