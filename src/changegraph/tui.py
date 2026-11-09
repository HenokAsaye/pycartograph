from __future__ import annotations

from pathlib import Path

from rich.text import Text
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen, Screen
from textual.widgets import (
    Button,
    DataTable,
    Footer,
    Input,
    Label,
    Static,
    TabbedContent,
    TabPane,
    Tree,
)

from changegraph.project import Project, ProjectAuthError, ProjectError, RevisionReport

_GOLD = "#e6b325"
_TEAL = "#14635c"
_INK = "#101010"
_PAPER = "#f4f4f4"

_PALETTE = (
    "#ffe08a",
    "#f0b429",
    "#e07a3d",
    "#2ec4b6",
    "#3ddec8",
    "#7eb6ff",
    "#c792ea",
    "#f48fb1",
)

# Figlet "slant". Shown full-screen when the session starts.
_SPLASH_ART = (
    "   ______          __     ______                 __  \n"
    "  / ____/___  ____/ /__  / ____/________ _____  / /_ \n"
    " / /   / __ \\/ __  / _ \\/ / __/ ___/ __ `/ __ \\/ __ \\\n"
    "/ /___/ /_/ / /_/ /  __/ /_/ / /  / /_/ / /_/ / / / /\n"
    "\\____/\\____/\\__,_/\\___/\\____/_/   \\__,_/ .___/_/ /_/ \n"
    "                                      /_/            "
)


def paint(art: str) -> Text:
    """Color an ASCII title from gold through teal into violet.

    Styles are attached to each character. Markup would treat a ``\\`` in the
    letters as an escape and print the color tags on screen.
    """

    text = Text()
    for row, raw in enumerate(art.splitlines()):
        if row:
            text.append("\n")
        width = max(len(raw), 1)
        for index, char in enumerate(raw):
            if char == " ":
                text.append(char)
                continue
            text.append(char, style=_PALETTE[index * len(_PALETTE) // width])
    return text


def wordmark_text() -> Text:
    text = Text()
    for index, letter in enumerate("CodeGraph"):
        if index:
            text.append(" ")
        text.append(letter, style=f"bold {_PALETTE[index % len(_PALETTE)]}")
    return text


class SplashScreen(Screen[None]):
    """Colored CodeGraph title shown when the session starts."""

    BINDINGS = [
        Binding(key, "stay", show=False, priority=True)
        for key in ("q", "ctrl+q", "f1", "f2", "f3", "f4", "f5", "ctrl+o", "ctrl+g")
    ]

    def __init__(self) -> None:
        super().__init__()
        self._closed = False

    def compose(self) -> ComposeResult:
        with Vertical(id="splash-card"):
            yield Static(paint(_SPLASH_ART), id="banner", markup=False)
            yield Static("[bold #e6b325]CodeGraph[/bold #e6b325]", id="splash-name")
            yield Static(
                "[#2ec4b6]program graphs[/]    [dim]·[/]    [#7eb6ff]change impact[/]",
                id="splash-tag",
            )
            yield Static("[dim]press any key[/dim]", id="splash-hint")

    def on_mount(self) -> None:
        self.set_timer(4.0, self._close)

    def on_key(self) -> None:
        self._close()

    def action_stay(self) -> None:
        self._close()

    def _close(self) -> None:
        if self._closed or not self.is_attached:
            return
        self._closed = True
        self.dismiss()


class TokenScreen(ModalScreen[str | None]):
    """Ask for a GitHub token where the value stays visible so a paste arrives."""

    BINDINGS = [Binding("escape", "cancel", show=False)]

    def compose(self) -> ComposeResult:
        from changegraph.cli import _token_path

        with Vertical(id="dialog"):
            yield Label("This repository needs a token that can read it.")
            yield Label("Paste the value that starts with ghp_ or github_pat_.")
            yield Label(str(_token_path()), id="token-path")
            yield Input(placeholder="ghp_… or github_pat_…", id="token")
            with Horizontal(id="dialog-actions"):
                yield Button("Save", id="save", variant="warning")
                yield Button("Cancel", id="cancel")

    def on_mount(self) -> None:
        self.query_one("#token", Input).focus()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "save":
            self._save()
            return
        self.dismiss(None)

    def on_input_submitted(self, event: Input.Submitted) -> None:
        if event.input.id == "token":
            self._save()

    def action_cancel(self) -> None:
        self.dismiss(None)

    def _save(self) -> None:
        value = self.query_one("#token", Input).value.strip()
        self.dismiss(value or None)


class ConfigScreen(ModalScreen[bool]):
    """Save the GitHub name and email in the CLI's own file."""

    BINDINGS = [Binding("escape", "cancel", show=False)]

    def compose(self) -> ComposeResult:
        with Vertical(id="dialog"):
            yield Label("GitHub name on this machine")
            yield Input(placeholder="username", id="username")
            yield Input(placeholder="email", id="email")
            yield Label("", id="config-error")
            with Horizontal(id="dialog-actions"):
                yield Button("Save", id="save", variant="warning")
                yield Button("Cancel", id="cancel")

    def on_mount(self) -> None:
        from changegraph.cli import _load_identity

        current = _load_identity()
        if current is not None:
            self.query_one("#username", Input).value = current.username
            self.query_one("#email", Input).value = current.email
        self.query_one("#username", Input).focus()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "save":
            self._save()
            return
        self.dismiss(False)

    def action_cancel(self) -> None:
        self.dismiss(False)

    def _save(self) -> None:
        from changegraph.cli import Identity, _acceptable_email, _acceptable_name, _save_identity

        username = self.query_one("#username", Input).value.strip()
        email = self.query_one("#email", Input).value.strip()
        if not _acceptable_name(username) or not _acceptable_email(email):
            self.query_one("#config-error", Label).update(
                "The username needs no spaces. The email needs an @ and a domain."
            )
            return
        path = _save_identity(Identity(username, email))
        self.app.notify(f"Saved to {path}", title="Config")
        self.dismiss(True)


class HelpScreen(ModalScreen[None]):
    BINDINGS = [Binding("escape", "close", show=False)]

    def compose(self) -> ComposeResult:
        with Vertical(id="dialog"):
            yield Label("CodeGraph", id="help-title")
            yield Static(
                "Paste a repository link in Open, then press Run.\n"
                "The catalog lists files. Select one to see its symbols.\n"
                "Select a symbol to see the edges that leave it.\n"
                "Impact asks you to choose Branches or Pull request.\n"
                "A pull request is compared with the branch it was opened against.\n"
                "\n"
                "q     leave\n"
                "f1    this help\n"
                "^o    focus the repository link\n"
                "^g    show the graph and write graph.json\n"
                "f3    run impact\n"
                "f4    save your GitHub name and email\n"
                "f5    run the open tab, or impact when that tab is active\n"
                "The Graph button does the same thing as ^g.\n"
                "\n"
                "An uncertain row uses a candidate or an unresolved edge.\n"
                "A symbol that is absent has no known impact in the model.\n"
                "That is not proof the change is safe.",
                id="help-body",
            )
            yield Button("Close", id="close")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "close":
            self.dismiss()

    def action_close(self) -> None:
        self.dismiss()


class CodeGraphApp(App[None]):
    """Catalog on the left, workspace above, results below, shortcuts along the bottom."""

    TITLE = "CodeGraph"
    ENABLE_COMMAND_PALETTE = False
    BINDINGS = [
        Binding("q", "quit", "Quit", key_display="q"),
        Binding("ctrl+q", "quit", "Quit", show=False),
        Binding("f1", "help", "Help", key_display="f1"),
        Binding("ctrl+o", "focus_open", "Open", key_display="^o"),
        Binding("ctrl+g", "save_graph", "Graph", key_display="^g", priority=True),
        Binding("f2", "save_graph", show=False, priority=True),
        Binding("f3", "impact", "Impact", key_display="f3", priority=True),
        Binding("f4", "config", "Config", key_display="f4"),
        Binding("f5", "run", "Run", key_display="f5"),
    ]
    CSS = f"""
    Screen {{
        background: #0c0c0c;
    }}
    #body {{
        height: 1fr;
        background: #0c0c0c;
    }}
    #catalog {{
        width: 28;
        background: {_INK};
        color: #f0d78c;
        border: solid {_GOLD};
        border-title-color: {_GOLD};
        border-title-style: bold;
    }}
    #catalog > .tree--guides {{
        color: {_GOLD};
    }}
    #catalog > .tree--cursor {{
        background: {_TEAL};
        color: #eafff8;
    }}
    #main {{
        width: 1fr;
    }}
    #workspace, #results {{
        height: 1fr;
        background: {_INK};
        border: solid {_GOLD};
        border-title-color: {_GOLD};
        border-title-style: bold;
    }}
    #editor {{
        height: 1fr;
        padding: 1 2;
    }}
    .branch-label {{
        height: 1;
        color: {_GOLD};
        padding: 0 1;
    }}
    #impact-choice {{
        height: 3;
    }}
    #choose-branches, #choose-pull {{
        width: 1fr;
        margin: 0 1;
    }}
    #choose-branches.-chosen, #choose-pull.-chosen {{
        background: {_GOLD};
        color: #1a1200;
        text-style: bold;
    }}
    #status {{
        height: 1;
        color: #f0d78c;
        padding: 0 1;
    }}
    #results-bar {{
        height: 1;
        background: #161616;
    }}
    #results-title {{
        width: 1fr;
        height: 1;
        color: {_PAPER};
        padding: 0 1;
    }}
    #graph, #run {{
        width: 14;
        min-width: 14;
        height: 1;
        min-height: 1;
        margin: 0 1 0 0;
        padding: 0 1;
        border: none;
        background: {_GOLD};
        color: #1a1200;
        text-style: bold;
    }}
    #graph:hover, #run:hover {{
        background: #ffd15a;
    }}
    #table {{
        height: 1fr;
        background: {_INK};
    }}
    #table > .datatable--header {{
        color: {_GOLD};
        background: #161616;
        text-style: bold;
    }}
    #table > .datatable--cursor {{
        background: {_TEAL};
        color: #eafff8;
    }}
    #table > .datatable--even-row {{
        background: #161616;
    }}
    Tab {{
        color: #9a9a9a;
    }}
    Tab.-active {{
        color: {_GOLD};
        text-style: bold;
    }}
    Input {{
        background: #161616;
        color: {_PAPER};
        border: solid {_GOLD};
    }}
    Input:focus {{
        border: solid #2ec4b6;
    }}
    Footer {{
        background: #0c0c0c;
    }}
    FooterKey {{
        background: #0c0c0c;
    }}
    FooterKey .footer-key--key {{
        color: #1a1200;
        background: {_GOLD};
        text-style: bold;
    }}
    FooterKey .footer-key--description {{
        color: #f0e6c8;
        background: #0c0c0c;
    }}
    SplashScreen {{
        align: center middle;
        background: #0c0c0c;
    }}
    #splash-card {{
        width: 64;
        height: auto;
        padding: 1 2;
        background: {_INK};
        border: thick {_GOLD};
        border-title-color: {_GOLD};
    }}
    #banner {{
        width: 100%;
        height: auto;
    }}
    #splash-name, #splash-tag, #splash-hint {{
        width: 100%;
        height: 1;
        text-align: center;
    }}
    TokenScreen, ConfigScreen, HelpScreen {{
        align: center middle;
    }}
    #dialog {{
        width: 68;
        height: auto;
        padding: 1 2;
        background: {_INK};
        border: solid {_GOLD};
    }}
    #dialog-actions {{
        height: 3;
    }}
    #help-title {{
        color: {_GOLD};
        text-style: bold;
    }}
    #config-error {{
        color: #e07a3d;
        height: 1;
    }}
    #token-path {{
        color: #9a9a9a;
    }}
    """

    def __init__(self) -> None:
        super().__init__()
        self.project: Project | None = None
        self._ticket = 0
        self._impact_mode = ""

    def compose(self) -> ComposeResult:
        with Horizontal(id="body"):
            yield Tree[tuple[str, str] | None]("repository", id="catalog")
            with Vertical(id="main"):
                with Vertical(id="workspace"):
                    with TabbedContent(id="tabs"):
                        with TabPane("Open", id="open"):
                            yield Input(
                                placeholder="https://github.com/owner/name",
                                id="link",
                            )
                            yield Static(welcome_text(), id="editor", markup=False)
                        with TabPane("Impact", id="impact"):
                            with Horizontal(id="impact-choice"):
                                yield Button("Branches", id="choose-branches")
                                yield Button("Pull request", id="choose-pull")
                            with Vertical(id="branch-form"):
                                yield Label("Base branch", classes="branch-label")
                                yield Input(placeholder="main", id="base-branch")
                                yield Label("New branch", classes="branch-label")
                                yield Input(placeholder="impact", id="new-branch")
                            with Vertical(id="pull-form"):
                                yield Label("Pull request link", classes="branch-label")
                                yield Input(
                                    placeholder="https://github.com/owner/name/pull/18",
                                    id="pull-link",
                                )
                            yield Static(id="impact-note")
                    yield Label("", id="status")
                with Vertical(id="results"):
                    with Horizontal(id="results-bar"):
                        yield Label("Results (0 records)", id="results-title")
                        yield Button("Graph", id="graph")
                        yield Button("Run", id="run")
                    yield DataTable(id="table", cursor_type="row", zebra_stripes=True)
        yield Footer()

    def on_mount(self) -> None:
        catalog = self.query_one("#catalog", Tree)
        catalog.border_title = "Repository"
        catalog.root.expand()
        catalog.show_root = True
        self.query_one("#workspace").border_title = "Workspace"
        self.query_one("#results").border_title = "Results"
        self._set_table(("Item", "Count"), [])
        self._status(self._who())
        self._choose_impact("")
        self.push_screen(SplashScreen())

    def on_tree_node_selected(self, event: Tree.NodeSelected[tuple[str, str] | None]) -> None:
        data = event.node.data
        if self.project is None or not isinstance(data, tuple):
            return
        kind, value = data
        if kind == "file":
            self._show_file(value)
            return
        if kind == "symbol":
            self._show_symbol(value)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "choose-branches":
            self._choose_impact("branches")
        elif event.button.id == "choose-pull":
            self._choose_impact("pull")
        elif event.button.id == "graph":
            self.action_save_graph()
        elif event.button.id == "run":
            self.action_run()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        if event.input.id == "link":
            self.action_open()
        elif event.input.id in {"base-branch", "new-branch", "pull-link"}:
            self.action_impact()

    def action_help(self) -> None:
        self.push_screen(HelpScreen())

    def action_focus_open(self) -> None:
        self.query_one(TabbedContent).active = "open"
        self.query_one("#link", Input).focus()

    def action_config(self) -> None:
        self.push_screen(ConfigScreen())

    def action_run(self) -> None:
        if self.query_one(TabbedContent).active == "impact":
            self.action_impact()
            return
        self.action_open()

    def action_open(self) -> None:
        text = self.query_one("#link", Input).value.strip()
        if not text:
            self._status("Paste a repository link, such as https://github.com/owner/name")
            self.action_focus_open()
            return
        self.open_location(text)

    def action_save_graph(self) -> None:
        if self.project is None:
            self._status("Open a repository first.")
            return
        nodes, edges, path = self._write_graph(self.project)
        self._show_whole_graph(self.project)
        detail = wordmark_text()
        detail.append(f"\n{nodes} symbols, {edges} edges\n{path}")
        self.query_one("#editor", Static).update(detail)
        self._status(f"Graph saved to {path}  ·  {nodes} symbols, {edges} edges")
        self.notify(f"Saved to {path}", title="Graph")

    def action_impact(self) -> None:
        if self.project is None:
            self._status("Open a repository first.")
            return
        self.query_one(TabbedContent).active = "impact"
        if self._impact_mode == "pull":
            spec = self.query_one("#pull-link", Input).value.strip()
            if not spec:
                self._status(
                    "Paste a pull request link, such as https://github.com/owner/name/pull/18"
                )
                self.query_one("#pull-link", Input).focus()
                return
        elif self._impact_mode == "branches":
            base = self.query_one("#base-branch", Input).value.strip()
            new = self.query_one("#new-branch", Input).value.strip()
            if not base or not new:
                self._status("Enter the base branch and the new branch, such as main and impact.")
                empty = "#new-branch" if base else "#base-branch"
                self.query_one(empty, Input).focus()
                return
            spec = f"{base} {new}"
        else:
            self._status("Choose Branches or Pull request.")
            return
        self._start_impact(spec, None)

    def _choose_impact(self, mode: str) -> None:
        self._impact_mode = mode
        self.query_one("#branch-form").display = mode == "branches"
        self.query_one("#pull-form").display = mode == "pull"
        self.query_one("#choose-branches").set_class(mode == "branches", "-chosen")
        self.query_one("#choose-pull").set_class(mode == "pull", "-chosen")
        note = (
            "Choose Branches or Pull request.\n"
            "Uncertain means a candidate or an unresolved edge.\n"
            "A missing symbol is not proof the change is safe."
        )
        if mode == "branches":
            note = (
                "Base is the branch you compare against. New is the branch with the change.\n"
                "A name such as main is enough. A link such as "
                "https://github.com/owner/name/tree/main is also enough.\n"
                "Uncertain means a candidate or an unresolved edge.\n"
                "A missing symbol is not proof the change is safe."
            )
            self.query_one("#base-branch", Input).focus()
        elif mode == "pull":
            note = (
                "The pull request is compared with the branch it was opened against.\n"
                "That base branch comes from the pull request. You do not type it.\n"
                "Uncertain means a candidate or an unresolved edge.\n"
                "A missing symbol is not proof the change is safe."
            )
            self.query_one("#pull-link", Input).focus()
        self.query_one("#impact-note", Static).update(note)

    def open_location(self, text: str, token: str | None = None) -> None:
        ticket = self._next_ticket()
        self._status("Opening the repository")
        self.run_worker(
            lambda: self._open_worker(text, token, ticket),
            thread=True,
            exclusive=True,
            group="work",
            exit_on_error=False,
        )

    def _open_worker(self, text: str, token: str | None, ticket: int) -> None:
        from changegraph.cli import _load_token

        location = Path(text).expanduser()
        try:
            if location.exists():
                project = Project.open(location)
                cloned = False
            else:
                chosen = token if token is not None else _load_token()
                project = Project.open_link(text, token=chosen)
                cloned = True
        except ProjectAuthError as exc:
            if token is not None:
                self.call_from_thread(self._fail, ticket, f"That token was not accepted. {exc}")
                return
            self.call_from_thread(
                self._ask_for_token,
                ticket,
                lambda saved: self.open_location(text, saved),
            )
            return
        except ProjectError as exc:
            self.call_from_thread(self._fail, ticket, str(exc))
            return
        self.call_from_thread(self._show_project, ticket, project, cloned)

    def _start_impact(self, spec: str, token: str | None) -> None:
        if self.project is None:
            self._status("Open a repository first.")
            return
        project = self.project
        ticket = self._next_ticket()
        self._status(f"Comparing {spec}")
        self.run_worker(
            lambda: self._impact_worker(project, spec, token, ticket),
            thread=True,
            exclusive=True,
            group="work",
            exit_on_error=False,
        )

    def _impact_worker(
        self,
        project: Project,
        spec: str,
        token: str | None,
        ticket: int,
    ) -> None:
        from changegraph.cli import _load_identity, _load_token, _store, _summary_json

        try:
            chosen = token if token is not None else _load_token()
            report = project.compare_request(spec, token=chosen)
        except ProjectAuthError as exc:
            if token is not None:
                self.call_from_thread(self._fail, ticket, f"That token was not accepted. {exc}")
                return
            self.call_from_thread(
                self._ask_for_token,
                ticket,
                lambda saved: self._start_impact(spec, saved),
            )
            return
        except ProjectError as exc:
            self.call_from_thread(self._fail, ticket, str(exc))
            return
        summary = Path.cwd() / "impact.json"
        graph_path = Path.cwd() / "impact-graph.json"
        _store(summary, _summary_json(report, _load_identity()), confirm=False)
        _store(graph_path, project.impact_graph_json(report.impact), confirm=False)
        self.call_from_thread(self._show_impact, ticket, report, summary, graph_path)

    def _show_project(self, ticket: int, project: Project, cloned: bool) -> None:
        if ticket != self._ticket:
            return
        self.project = project
        nodes, edges, path = self._write_graph(project)
        self._fill_catalog(project)
        self._show_stats(project)
        editor = self.query_one("#editor", Static)
        detail = wordmark_text()
        detail.append("\n")
        if cloned:
            detail.append(f"Cloned to {project.root}\n")
        detail.append(f"Opened {project.label}\n{nodes} symbols, {edges} edges\n{path}")
        editor.update(detail)
        self._status(f"{project.label}  ·  {nodes} symbols, {edges} edges")
        for note in project.notices[:3]:
            self.notify(note, title="Notice", severity="warning")
        self.query_one("#catalog", Tree).focus()

    def _show_impact(
        self,
        ticket: int,
        report: RevisionReport,
        summary: Path,
        graph_path: Path,
    ) -> None:
        if ticket != self._ticket:
            return
        rows: list[tuple[Text | str, str, str, str]] = []
        for item in report.files:
            color = {"added": "green", "removed": "red", "modified": "yellow"}.get(
                item.status, "white"
            )
            spans = ", ".join(
                str(start) if start == end else f"{start}-{end}" for start, end in item.ranges
            )
            rows.append((Text(item.status, style=color), item.path, "", spans))
        colors = {"direct": "green", "transitive": "cyan", "uncertain": "yellow"}
        for result in report.impact.results:
            reaches = result.changed_id or ""
            detail = ""
            if result.path:
                hop = result.path[0]
                target = hop.target_id or hop.evidence.detail or "(no target)"
                detail = f"{hop.kind} → {target}"
            rows.append(
                (
                    Text(result.classification, style=colors[result.classification]),
                    result.symbol_id,
                    reaches,
                    detail,
                )
            )
        self._set_table(("Class", "Symbol", "Reaches", "Detail"), rows)
        detail = wordmark_text()
        detail.append(f"\n{report.before} → {report.after}\n")
        detail.append(f"Summary {summary}\nImpact graph {graph_path}")
        self.query_one("#editor", Static).update(detail)
        self._status(
            f"{len(report.files)} files  ·  {len(report.impact.results)} impact rows  ·  "
            "an absent symbol is not proof the change is safe"
        )

    def _fill_catalog(self, project: Project) -> None:
        tree = self.query_one("#catalog", Tree)
        tree.clear()
        tree.root.set_label(project.label)
        files: dict[str, list[object]] = {}
        for node in project.graph().nodes:
            files.setdefault(node.path, []).append(node)
        for path in sorted(files):
            branch = tree.root.add(path, data=("file", path))
            symbols = [node for node in files[path] if node.kind != "module"]
            symbols.sort(key=lambda node: (node.start_line, node.start_col, node.name))
            for symbol in symbols:
                branch.add_leaf(f"{symbol.kind}  {symbol.name}", data=("symbol", symbol.id))
            branch.expand()
        tree.root.expand()

    def _show_stats(self, project: Project) -> None:
        stats = project.graph().stats()
        rows: list[tuple[str, str]] = [
            ("symbols", str(stats.node_count)),
            ("edges", str(stats.edge_count)),
        ]
        rows.extend((name, str(count)) for name, count in stats.nodes_by_kind)
        rows.extend((name, str(count)) for name, count in stats.edges_by_kind)
        rows.extend((name, str(count)) for name, count in stats.edges_by_state)
        self._set_table(("Item", "Count"), rows)

    def _show_file(self, path: str) -> None:
        if self.project is None:
            return
        rows = []
        for node in self.project.graph().nodes:
            if node.path != path:
                continue
            rows.append(
                (
                    node.kind,
                    node.name,
                    f"{node.start_line}-{node.end_line}",
                    node.id,
                )
            )
        rows.sort(key=lambda item: item[2])
        self._set_table(("Kind", "Name", "Lines", "Id"), rows)
        detail = wordmark_text()
        detail.append(f"\n{path}")
        self.query_one("#editor", Static).update(detail)

    def _show_symbol(self, symbol_id: str) -> None:
        if self.project is None:
            return
        graph = self.project.graph()
        node = graph.node(symbol_id)
        rows = []
        for edge in graph.edges_from(symbol_id):
            target = edge.target_id or edge.evidence.detail or "(no target)"
            rows.append(
                (
                    edge.kind,
                    target,
                    edge.evidence.state,
                    str(edge.evidence.line),
                    edge.evidence.method,
                )
            )
        self._set_table(("Kind", "Target", "State", "Line", "Method"), rows)
        if node is None:
            return
        detail = wordmark_text()
        detail.append("\n")
        detail.append(node.qualified_name + "\n", style=f"bold {_GOLD}")
        detail.append(
            f"{node.kind}  {node.path}:{node.start_line}-{node.end_line}\n",
            style="#2ec4b6",
        )
        detail.append(node.id, style="dim")
        self.query_one("#editor", Static).update(detail)

    def _write_graph(self, project: Project) -> tuple[int, int, Path]:
        from changegraph.cli import _save_graph

        return _save_graph(project, Path("graph.json"), confirm=False)

    def _set_table(self, columns: tuple[str, ...], rows: list[tuple[object, ...]]) -> None:
        table = self.query_one("#table", DataTable)
        table.clear(columns=True)
        for name in columns:
            table.add_column(name, key=name)
        for row in rows:
            table.add_row(*row)
        title = self.query_one("#results-title", Label)
        noun = "record" if len(rows) == 1 else "records"
        title.update(f"Results ({len(rows)} {noun})")

    def _show_whole_graph(self, project: Project) -> None:
        rows = []
        for edge in project.graph().edges:
            target = edge.target_id or edge.evidence.detail or "(no target)"
            rows.append(
                (
                    edge.kind,
                    edge.source_id,
                    target,
                    edge.evidence.state,
                    str(edge.evidence.line),
                )
            )
        self._set_table(("Kind", "Source", "Target", "State", "Line"), rows)

    def _ask_for_token(self, ticket: int, resume: object) -> None:
        if ticket != self._ticket:
            return

        def after(token: str | None) -> None:
            if ticket != self._ticket:
                return
            if not token:
                self._status("No token was saved, so the repository stays closed.")
                return
            from changegraph.cli import _save_token

            _save_token(token)
            if callable(resume):
                resume(token)

        self.push_screen(TokenScreen(), after)

    def _fail(self, ticket: int, message: str) -> None:
        if ticket != self._ticket:
            return
        self._status(message)
        self.notify(message, title="Could not finish", severity="error", timeout=8)

    def _next_ticket(self) -> int:
        self._ticket += 1
        return self._ticket

    def _status(self, message: str) -> None:
        self.query_one("#status", Label).update(Text(message, style="#f0d78c"))

    def _who(self) -> str:
        from changegraph.cli import _load_identity

        identity = _load_identity()
        who = "name not saved yet" if identity is None else identity.username
        return f"{who}  ·  {Path.cwd()}"


def welcome_text() -> Text:
    text = wordmark_text()
    text.append("\n\nPaste a repository link above, then press Run.", style="dim")
    return text


def run_session() -> None:
    CodeGraphApp().run()
