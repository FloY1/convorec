## Context

convorec is a greenfield CLI. The target machine runs Ubuntu with PipeWire and
PulseAudio compatibility (`pipewire-pulse`); `ffmpeg`, `pactl`, and `pw-record`
are already installed. Stack is uv + Python 3.13 with zero pip runtime
dependencies (stdlib `argparse` only); `pytest` lives in the dev group. The
broader design spec lives at
`docs/superpowers/specs/2026-05-30-convorec-design.md`; this document records
the implementation decisions for the `bootstrap-recording-cli` change.

## Goals / Non-Goals

**Goals:**
- One `ffmpeg` process captures mic + system monitor into two separate FLAC
  tracks that are time-aligned by construction.
- `start` / `stop` / `status` / `devices` with a single active session.
- A self-describing `session.json` that a future transcription step can consume.
- Reliable stop: FLAC containers always finalize cleanly.

**Non-Goals:**
- Transcription, summarization, or any audio post-processing (future, separate
  change).
- GUI, tray icon, global hotkeys, or automatic call detection.
- Multiple concurrent sessions; pause/resume.
- Mixing the two tracks into a single combined file.

## Decisions

### Two ffmpeg processes, one per source
Capture each source with its own `ffmpeg` invocation, each writing one FLAC
file:

```
ffmpeg -nostdin -f pulse -i <mic_source>     -c:a flac <dir>/mic.flac
ffmpeg -nostdin -f pulse -i <monitor_source> -c:a flac <dir>/system.flac
```

The two processes are spawned back-to-back, so both tracks share an effectively
common start (offset 0). `build_ffmpeg_cmd(device, out_path)` is a pure
function so each command can be unit-tested without spawning anything.

*Why not a single process with two `-f pulse` inputs (originally preferred):*
verified on the target machine (ffmpeg 4.4.2 + PipeWire-pulse) that one ffmpeg
process reading **two** `-f pulse` inputs deadlocks — ffmpeg interleaves input
reads on a single thread and blocks on the lagging input (a sink monitor that
PipeWire suspends while idle delivers no frames), so neither track captures any
audio and the process never honors even `-t`. Two independent processes each
read a single pulse stream and stop cleanly on SIGINT (FLAC finalized, correct
duration), at the cost of two PIDs to manage and a sub-frame start skew that is
negligible for conversation recording (and recordable later via
`offset_seconds`, which stays 0 today).

### Clean stop via SIGINT
`stop` sends SIGINT to both ffmpeg processes; each finalizes its FLAC container
on SIGINT. The system waits for exit with a timeout, escalating to SIGTERM then
SIGKILL only if a process hangs, and warns that the tail may be lost in that
case.

*Why:* a hard kill would leave truncated/invalid FLAC, violating the
clean-finalization requirement.

### session.json is the source of truth; current.json is a thin index
Each session writes `session.json` (schema below) and is the authority for
status during recording. `~/.local/state/convorec/current.json` holds only
`{pids, session_dir}` as a fast pointer to the active session, where `pids`
lists both capture processes (mic + system).

*Why:* keeps status/recovery logic anchored to one self-contained record;
stale-state recovery is "read session.json, check pid liveness with
`os.kill(pid, 0)`, downgrade `recording` → `interrupted` if none of the pids is
still alive."

### session.json shape (data contract, schema_version = 1)
```jsonc
{
  "schema_version": 1,
  "convorec_version": "0.1.0",
  "session_id": "2026-05-30_14-22-08",
  "name": "standup",                            // null if no --name
  "started_at": "2026-05-30T14:22:08+03:00",    // ISO 8601 with offset
  "ended_at":   "2026-05-30T14:51:30+03:00",    // null while recording
  "duration_seconds": 1762,                     // null while recording
  "status": "completed",                        // recording|completed|interrupted
  "format": { "codec": "flac", "sample_rate": 48000, "channels": 2 },
  "tracks": [
    { "role": "mic",    "path": "mic.flac",    "device": "<pactl source>",         "offset_seconds": 0 },
    { "role": "system", "path": "system.flac", "device": "<pactl monitor source>", "offset_seconds": 0 }
  ]
}
```
Track `path` is relative to the session directory so sessions stay portable.
`offset_seconds` is 0 today (the two processes start back-to-back) but exists so
a future capture can record any measured start skew between tracks.

### Device discovery via pactl
`devices` parses `pactl` output. Defaults: `pactl get-default-source` (mic) and
`pactl get-default-sink` → `<sink>.monitor` (system). If that monitor is absent,
scan `pactl list sources` for the first monitor source (fallback requirement).
Overrides `--mic` / `--system` are validated against the known source list
before recording starts.

### Output location resolution
Order of precedence: `--out` flag > `CONVOREC_DIR` env var > default
`~/Recordings`. Session directory name is always `<YYYY-MM-DD_HH-MM-SS>` with
`_<name>` appended when `--name` is given.

### Module boundaries
`cli` (argparse + dispatch) · `devices` (pactl parsing) · `recorder`
(build/spawn/stop ffmpeg) · `session` (dir, naming, session.json) · `state`
(current.json + pid liveness). Pure logic (`build_ffmpeg_cmd`, pactl parsers,
naming, json read/write, pid-liveness) is unit-tested with mocked subprocess;
one opt-in smoke test records ~2s and validates both files with `ffprobe`.

## Risks / Trade-offs

- **ffmpeg ignores SIGINT / hangs** → bounded wait then SIGTERM/SIGKILL with an
  explicit warning that the recording tail may be truncated.
- **Dual source-of-truth during recording (session.json + current.json)** →
  mitigated by making current.json a disposable index; on any disagreement,
  session.json + pid liveness wins.
- **Default sink has no monitor** → fallback scan of `pactl list sources`; if no
  monitor exists at all, fail at start with guidance to run `devices`.
- **Clock/timezone in timestamps** → store ISO 8601 with explicit UTC offset to
  avoid ambiguity for the downstream transcription step.
- **Disk fills mid-recording** → not pre-checked (YAGNI); ffmpeg errors out and
  the failure is surfaced; already-written FLAC frames remain usable.

## Migration Plan

Greenfield — no migration. Roll-forward only: ship the package, install via
`uv tool install .`. Rollback is removing the tool; it owns only its own
`~/Recordings` and `~/.local/state/convorec` directories.

## Open Questions

None blocking. `convorec_version` is sourced from the package version so the
metadata record always reflects the producing build.
