"""Session directory, naming and the ``session.json`` metadata sidecar.

``session.json`` is the source of truth for a session and the data contract
the future transcription step will read; see the change design for the schema.
"""

from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path
from typing import Mapping

from convorec import __version__

SCHEMA_VERSION = 1
SESSION_FILE = "session.json"
MIC_TRACK = "mic.flac"
SYSTEM_TRACK = "system.flac"
SAMPLE_RATE = 48000
CHANNELS = 2

_STAMP_FMT = "%Y-%m-%d_%H-%M-%S"


def resolve_output_dir(out: str | None = None, env: Mapping[str, str] | None = None) -> Path:
    """Resolve the recordings root: ``--out`` > ``CONVOREC_DIR`` > ``~/Recordings``."""
    if env is None:
        env = os.environ
    if out:
        return Path(out).expanduser()
    env_dir = env.get("CONVOREC_DIR")
    if env_dir:
        return Path(env_dir).expanduser()
    return Path.home() / "Recordings"


def session_dir_name(started_at: datetime, name: str | None) -> str:
    """Build the session directory name ``<date_time>[_name]``."""
    stamp = started_at.strftime(_STAMP_FMT)
    return f"{stamp}_{name}" if name else stamp


def build_metadata(
    *,
    started_at: datetime,
    name: str | None,
    mic_device: str,
    system_device: str,
) -> dict:
    """Build the initial ``session.json`` payload for a recording in progress."""
    return {
        "schema_version": SCHEMA_VERSION,
        "convorec_version": __version__,
        "session_id": started_at.strftime(_STAMP_FMT),
        "name": name,
        "started_at": started_at.isoformat(),
        "ended_at": None,
        "duration_seconds": None,
        "status": "recording",
        "format": {"codec": "flac", "sample_rate": SAMPLE_RATE, "channels": CHANNELS},
        "tracks": [
            {"role": "mic", "path": MIC_TRACK, "device": mic_device, "offset_seconds": 0},
            {"role": "system", "path": SYSTEM_TRACK, "device": system_device, "offset_seconds": 0},
        ],
    }


def finalize_metadata(metadata: dict, *, ended_at: datetime, status: str) -> dict:
    """Return a copy of ``metadata`` stamped with end time, duration and status."""
    started = datetime.fromisoformat(metadata["started_at"])
    done = dict(metadata)
    done["ended_at"] = ended_at.isoformat()
    done["duration_seconds"] = int((ended_at - started).total_seconds())
    done["status"] = status
    return done


def write_session(session_dir: Path, metadata: dict) -> None:
    """Write ``session.json`` into ``session_dir``."""
    (session_dir / SESSION_FILE).write_text(json.dumps(metadata, indent=2) + "\n")


def read_session(session_dir: Path) -> dict:
    """Read ``session.json`` from ``session_dir``."""
    return json.loads((session_dir / SESSION_FILE).read_text())


def create_session(
    *,
    output_dir: Path,
    started_at: datetime,
    name: str | None,
    mic_device: str,
    system_device: str,
) -> tuple[Path, dict]:
    """Create the session directory and write its initial ``session.json``."""
    session_dir = output_dir / session_dir_name(started_at, name)
    session_dir.mkdir(parents=True, exist_ok=True)
    metadata = build_metadata(
        started_at=started_at,
        name=name,
        mic_device=mic_device,
        system_device=system_device,
    )
    write_session(session_dir, metadata)
    return session_dir, metadata
