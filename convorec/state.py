"""Thin active-recording index at ``~/.local/state/convorec/current.json``.

This is a disposable pointer to the active session ``{pid, session_dir}``; the
session's ``session.json`` plus pid-liveness is the authority on any conflict.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Mapping

STATE_FILE = "current.json"


def state_path(env: Mapping[str, str] | None = None) -> Path:
    """Resolve the state-file path, honoring ``XDG_STATE_HOME``."""
    if env is None:
        env = os.environ
    base = env.get("XDG_STATE_HOME")
    root = Path(base) if base else Path.home() / ".local" / "state"
    return root / "convorec" / STATE_FILE


def write_state(*, pids: list[int], session_dir: str, path: Path | None = None) -> None:
    """Record the active recording's capture pids and session directory."""
    if path is None:
        path = state_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"pids": pids, "session_dir": session_dir}) + "\n")


def read_state(path: Path | None = None) -> dict | None:
    """Read the state file, returning ``None`` when no recording is indexed."""
    if path is None:
        path = state_path()
    if not path.exists():
        return None
    return json.loads(path.read_text())


def clear_state(path: Path | None = None) -> None:
    """Remove the state file; a no-op when it is already absent."""
    if path is None:
        path = state_path()
    path.unlink(missing_ok=True)


def is_alive(pid: int) -> bool:
    """Return whether ``pid`` refers to a live process via ``os.kill(pid, 0)``."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        # The process exists but is owned by another user.
        return True
    return True
