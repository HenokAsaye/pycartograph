from __future__ import annotations

import json
import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, NoReturn

import typer
from rich.console import Console
from rich.panel import Panel
from rich.prompt import Prompt

app = typer.Typer(
    name="codegraph",
    help=(
        "[bold]Read a Python repository and see what a change can reach.[/bold]\n\n"
        "The GitHub name and email stay in the CLI's own file."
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
    """Show the commands when none is given."""

    if ctx.invoked_subcommand is not None:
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
    if " " in value:
        return False
    local, mark, domain = value.partition("@")
    return bool(mark and local and "." in domain)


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


def _interactive() -> bool:
    return sys.stdin.isatty() and sys.stdout.isatty()


def _fail(message: str) -> NoReturn:
    err.print(Panel(message, title="Could not finish", border_style="red"))
    raise typer.Exit(code=1)


if __name__ == "__main__":
    main()
