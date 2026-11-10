"""Tests for the GTK-free tray logic: state reading, autostart, prereq probe.

``tray_core`` must stay importable without ``gi`` (it runs both under pytest in
the uv env and standalone on the system python3), so everything here is pure.
"""

import json
import os
import subprocess
import time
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


# --- live mode -------------------------------------------------------------

def _write_live(env, session_dir, events, pid=4242):
    path = tray_core.live_state_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"pid": pid, "session_dir": str(session_dir)}))
    session_dir.mkdir(parents=True, exist_ok=True)
    (session_dir / tray_core.LIVE_FILE).write_text("".join(json.dumps(e) + "\n" for e in events))


def test_live_off_when_its_process_is_gone(env):
    _write_live(env, env / "rec", [{"type": "final", "text": "привет", "wall": _now().timestamp()}])
    live = tray_core.read_live(_now(), _alive=lambda pid: False)
    assert live.running is False
    assert tray_core.live_label(live) == "Живой режим: выключен"


def test_live_off_when_its_process_is_an_unreaped_zombie(env):
    proc = subprocess.Popen(["true"])  # never waited on until the end, so it stays a zombie
    try:
        deadline = time.monotonic() + 5
        while Path(f"/proc/{proc.pid}/stat").read_text().rpartition(")")[2].split()[0] != "Z":
            assert time.monotonic() < deadline
            time.sleep(0.01)
        _write_live(env, env / "rec", [], pid=proc.pid)
        assert tray_core.read_live(_now()).running is False
    finally:
        proc.wait()


def test_live_reports_age_of_last_speech_not_of_empty_partials(env):
    now = _now().timestamp()
    _write_live(env, env / "rec", [
        {"type": "final", "text": "реплика", "wall": now - 30},
        {"type": "partial", "text": "", "wall": now - 1},
    ])
    live = tray_core.read_live(_now(), _alive=lambda pid: True)
    assert live.running is True
    assert 29 <= live.speech_age <= 32
    assert tray_core.live_label(live).startswith("Живой режим: слышит")


def test_live_warns_after_long_silence(env):
    _write_live(env, env / "rec", [{"type": "final", "text": "давно", "wall": _now().timestamp() - 300}])
    label = tray_core.live_label(tray_core.read_live(_now(), _alive=lambda pid: True))
    assert label.startswith("⚠") and "5 мин" in label


def test_next_recording_gets_live_while_previous_one_still_lingers():
    lingering = tray_core.LiveStatus(running=True, pid=1, session_dir="/rec/old")
    assert tray_core.live_autostart("/rec/new", lingering, started_for="/rec/old") == "stop_old"
    # Not marked as handled yet: once the old process is gone the new recording still gets its own.
    gone = tray_core.LiveStatus(running=False)
    assert tray_core.live_autostart("/rec/new", gone, started_for="/rec/old") == "start"


def test_live_switched_off_by_hand_is_not_restarted_for_the_same_recording():
    off = tray_core.LiveStatus(running=False)
    assert tray_core.live_autostart("/rec/a", off, started_for="/rec/a") is None


def test_live_started_from_the_cli_is_adopted_not_duplicated():
    cli_live = tray_core.LiveStatus(running=True, pid=1, session_dir="/rec/a")
    assert tray_core.live_autostart("/rec/a", cli_live, started_for=None) == "adopt"
