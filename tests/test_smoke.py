"""Opt-in smoke test: record real audio and validate both tracks.

Excluded from the default run (``-m 'not smoke'``). Requires a running audio
server plus ``ffmpeg``/``ffprobe``/``pactl``. Run explicitly with::

    uv run pytest -m smoke

Drives the CLI through ``python -m convorec`` subprocesses so the capture
processes are truly orphaned between ``start`` and ``stop`` — the real usage
flow — rather than lingering as un-reaped children of the test process.
"""

import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

pytestmark = pytest.mark.smoke


def _ffprobe_duration(path: Path) -> float:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "json", str(path)],
        capture_output=True, text=True, check=True,
    ).stdout
    return float(json.loads(out)["format"]["duration"])


def _convorec(env, *args):
    return subprocess.run(
        [sys.executable, "-m", "convorec", *args],
        capture_output=True, text=True, env=env,
    )


@pytest.mark.skipif(
    not all(shutil.which(t) for t in ("ffmpeg", "ffprobe", "pactl")),
    reason="requires ffmpeg, ffprobe and pactl",
)
def test_records_two_valid_flac_tracks(tmp_path):
    env = dict(os.environ, XDG_STATE_HOME=str(tmp_path / "state"))
    out = tmp_path / "rec"
    out.mkdir()

    started = _convorec(env, "start", "--out", str(out), "--name", "smoke")
    assert started.returncode == 0, started.stderr
    time.sleep(2)

    t0 = time.monotonic()
    stopped = _convorec(env, "stop")
    elapsed = time.monotonic() - t0
    assert stopped.returncode == 0, stopped.stderr
    # A clean SIGINT stop should be prompt, not an escalation through timeouts.
    assert "truncated" not in stopped.stderr.lower(), stopped.stderr
    assert elapsed < 5, f"stop took {elapsed:.1f}s (signal escalation?)"

    session_dir = next(out.glob("*_smoke"))
    mic = session_dir / "mic.flac"
    system = session_dir / "system.flac"
    assert mic.exists() and system.exists()
    assert _ffprobe_duration(mic) >= 1.0
    assert _ffprobe_duration(system) >= 1.0

    meta = json.loads((session_dir / "session.json").read_text())
    assert meta["status"] == "completed"
