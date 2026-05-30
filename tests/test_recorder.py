"""Tests for ffmpeg command construction and process lifecycle.

Capture uses one ffmpeg process per source (a single process with two
``-f pulse`` inputs deadlocks on this stack), so commands are single-input and
``start``/``stop`` manage a list of pids.
"""

import os
import signal

import pytest

from convorec import recorder, state


def test_build_ffmpeg_cmd_single_input_single_output():
    cmd = recorder.build_ffmpeg_cmd(device="mic.src", out_path="/d/mic.flac")
    assert cmd == [
        "ffmpeg",
        "-nostdin",
        "-loglevel",
        "error",
        "-f",
        "pulse",
        "-i",
        "mic.src",
        "-c:a",
        "flac",
        "/d/mic.flac",
    ]


# --- start() ---------------------------------------------------------------

def test_start_returns_pids_for_running_processes(tmp_path):
    pids = recorder.start(
        [
            (["sh", "-c", "sleep 5"], tmp_path / "a.log"),
            (["sh", "-c", "sleep 5"], tmp_path / "b.log"),
        ],
        settle=0.2,
    )
    try:
        assert len(pids) == 2
        assert all(state.is_alive(p) for p in pids)
    finally:
        for p in pids:
            os.kill(p, signal.SIGKILL)


def test_start_surfaces_stderr_and_kills_survivors_on_early_exit(tmp_path):
    import time

    pidfile = tmp_path / "survivor.pid"
    with pytest.raises(recorder.CaptureError) as exc:
        recorder.start(
            [
                (["sh", "-c", f"echo $$ > {pidfile}; exec sleep 30"], tmp_path / "s.log"),
                (["sh", "-c", "echo 'boom: bad device' >&2; exit 1"], tmp_path / "fail.log"),
            ],
            settle=0.3,
        )
    assert "boom: bad device" in str(exc.value)
    # The survivor capture process must have been killed (no orphan left).
    time.sleep(0.2)
    survivor_pid = int(pidfile.read_text())
    assert not state.is_alive(survivor_pid)


def test_start_missing_binary_raises_capture_error(tmp_path):
    with pytest.raises(recorder.CaptureError) as exc:
        recorder.start(
            [(["convorec-no-such-binary-xyz"], tmp_path / "x.log")], settle=0.05
        )
    assert "not found" in str(exc.value)


# --- stop() ----------------------------------------------------------------

def _stepping_now():
    state_ = {"t": 0.0}

    def now():
        state_["t"] += 1.0
        return state_["t"]

    return now


def test_stop_not_running_when_all_pids_dead():
    sent = []
    result = recorder.stop(
        [123, 456],
        _kill=lambda pid, sig: sent.append((pid, sig)),
        _alive=lambda pid: False,
        _sleep=lambda s: None,
        _now=_stepping_now(),
    )
    assert result == "not-running"
    assert sent == []


def test_stop_clean_on_sigint():
    sent = []
    result = recorder.stop(
        [123, 456],
        sigint_timeout=0.3,
        _kill=lambda pid, sig: sent.append(sig),
        _alive=lambda pid: signal.SIGINT not in sent,
        _sleep=lambda s: None,
        _now=_stepping_now(),
    )
    assert result == "clean"
    # SIGINT sent to both, no escalation.
    assert sent == [signal.SIGINT, signal.SIGINT]


def test_stop_forced_when_sigterm_needed():
    sent = []
    result = recorder.stop(
        [123],
        sigint_timeout=0.3,
        term_timeout=0.3,
        _kill=lambda pid, sig: sent.append(sig),
        _alive=lambda pid: signal.SIGTERM not in sent,
        _sleep=lambda s: None,
        _now=_stepping_now(),
    )
    assert result == "forced"
    assert sent == [signal.SIGINT, signal.SIGTERM]


def test_stop_escalates_to_sigkill():
    sent = []
    result = recorder.stop(
        [123],
        sigint_timeout=0.3,
        term_timeout=0.3,
        _kill=lambda pid, sig: sent.append(sig),
        _alive=lambda pid: True,
        _sleep=lambda s: None,
        _now=_stepping_now(),
    )
    assert result == "forced"
    assert sent == [signal.SIGINT, signal.SIGTERM, signal.SIGKILL]
