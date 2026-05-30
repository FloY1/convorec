"""Tests for output-location resolution, naming and session.json handling."""

from datetime import datetime, timedelta, timezone
from pathlib import Path

from convorec import session

TZ = timezone(timedelta(hours=3))
STARTED = datetime(2026, 5, 30, 14, 22, 8, tzinfo=TZ)


# --- output location resolution -------------------------------------------

def test_resolve_output_dir_prefers_out_flag():
    got = session.resolve_output_dir(out="/tmp/rec", env={"CONVOREC_DIR": "/env/dir"})
    assert got == Path("/tmp/rec")


def test_resolve_output_dir_uses_env_when_no_flag():
    got = session.resolve_output_dir(out=None, env={"CONVOREC_DIR": "/env/dir"})
    assert got == Path("/env/dir")


def test_resolve_output_dir_defaults_to_recordings(monkeypatch):
    monkeypatch.setenv("HOME", "/home/tester")
    got = session.resolve_output_dir(out=None, env={})
    assert got == Path("/home/tester/Recordings")


# --- session directory naming ---------------------------------------------

def test_session_dir_name_without_label():
    assert session.session_dir_name(STARTED, None) == "2026-05-30_14-22-08"


def test_session_dir_name_with_label():
    assert session.session_dir_name(STARTED, "standup") == "2026-05-30_14-22-08_standup"


# --- session.json metadata -------------------------------------------------

def test_build_metadata_marks_recording():
    meta = session.build_metadata(
        started_at=STARTED, name=None, mic_device="mic.src", system_device="sys.mon"
    )
    assert meta["schema_version"] == 1
    assert meta["status"] == "recording"
    assert meta["session_id"] == "2026-05-30_14-22-08"
    assert meta["name"] is None
    assert meta["started_at"] == "2026-05-30T14:22:08+03:00"
    assert meta["ended_at"] is None
    assert meta["duration_seconds"] is None
    assert meta["convorec_version"]


def test_build_metadata_tracks():
    meta = session.build_metadata(
        started_at=STARTED, name="call", mic_device="mic.src", system_device="sys.mon"
    )
    by_role = {t["role"]: t for t in meta["tracks"]}
    assert by_role["mic"]["path"] == "mic.flac"
    assert by_role["mic"]["device"] == "mic.src"
    assert by_role["mic"]["offset_seconds"] == 0
    assert by_role["system"]["path"] == "system.flac"
    assert by_role["system"]["device"] == "sys.mon"


def test_finalize_metadata_completed_computes_duration():
    meta = session.build_metadata(
        started_at=STARTED, name=None, mic_device="m", system_device="s"
    )
    ended = STARTED + timedelta(seconds=90)
    done = session.finalize_metadata(meta, ended_at=ended, status="completed")
    assert done["status"] == "completed"
    assert done["ended_at"] == "2026-05-30T14:23:38+03:00"
    assert done["duration_seconds"] == 90


def test_finalize_metadata_interrupted():
    meta = session.build_metadata(
        started_at=STARTED, name=None, mic_device="m", system_device="s"
    )
    done = session.finalize_metadata(meta, ended_at=STARTED, status="interrupted")
    assert done["status"] == "interrupted"


# --- session.json round-trip ----------------------------------------------

def test_write_and_read_session(tmp_path):
    meta = session.build_metadata(
        started_at=STARTED, name=None, mic_device="m", system_device="s"
    )
    session.write_session(tmp_path, meta)
    assert (tmp_path / "session.json").exists()
    assert session.read_session(tmp_path) == meta


# --- session creation ------------------------------------------------------

def test_create_session_makes_dir_and_metadata(tmp_path):
    session_dir, meta = session.create_session(
        output_dir=tmp_path,
        started_at=STARTED,
        name="demo",
        mic_device="mic.src",
        system_device="sys.mon",
    )
    assert session_dir == tmp_path / "2026-05-30_14-22-08_demo"
    assert session_dir.is_dir()
    assert (session_dir / "session.json").exists()
    assert meta["status"] == "recording"
