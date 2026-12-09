"""The GitHub name, email, and token PyCartograph keeps on this machine.

Everything lives under ``$XDG_CONFIG_HOME/pycartograph`` (``~/.config/pycartograph``
by default), outside any repository PyCartograph reads.
"""

from __future__ import annotations

import json
import os
import re
import stat
import tempfile
from dataclasses import dataclass
from pathlib import Path

_GITHUB_NAME = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9]|-(?=[A-Za-z0-9])){0,38}")


@dataclass(frozen=True, slots=True)
class Identity:
    username: str
    email: str


def acceptable_name(value: str) -> bool:
    """Return whether ``value`` has the shape of a GitHub username."""

    return _GITHUB_NAME.fullmatch(value) is not None


def acceptable_email(value: str) -> bool:
    local, mark, domain = value.partition("@")
    return bool(mark and local and "." in domain.strip(".") and not any(c.isspace() for c in value))


def config_path() -> Path:
    configured = os.environ.get("XDG_CONFIG_HOME")
    home = Path(configured) if configured else Path.home() / ".config"
    return home / "pycartograph" / "config.json"


def token_path() -> Path:
    return config_path().parent / "token"


def load_identity() -> Identity | None:
    """Read the saved name and email. A missing or damaged file reads as nothing saved."""

    path = config_path()
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None
    if not isinstance(payload, dict):
        return None
    username = payload.get("github_username")
    email = payload.get("github_email")
    if not isinstance(username, str) or not isinstance(email, str):
        return None
    if not acceptable_name(username) or not acceptable_email(email):
        return None
    return Identity(username, email)


def save_identity(identity: Identity) -> Path:
    path = config_path()
    body = {"github_username": identity.username, "github_email": identity.email}
    write_private(path, json.dumps(body, indent=2) + "\n")
    return path


def load_token() -> str | None:
    """Return the token from ``PYCARTOGRAPH_GITHUB_TOKEN`` or the saved token file."""

    env = os.environ.get("PYCARTOGRAPH_GITHUB_TOKEN", "").strip()
    if env:
        return env
    path = token_path()
    try:
        mode = path.stat().st_mode
        if mode & (stat.S_IRWXG | stat.S_IRWXO):
            path.chmod(0o600)
        text = path.read_text(encoding="utf-8").strip()
    except (OSError, UnicodeDecodeError):
        return None
    return text or None


def save_token(value: str) -> Path:
    path = token_path()
    write_private(path, value.strip() + "\n")
    return path


def write_private(path: Path, text: str) -> None:

    folder = path.parent
    folder.mkdir(parents=True, exist_ok=True)
    folder.chmod(0o700)
    handle, temporary = tempfile.mkstemp(dir=folder, prefix=f".{path.name}.")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            stream.write(text)
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise
