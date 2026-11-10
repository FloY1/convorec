"""GTK-free logic for the tray indicator: status, autostart, prerequisites.

This module is deliberately **stdlib-only** and imports nothing from the rest
of ``convorec``. It runs in two interpreters: under pytest in convorec's uv
environment (imported as ``convorec.tray_core``), and standalone on the system
``python3`` that drives the indicator (where the convorec package is not
importable). Keeping it import-light is what lets the same code serve both.

It reads — never writes — the active-recording contracts (the state file and a
session's ``session.json``); mutation (stale-state recovery, finalization) is
the CLI's job and happens when the indicator shells out to ``convorec``.
"""

from __future__ import annotations

import json
import os
import shutil
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable, Mapping

STATE_FILE = "current.json"
SESSION_FILE = "session.json"
AUTOSTART_FILE = "convorec-tray.desktop"

# System packages the indicator process needs (apt names).
GTK_PACKAGES = ("python3-gi", "gir1.2-ayatanaappindicator3-0.1")


@dataclass(frozen=True)
class Status:
    """A read-only snapshot of whether a recording is active right now."""

    recording: bool
    session_id: str | None = None
    elapsed_seconds: int | None = None
    session_dir: str | None = None


def _env(env: Mapping[str, str] | None) -> Mapping[str, str]:
    return os.environ if env is None else env


def state_path(env: Mapping[str, str] | None = None) -> Path:
    """Resolve the active-recording state file, honoring ``XDG_STATE_HOME``."""
    e = _env(env)
    base = e.get("XDG_STATE_HOME")
    root = Path(base) if base else Path.home() / ".local" / "state"
    return root / "convorec" / STATE_FILE


def recordings_dir(env: Mapping[str, str] | None = None) -> Path:
    """Resolve the recordings root: ``CONVOREC_DIR`` else ``~/Recordings``."""
    e = _env(env)
    env_dir = e.get("CONVOREC_DIR")
    if env_dir:
        return Path(env_dir).expanduser()
    return Path.home() / "Recordings"


def _is_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    # A finished child its parent has not reaped yet still answers kill(0), but it is a zombie.
    try:
        stat = Path(f"/proc/{pid}/stat").read_text()
    except FileNotFoundError:
        return False
    except OSError:
        return True
    return stat.rpartition(")")[2].split()[0] != "Z"


def read_status(
    now: datetime,
    env: Mapping[str, str] | None = None,
    *,
    _alive: Callable[[int], bool] = _is_alive,
) -> Status:
    """Derive the current recording status from the on-disk state, read-only.

    Returns an idle :class:`Status` when no state is indexed, when no capture
    pid is alive (a stale recording — left for the CLI to recover), or when the
    referenced session metadata is missing or unreadable.
    """
    path = state_path(env)
    if not path.exists():
        return Status(recording=False)
    try:
        st = json.loads(path.read_text())
    except (OSError, ValueError):
        return Status(recording=False)

    if not any(_alive(int(pid)) for pid in st.get("pids", [])):
        return Status(recording=False)

    session_dir = st.get("session_dir")
    try:
        meta = json.loads((Path(session_dir) / SESSION_FILE).read_text())
    except (OSError, ValueError, TypeError):
        return Status(recording=False)

    try:
        started = datetime.fromisoformat(meta["started_at"])
        elapsed = int((now - started).total_seconds())
    except (KeyError, ValueError):
        elapsed = None
    return Status(
        recording=True,
        session_id=meta.get("session_id"),
        elapsed_seconds=elapsed,
        session_dir=session_dir,
    )


LIVE_STATE_FILE = "live.json"
LIVE_FILE = "transcript.live.jsonl"
LIVE_SILENT_AFTER = 120  # seconds without recognized speech before the tray suggests checking the sound


@dataclass(frozen=True)
class LiveStatus:
    """Whether ``convorec live`` runs, and how long ago it last recognized speech."""

    running: bool
    pid: int | None = None
    session_dir: str | None = None
    speech_age: float | None = None  # seconds since the last recognized utterance, None when none yet


def live_state_path(env: Mapping[str, str] | None = None) -> Path:
    """``convorec live`` writes ``{pid, session_dir}`` here while it runs."""
    return state_path(env).with_name(LIVE_STATE_FILE)


def last_speech_wall(live_file: Path) -> float | None:
    """Wall time of the newest recognized utterance in a live transcript, read from its tail."""
    try:
        with live_file.open("rb") as f:
            f.seek(0, os.SEEK_END)
            f.seek(max(0, f.tell() - 16384))
            tail = f.read().decode("utf-8", "replace").splitlines()
    except OSError:
        return None
    for line in reversed(tail):
        try:
            event = json.loads(line)
        except ValueError:
            continue  # the first tail line may be cut in half
        if event.get("type") in ("final", "speech_end") and event.get("text"):
            return event.get("wall")
    return None


def read_live(
    now: datetime,
    env: Mapping[str, str] | None = None,
    *,
    _alive: Callable[[int], bool] = _is_alive,
) -> LiveStatus:
    """Read-only snapshot of the live mode from its state file and transcript."""
    try:
        st = json.loads(live_state_path(env).read_text())
        pid = int(st["pid"])
    except (OSError, ValueError, KeyError, TypeError):
        return LiveStatus(running=False)
    if not _alive(pid):
        return LiveStatus(running=False)
    wall = last_speech_wall(Path(st["session_dir"]) / LIVE_FILE)
    age = None if wall is None else max(0.0, now.timestamp() - wall)
    return LiveStatus(running=True, pid=pid, session_dir=st["session_dir"], speech_age=age)


def live_label(live: LiveStatus) -> str:
    """One menu line telling whether the live mode works."""
    if not live.running:
        return "Живой режим: выключен"
    if live.speech_age is None:
        return "Живой режим: подключён, речи пока нет"
    if live.speech_age > LIVE_SILENT_AFTER:
        return f"⚠ Живой режим: тишина {int(live.speech_age // 60)} мин, проверь звук"
    return f"Живой режим: слышит, реплика {int(live.speech_age)} с назад"


def live_autostart(recording_dir: str, live: LiveStatus, started_for: str | None) -> str | None:
    """Decide how the tray gets the live mode onto a recording, once per recording.

    ``started_for`` is the recording the tray already handled. A live mode still running
    for an older recording is only lingering for its notification buttons and gets
    stopped first, so the new meeting is never left without one.
    """
    if recording_dir == started_for:
        return None
    if live.running and live.session_dir == recording_dir:
        return "adopt"
    if live.running:
        return "stop_old"
    return "start"


def autostart_path(env: Mapping[str, str] | None = None) -> Path:
    """Resolve the XDG autostart entry path, honoring ``XDG_CONFIG_HOME``."""
    e = _env(env)
    base = e.get("XDG_CONFIG_HOME")
    root = Path(base) if base else Path.home() / ".config"
    return root / "autostart" / AUTOSTART_FILE


def _desktop_entry(exec_cmd: str) -> str:
    return (
        "[Desktop Entry]\n"
        "Type=Application\n"
        "Name=convorec tray\n"
        "Comment=Recording indicator for convorec\n"
        f"Exec={exec_cmd}\n"
        "Icon=audio-input-microphone-symbolic\n"
        "Terminal=false\n"
        "Categories=AudioVideo;Audio;\n"
        "X-GNOME-Autostart-enabled=true\n"
    )


def write_autostart(exec_cmd: str, env: Mapping[str, str] | None = None) -> Path:
    """Write the autostart entry idempotently; return its path.

    The file is rewritten to known content, so repeated calls leave exactly one
    registration.
    """
    path = autostart_path(env)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(_desktop_entry(exec_cmd))
    return path


def remove_autostart(env: Mapping[str, str] | None = None) -> bool:
    """Remove the autostart entry; return whether a file was actually removed."""
    path = autostart_path(env)
    if path.exists():
        path.unlink()
        return True
    return False


def system_python() -> str:
    """Locate the system ``python3`` (the one carrying ``python3-gi``).

    Prefers ``/usr/bin/python3`` over whatever ``python3`` resolves to on PATH,
    since the latter may be convorec's uv-managed interpreter, which lacks the
    GTK bindings.
    """
    if os.path.isfile("/usr/bin/python3"):
        return "/usr/bin/python3"
    found = shutil.which("python3")
    if found:
        return found
    return "python3"


def convorec_executable() -> str | None:
    """Locate the ``convorec`` CLI on PATH (the uv tool shim), if present."""
    return shutil.which("convorec")


_PROBE_SNIPPET = (
    "import gi; gi.require_version('AyatanaAppIndicator3', '0.1'); "
    "gi.require_version('Gtk', '3.0'); "
    "from gi.repository import AyatanaAppIndicator3, Gtk"
)


def probe_prerequisites(
    system_python: str,
    *,
    runner: Callable[..., object] = None,
) -> tuple[bool, str]:
    """Check that ``system_python`` can import the GTK/AppIndicator stack.

    Runs the import in the target interpreter itself (the only honest test of
    whether the system packages are present) and returns ``(ok, message)``.
    """
    if runner is None:
        import subprocess

        runner = subprocess.run
    result = runner(
        [system_python, "-c", _PROBE_SNIPPET],
        capture_output=True,
        text=True,
    )
    if getattr(result, "returncode", 1) == 0:
        return True, "tray prerequisites are present"
    pkgs = " ".join(GTK_PACKAGES)
    return False, (
        "tray prerequisites are missing; install the GTK indicator packages:\n"
        f"  sudo apt install {pkgs}"
    )
