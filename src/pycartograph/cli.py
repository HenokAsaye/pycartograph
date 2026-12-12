from __future__ import annotations

import contextlib
import sys
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Annotated, NoReturn, TypeVar

import typer
from rich.console import Console, Group
from rich.panel import Panel
from rich.prompt import Prompt
from rich.status import Status
from rich.table import Table

from pycartograph import __version__
from pycartograph.analysis import Impact, ImpactReport
from pycartograph.project import (
    ChangedFile,
    Project,
    ProjectAuthError,
    ProjectError,
    PullRequest,
    RevisionReport,
    pull_request_identity,
)
from pycartograph.reports import summary_json, write_output
from pycartograph.settings import (
    Identity,
    acceptable_email,
    acceptable_name,
    config_path,
    load_identity,
    load_token,
    save_identity,
    save_token,
    token_path,
)
from pycartograph.view.server import Viewer

_T = TypeVar("_T")

app = typer.Typer(
    name="pycartograph",
    help=(
        "[bold]Read a Python repository and see what a change can reach.[/bold]\n\n"
        "Run it with no command and paste a repository link. "
        "pycartograph view draws a graph JSON file in a local page. "
        "The GitHub name, email, and token stay on this machine."
    ),
    rich_markup_mode="rich",
    invoke_without_command=True,
    no_args_is_help=False,
    context_settings={"help_option_names": ["-h", "--help"]},
)
console = Console(highlight=False)
err = Console(stderr=True, highlight=False)


def main() -> None:
    app()


def _print_version(value: bool) -> None:
    if value:
        console.print(__version__)
        raise typer.Exit()


@app.callback(invoke_without_command=True)
def _start(
    ctx: typer.Context,
    version: Annotated[
        bool,
        typer.Option(
            "--version",
            "-V",
            help="Print the installed version and exit.",
            is_eager=True,
            callback=_print_version,
        ),
    ] = False,
) -> None:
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

    current = load_identity()
    if username is None and email is None and current is not None and not _interactive():
        _show_identity(current)
        return
    if username is None and email is None and current is None and not _interactive():
        _fail(
            "No saved name. Pass --username and --email, or run this in a terminal. "
            f"File: {config_path()}"
        )
    saved = _collect_identity(username, email, current)
    path = save_identity(saved)
    console.print(
        Panel(
            f"[bold]{saved.username}[/bold] <{saved.email}>\n[dim]{path}[/dim]",
            title="Saved on this machine",
            border_style="green",
        )
    )


