"""Tests for the CLI surface, dispatch, lifecycle wiring and recovery."""

import json
import os
from datetime import datetime, timezone
from pathlib import Path

import pytest

from convorec import cli, devices, recorder, session, state


@pytest.fixture
def env(tmp_path, monkeypatch):
    """Redirect state and output dirs into a tmp tree."""
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    out = tmp_path / "rec"
    out.mkdir()
    return out


# --- parser ----------------------------------------------------------------

def test_parser_start_options():
    args = cli.build_parser().parse_args(
        ["start", "--mic", "m", "--system", "s", "--name", "call", "--out", "/o"]
    )
    assert args.command == "start"
    assert (args.mic, args.system, args.name, args.out) == ("m", "s", "call", "/o")


# --- devices ---------------------------------------------------------------

def test_devices_lists_mic_and_monitor(monkeypatch, capsys):
    monkeypatch.setattr(
        devices,
        "list_devices",
        lambda: [
            devices.Source("mic.src", "USB Mic"),
            devices.Source("sys.mon", "Monitor", monitor_of_sink="sink"),
        ],
    )
    assert cli.main(["devices"]) == 0
    out = capsys.readouterr().out
    assert "mic.src" in out
    assert "sys.mon" in out


# --- start / status / stop happy path -------------------------------------

def _patch_capture(monkeypatch, *, start_result=None, stop_result="clean"):
    monkeypatch.setattr(devices, "default_mic", lambda: "mic.src")
    monkeypatch.setattr(devices, "default_system", lambda: "sys.mon")
    # Use our own pid so liveness checks report active; never actually signal it.
    monkeypatch.setattr(
        recorder, "start", lambda *a, **k: start_result or [os.getpid()]
    )
    monkeypatch.setattr(recorder, "stop", lambda pids, **k: stop_result)


def test_start_creates_session_and_state(env, monkeypatch, capsys):
    _patch_capture(monkeypatch)
    assert cli.main(["start", "--out", str(env), "--name", "demo"]) == 0
    sessions = list(env.glob("*_demo"))
    assert len(sessions) == 1
    meta = json.loads((sessions[0] / "session.json").read_text())
    assert meta["status"] == "recording"
    assert state.read_state() == {"pids": [os.getpid()], "session_dir": str(sessions[0])}


def test_status_reports_active_then_idle(env, monkeypatch, capsys):
    _patch_capture(monkeypatch)
    cli.main(["start", "--out", str(env)])
    assert cli.main(["status"]) == 0
    assert "active" in capsys.readouterr().out.lower()

    cli.main(["stop"])
    assert cli.main(["status"]) == 0
    assert "no active recording" in capsys.readouterr().out.lower()


def test_stop_finalizes_session(env, monkeypatch, capsys):
    _patch_capture(monkeypatch)
    cli.main(["start", "--out", str(env)])
    session_dir = Path(state.read_state()["session_dir"])
    assert cli.main(["stop"]) == 0
    meta = json.loads((session_dir / "session.json").read_text())
    assert meta["status"] == "completed"
    assert meta["ended_at"] is not None
    assert meta["duration_seconds"] is not None
    assert state.read_state() is None


# --- refusals --------------------------------------------------------------

def test_start_refused_while_active(env, monkeypatch, capsys):
    _patch_capture(monkeypatch)
    cli.main(["start", "--out", str(env)])
    assert cli.main(["start", "--out", str(env)]) == 1
    err = capsys.readouterr().err.lower()
    assert "already active" in err


def test_stop_refused_when_idle(env, capsys):
    assert cli.main(["stop"]) == 1
    assert "no active recording" in capsys.readouterr().err.lower()


# --- error handling --------------------------------------------------------

def test_unknown_device_rejected(env, monkeypatch, capsys):
    monkeypatch.setattr(devices, "list_devices", lambda: [devices.Source("mic.src", "Mic")])
    assert cli.main(["start", "--mic", "nope", "--out", str(env)]) == 1
    assert "nope" in capsys.readouterr().err
    assert list(env.glob("*")) == []


def test_capture_failure_leaves_no_session(env, monkeypatch, capsys):
    monkeypatch.setattr(devices, "default_mic", lambda: "mic.src")
    monkeypatch.setattr(devices, "default_system", lambda: "sys.mon")

    def boom(*a, **k):
        raise recorder.CaptureError("capture process exited immediately: bad device")

    monkeypatch.setattr(recorder, "start", boom)
    assert cli.main(["start", "--out", str(env)]) == 1
    assert list(env.glob("*")) == []
    assert state.read_state() is None


# --- stale-state recovery --------------------------------------------------

def test_stale_recording_downgraded_to_interrupted(env, monkeypatch, capsys):
    started = datetime.now(timezone.utc).astimezone()
    session_dir, meta = session.create_session(
        output_dir=env, started_at=started, name=None,
        mic_device="m", system_device="s",
    )
    # State points at pids that are not alive.
    state.write_state(pids=[2**31 - 1, 2**31 - 2], session_dir=str(session_dir))

    assert cli.main(["status"]) == 0
    assert "no active recording" in capsys.readouterr().out.lower()

    recovered = json.loads((session_dir / "session.json").read_text())
    assert recovered["status"] == "interrupted"
    assert state.read_state() is None
