"""Build, spawn and stop the ffmpeg capture processes.

Each source (mic, system monitor) is captured by its own ffmpeg process writing
one FLAC file; a single process reading two ``-f pulse`` inputs deadlocks on the
target stack (see the change design). ``build_ffmpeg_cmd`` is pure and
unit-tested; ``start``/``stop`` manage the per-process lifecycle.
"""

from __future__ import annotations

import os
import signal
import subprocess
import time
from pathlib import Path

MIC_STDERR_LOG = "mic.ffmpeg.log"
SYSTEM_STDERR_LOG = "system.ffmpeg.log"


class CaptureError(Exception):
    """Raised when a capture process cannot start or fails immediately."""


def build_ffmpeg_cmd(*, device: str, out_path: str) -> list[str]:
    """Produce the single-input/single-output FLAC ffmpeg command for one source."""
    return [
        "ffmpeg",
        "-nostdin",
        "-loglevel",
        "error",
        "-f",
        "pulse",
        "-i",
        device,
        "-c:a",
        "flac",
        out_path,
    ]


def _kill_quietly(proc) -> None:
    try:
        proc.kill()
    except (ProcessLookupError, OSError):
        pass
    # Reap so the killed child does not linger as a zombie.
    try:
        proc.wait(timeout=2)
    except Exception:
        pass


def start(
    specs: list[tuple[list[str], Path]],
    *,
    settle: float = 0.4,
    _popen=subprocess.Popen,
    _sleep=time.sleep,
) -> list[int]:
    """Spawn each ``(cmd, stderr_path)`` capture process detached; return pids.

    Detects a process that exits immediately (e.g. an invalid device), surfaces
    its stderr as a :class:`CaptureError`, and kills any sibling that did start
    so no partial capture is left running.
    """
    procs: list[tuple[object, Path]] = []

    def abort(message: str) -> None:
        for proc, _ in procs:
            _kill_quietly(proc)
        raise CaptureError(message)

    for cmd, stderr_path in specs:
        try:
            stderr_file = open(stderr_path, "wb")
        except OSError as exc:  # pragma: no cover - defensive
            abort(f"cannot open capture log {stderr_path}: {exc}")
        try:
            proc = _popen(
                cmd,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=stderr_file,
                start_new_session=True,
            )
        except FileNotFoundError:
            stderr_file.close()
            abort(f"`{cmd[0]}` not found; install it to record (e.g. apt install ffmpeg)")
        finally:
            stderr_file.close()
        procs.append((proc, stderr_path))

    _sleep(settle)

    for proc, stderr_path in procs:
        if proc.poll() is not None:
            err = ""
            try:
                err = Path(stderr_path).read_text(errors="replace").strip()
            except OSError:  # pragma: no cover - defensive
                pass
            detail = f": {err}" if err else ""
            abort(f"capture process exited immediately (code {proc.returncode}){detail}")

    return [proc.pid for proc, _ in procs]


def stop(
    pids: list[int],
    *,
    sigint_timeout: float = 10.0,
    term_timeout: float = 3.0,
    _kill=os.kill,
    _alive=None,
    _sleep=time.sleep,
    _now=time.monotonic,
) -> str:
    """Stop all capture processes, escalating signals if any hangs.

    Returns ``"not-running"`` when no pid is alive, ``"clean"`` when SIGINT
    finalized every FLAC container, or ``"forced"`` when escalation to
    SIGTERM/SIGKILL was needed for any process (its tail may be truncated).
    """
    if _alive is None:
        from convorec.state import is_alive as _alive

    alive = [p for p in pids if _alive(p)]
    if not alive:
        return "not-running"

    def wait_gone(remaining: list[int], timeout: float) -> list[int]:
        deadline = _now() + timeout
        while _now() < deadline:
            remaining = [p for p in remaining if _alive(p)]
            if not remaining:
                return []
            _sleep(0.1)
        return [p for p in remaining if _alive(p)]

    for p in alive:
        _kill(p, signal.SIGINT)
    remaining = wait_gone(alive, sigint_timeout)
    if not remaining:
        return "clean"

    for p in remaining:
        _kill(p, signal.SIGTERM)
    remaining = wait_gone(remaining, term_timeout)
    if remaining:
        for p in remaining:
            _kill(p, signal.SIGKILL)
    return "forced"