@app.command()
def pulls(
    repository: Annotated[
        bool,
        typer.Option("--repository", help="List open pull requests in this repository."),
    ] = False,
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
    """List open pull requests for the saved GitHub username."""

    if url and root is not None:
        _fail("Pass a repository link or a local folder, not both.")
    with _working("Listing pull requests") as activity:
        if repository:
            project = _open_project(root, url, activity)
            activity.step("Asking GitHub for the open pull requests")
            found = _with_token(
                lambda token: project.repository_pull_requests(token=token),
                activity,
            )
        else:
            identity = load_identity()
            if identity is None:
                _fail(f"Save a GitHub username with pycartograph config. File: {config_path()}")
            activity.step(f"Asking GitHub for pull requests by {identity.username}")
            found = _with_token(
                lambda token: Project.authored_pull_requests(identity.username, token=token),
                activity,
            )
    _show_pulls(found)


def _show_pulls(found: tuple[PullRequest, ...]) -> None:
    if not found:
        console.print("No open pull requests.")
        return
    table = Table(title="Pull requests", header_style="bold")
    table.add_column("Number", justify="right")
    table.add_column("Repository")
    table.add_column("Title")
    table.add_column("Link")
    for item in found:
        table.add_row(str(item.number), item.repository, item.title, item.url)
    console.print(table)


def _pull_repository_url(spec: str) -> str:
    identity = pull_request_identity(spec)
    if identity is None:
        _fail("Enter a pull request link, such as https://github.com/owner/name/pull/18.")
    owner, repo, _number = identity
    return f"https://github.com/{owner}/{repo}"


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
    _write_whole_graph(Path("graph.json") if output is None else output, root, url=url)


@app.command()
def view(
    graph: Annotated[
        Path | None,
        typer.Argument(help="Version 1 graph JSON to draw. You can also open a file in the page."),
    ] = None,
    port: Annotated[
        int,
        typer.Option("--port", help="Port on this machine. The default asks for a free one."),
    ] = 0,
    root: Annotated[
        Path | None,
        typer.Option(
            "--root",
            help="Repository folder to read source text from. Only files under it are "
            "served. The default is the current directory; pass --no-source to serve none.",
        ),
    ] = None,
    no_source: Annotated[
        bool,
        typer.Option("--no-source", help="Do not serve any source text, only the graph."),
    ] = False,
    last: Annotated[
        bool,
        typer.Option("--last", help="Open the most recently scanned repository graph."),
    ] = False,
) -> None:
    """Open the local page that draws a version 1 graph JSON file."""

    if last:
        from pycartograph import history

        entry = history.most_recent()
        if entry is None:
            _fail("No scan history yet. Run pycartograph graph in a repository first.")
        if not entry.graph.is_file():
            _fail(f"The saved graph for {entry.name} is gone: {entry.graph}. Re-scan it.")
        graph = entry.graph
        if not no_source and root is None and entry.root.is_dir():
            root = entry.root
    if graph is not None and not graph.is_file():
        _fail(f"No graph file at {graph}.")
    if no_source:
        root = None
    elif root is None:
        root = Path.cwd()
    if root is not None and not root.is_dir():
        _fail(f"No folder at {root}.")
    viewer = Viewer(graph, port=port, root=root)
    console.print(f"Drawing at {viewer.url}")
    if viewer.root is not None:
        console.print(f"Serving source text from {viewer.root}")
    try:
        viewer.serve()
    except KeyboardInterrupt:
        console.print("\nBye.")


@app.command("history")
def history_list() -> None:
    """List the repositories this machine has scanned before."""

    from pycartograph import history

    entries = history.load()
    if not entries:
        console.print(
            "No scan history yet. Run [bold]pycartograph graph[/bold] in a repository, "
            "then reopen it later with [bold]pycartograph view --last[/bold]."
        )
        return
    table = Table(show_header=True, header_style="bold cyan")
    table.add_column("#", justify="right")
    table.add_column("Name")
    table.add_column("Scanned")
    table.add_column("Symbols", justify="right")
    table.add_column("Status")
    for number, entry in enumerate(entries, start=1):
        if not entry.graph.is_file():
            status = "[red]graph file missing[/red]"
        elif history.is_stale(entry):
            status = "[yellow]may be outdated[/yellow]"
        else:
            status = "[green]fresh[/green]"
        table.add_row(str(number), entry.name, entry.scanned_at[:10], str(entry.node_count), status)
    console.print(table)
    console.print("[dim]Reopen the most recent with pycartograph view --last.[/dim]")


@app.command("impact")
def impact_report(
    before: Annotated[
        str | None,
        typer.Argument(
            help="Earlier revision, such as [bold]HEAD~1[/bold], or a pull request link."
        ),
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
    pull = before if before is not None and pull_request_identity(before) is not None else None
    if pull is not None and after is not None:
        _fail("A pull request link already names both sides. Pass the link alone.")
    if pull is None and (before is None or after is None):
        if not _interactive():
            _fail("Pass the earlier revision and the later revision.")
        before, after = _ask_revisions(before, after)
    _run_impact(
        before or "",
        after or "",
        root=root,
        as_json=as_json,
        output=output,
        graph_output=Path("impact-graph.json") if graph_output is None else graph_output,
        full_graph=full_graph,
        url=url,
        pull=pull,
    )


def _session() -> None:
    from pycartograph.tui import run_session

    run_session()


def _ask_revisions(before: str | None, after: str | None) -> tuple[str, str]:
    earlier = before or Prompt.ask("Earlier revision", default="HEAD~1")
    later = after or Prompt.ask("Later revision", default="HEAD")
    return earlier.strip(), later.strip()


def _write_whole_graph(output: Path, root: Path | None, *, url: str | None) -> None:
    with _working("Reading the repository") as activity:
        project = _open_project(root, url, activity)
        activity.step(f"Writing {output}")
        nodes, edges, saved = _save_graph(project, output)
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
    if url is None:
        from pycartograph import history

        history.record(project.root, saved, nodes, edges)


def _run_impact(
    before: str,
    after: str,
    *,
    root: Path | None,
    as_json: bool,
    output: Path | None,
    graph_output: Path,
    full_graph: Path | None,
    url: str | None = None,
    pull: str | None = None,
) -> None:
    with _working("Comparing the revisions") as activity:
        if pull is not None and url is None and root is None:
            project = _open_project(None, _pull_repository_url(pull), activity)
        else:
            project = _open_project(root, url, activity)
        if pull is not None:
            report = _with_token(
                lambda token: project.impact_pull_request(
                    pull, token=token, progress=activity.step
                ),
                activity,
            )
        else:
            try:
                report = project.compare(before, after, progress=activity.step)
            except ProjectError as exc:
                _fail(str(exc))
        activity.step("Writing the impact graph JSON")
        body = summary_json(report)
        written: list[tuple[str, Path]] = []
        if output is not None:
            written.append(("Summary JSON", _write(output, body)))
        written.append(("Impact graph", _write(graph_output, project.impact_graph_json(report))))
        if full_graph is not None:
            whole = project.revision_graph_json(report)
            written.append(("Repository graph", _write(full_graph, whole)))
    if as_json:
        sys.stdout.write(body)
    else:
        _show_report(report, load_identity())
    for label, place in written:
        err.print(f"[green]{label}[/green] {place}")


def _save_graph(project: Project, output: Path) -> tuple[int, int, Path]:
    graph = project.graph()
    text = project.graph_json()
    if str(output) == "-":
        sys.stdout.write(text)
        return len(graph.nodes), len(graph.edges), output
    return len(graph.nodes), len(graph.edges), _write(output, text)


def _write(path: Path, text: str) -> Path:
    try:
        return write_output(path, text)
    except OSError as exc:
        _fail(f"Could not write {path}: {exc.strerror or exc}")


def _open_project(root: Path | None, url: str | None, activity: _Activity) -> Project:
    if url:
        link = url
        project = _with_token(
            lambda token: Project.open_link(link, token=token, progress=activity.step),
            activity,
        )
    else:
        try:
            project = Project.open(root, progress=activity.step)
        except ProjectError as exc:
            _fail(str(exc))
    for note in project.notices:
        err.print(f"[yellow]{note}[/yellow]")
    return project


def _with_token(action: Callable[[str | None], _T], activity: _Activity) -> _T:
    """Run ``action`` with the saved token. When GitHub refuses, ask once and try again.

    A pasted token is saved only after GitHub accepts it.
    """

    try:
        return action(load_token())
    except ProjectAuthError as exc:
        if not _interactive():
            _fail(f"{exc}\nSave a token in {token_path()} or set PYCARTOGRAPH_GITHUB_TOKEN.")
        with activity.paused():
            token = _ask_token()
        if not token:
            _fail("No token was given, so GitHub was not asked again.")
        try:
            result = action(token)
        except ProjectError as retry:
            _fail(str(retry))
        err.print(f"[green]Saved the token[/green] {save_token(token)}")
        return result
    except ProjectError as exc:
        _fail(str(exc))


def _show_report(report: RevisionReport, identity: Identity | None) -> None:
    who = "GitHub name is not saved yet. Run pycartograph config."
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
    if not acceptable_name(chosen_name) or not acceptable_email(chosen_email):
        _fail(
            "The username needs to be a GitHub username: letters, digits, and single dashes. "
            "The email needs an @ and a domain."
        )
    return Identity(chosen_name, chosen_email)


def _ask_name(current: Identity | None) -> str:
    while True:
        if current is None:
            value = Prompt.ask("GitHub username").strip()
        else:
            value = Prompt.ask("GitHub username", default=current.username).strip()
        if acceptable_name(value):
            return value
        console.print(
            "[yellow]Enter a GitHub username: letters, digits, and single dashes.[/yellow]"
        )


def _ask_email(current: Identity | None) -> str:
    while True:
        if current is None:
            value = Prompt.ask("Email").strip()
        else:
            value = Prompt.ask("Email", default=current.email).strip()
        if acceptable_email(value):
            return value
        console.print("[yellow]Enter an email with an @ and a domain.[/yellow]")


def _show_identity(identity: Identity) -> None:
    console.print(
        Panel(
            f"[bold]{identity.username}[/bold] <{identity.email}>\n[dim]{config_path()}[/dim]",
            title="Saved on this machine",
            border_style="cyan",
        )
    )


def _ask_token() -> str | None:
    console.print(
        "GitHub needs a token to read this.\n"
        "Paste the token value itself. It starts with ghp_ or github_pat_.\n"
        "It will show on this screen while you paste it. Once GitHub accepts it,\n"
        f"it is saved at {token_path()}"
    )
    value = Prompt.ask("GitHub token").strip()
    return value or None


def _interactive() -> bool:
    return sys.stdin.isatty() and sys.stdout.isatty()


def _fail(message: str) -> NoReturn:
    err.print(Panel(message, title="Could not finish", border_style="red"))
    raise typer.Exit(code=1)


class _Activity:
    """The spinner line on stderr while a long task runs."""

    def __init__(self, status: Status | None) -> None:
        self._status = status

    def step(self, message: str) -> None:
        """Show which stage the task has reached."""

        if self._status is not None:
            self._status.update(f"[bold cyan]{message}…[/bold cyan]")

    @contextlib.contextmanager
    def paused(self) -> Iterator[None]:
        """Hide the spinner while the user types an answer."""

        if self._status is None:
            yield
            return
        self._status.stop()
        try:
            yield
        finally:
            self._status.start()


@contextlib.contextmanager
def _working(message: str) -> Iterator[_Activity]:
    if not err.is_terminal:
        yield _Activity(None)
        return
    with err.status(f"[bold cyan]{message}…[/bold cyan]") as status:
        yield _Activity(status)


if __name__ == "__main__":
    main()
