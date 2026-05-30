"""Tests for the active-recording state index and pid-liveness check."""

import os
from pathlib import Path

from convorec import state


def test_state_path_uses_xdg_state_home():
    path = state.state_path(env={"XDG_STATE_HOME": "/x/state"})
    assert path == Path("/x/state/convorec/current.json")


def test_state_path_defaults_under_local_state(monkeypatch):
    monkeypatch.setenv("HOME", "/home/tester")
    path = state.state_path(env={})
    assert path == Path("/home/tester/.local/state/convorec/current.json")


def test_read_state_missing_returns_none(tmp_path):
    assert state.read_state(tmp_path / "current.json") is None


def test_write_then_read_state(tmp_path):
    path = tmp_path / "convorec" / "current.json"
    state.write_state(pids=[4321, 4322], session_dir="/rec/2026", path=path)
    got = state.read_state(path)
    assert got == {"pids": [4321, 4322], "session_dir": "/rec/2026"}


def test_clear_state_removes_file(tmp_path):
    path = tmp_path / "current.json"
    state.write_state(pids=[1], session_dir="/rec", path=path)
    state.clear_state(path)
    assert not path.exists()
    # idempotent: clearing a missing file is fine
    state.clear_state(path)


def test_is_alive_true_for_current_process():
    assert state.is_alive(os.getpid()) is True


def test_is_alive_false_for_dead_pid():
    # PID 2**31-1 is effectively never a live process.
    assert state.is_alive(2**31 - 1) is False
