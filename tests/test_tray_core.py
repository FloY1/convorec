"""Tests for the GTK-free tray logic: state reading, autostart, prereq probe.

``tray_core`` must stay importable without ``gi`` (it runs both under pytest in
the uv env and standalone on the system python3), so everything here is pure.
"""

import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from convorec import session, state, tray_core


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.delenv("CONVOREC_DIR", raising=False)
    return tmp_path


def _now():
    return datetime.now(timezone.utc).astimezone()


# --- read_status -----------------------------------------------------------

def test_status_idle_when_no_state(env):
    st = tray_core.read_status(_now())
    assert st.recording is False
    assert st.session_id is None
    assert st.elapsed_seconds is None


def test_status_recording_with_live_pid(env):
    started = _now() - timedelta(seconds=42)
    session_dir, _ = session.create_session(
        output_dir=env / "rec", started_at=started, name="call",
        mic_device="m", system_device="s",
    )
    state.write_state(pids=[os.getpid()], session_dir=str(session_dir))

    st = tray_core.read_status(_now())
    assert st.recording is True
    assert st.session_id == started.strftime("%Y-%m-%d_%H-%M-%S")
    assert st.elapsed_seconds >= 42


def test_status_idle_when_pid_dead(env):
    session_dir, _ = session.create_session(
        output_dir=env / "rec", started_at=_now(), name=None,
        mic_device="m", system_device="s",
    )
    state.write_state(pids=[2**31 - 1], session_dir=str(session_dir))

    st = tray_core.read_status(_now())
    assert st.recording is False
    # tray is read-only: it must NOT rewrite session.json to interrupted.
    assert json.loads((session_dir / "session.json").read_text())["status"] == "recording"


def test_status_idle_when_session_json_missing(env):
    missing = env / "rec" / "gone"
    state.write_state(pids=[os.getpid()], session_dir=str(missing))
    st = tray_core.read_status(_now())
    assert st.recording is False


# --- recordings_dir --------------------------------------------------------

def test_recordings_dir_default(env, monkeypatch):
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: env / "home"))
    assert tray_core.recordings_dir() == env / "home" / "Recordings"


def test_recordings_dir_honors_convorec_dir(env, monkeypatch):
    monkeypatch.setenv("CONVOREC_DIR", str(env / "calls"))
    assert tray_core.recordings_dir() == env / "calls"


# --- autostart -------------------------------------------------------------

def test_write_autostart_creates_desktop_entry(env):
    path = tray_core.write_autostart("convorec tray")
    assert path == env / "config" / "autostart" / "convorec-tray.desktop"
    text = path.read_text()
    assert "Exec=convorec tray" in text
    assert "Type=Application" in text


def test_write_autostart_is_idempotent(env):
    first = tray_core.write_autostart("convorec tray")
    before = first.read_text()
    second = tray_core.write_autostart("convorec tray")
    assert first == second
    assert second.read_text() == before
    assert len(list(second.parent.glob("*.desktop"))) == 1


def test_remove_autostart(env):
    tray_core.write_autostart("convorec tray")
    assert tray_core.remove_autostart() is True
    assert tray_core.remove_autostart() is False


# --- prerequisite probe ----------------------------------------------------

class _Result:
    def __init__(self, returncode):
        self.returncode = returncode
        self.stderr = ""


def test_probe_ok_when_import_succeeds():
    ok, msg = tray_core.probe_prerequisites("/usr/bin/python3", runner=lambda *a, **k: _Result(0))
    assert ok is True


def test_probe_reports_missing_packages():
    ok, msg = tray_core.probe_prerequisites(
        "/usr/bin/python3", runner=lambda *a, **k: _Result(1)
    )
    assert ok is False
    assert "python3-gi" in msg
    assert "gir1.2-ayatanaappindicator3-0.1" in msg
    assert "apt" in msg


# --- interpreter / executable discovery ------------------------------------

def test_system_python_prefers_usr_bin(monkeypatch):
    monkeypatch.setattr(tray_core.os.path, "isfile", lambda p: p == "/usr/bin/python3")
    assert tray_core.system_python() == "/usr/bin/python3"


def test_system_python_falls_back_to_path(monkeypatch):
    monkeypatch.setattr(tray_core.os.path, "isfile", lambda p: False)
    monkeypatch.setattr(tray_core.shutil, "which", lambda name: "/opt/py/python3")
    assert tray_core.system_python() == "/opt/py/python3"


def test_convorec_executable_uses_which(monkeypatch):
    monkeypatch.setattr(tray_core.shutil, "which", lambda name: "/home/u/.local/bin/convorec")
    assert tray_core.convorec_executable() == "/home/u/.local/bin/convorec"
