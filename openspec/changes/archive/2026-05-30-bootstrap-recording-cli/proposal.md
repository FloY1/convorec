## Why

There is no tool on this machine that records a conversation's two sides at
once — the local microphone and whatever is playing through the system output.
convorec fills that gap so any call or meeting can be captured for later review
and (in a future step) transcription.

## What Changes

- New CLI `convorec` (uv + Python 3.13) with four subcommands: `start`, `stop`,
  `status`, `devices`.
- Captures the microphone and the system output stream **into two separate
  FLAC tracks** within one recording session, via two `ffmpeg` processes (one
  per source).
- Resolves capture devices automatically (default mic + default sink's monitor)
  with `--mic` / `--system` overrides and a `devices` listing command.
- Manages recording lifecycle: at most one active session, graceful stop with
  clean FLAC finalization, `status` reporting, and recovery from stale state.
- Writes a self-describing `session.json` sidecar per session — the data
  contract for the future transcription step.

## Prerequisites

None. This is the first change (Step 1 of 1 for the initial tool).

## Affected modules

- `cli`: argparse surface and dispatch for `start`/`stop`/`status`/`devices`.
- `devices`: pactl-based discovery of default source, sink→monitor, listing.
- `recorder`: builds and runs the two `ffmpeg` capture processes (one per
  source); stops them cleanly.
- `session`: session directory, naming (`<date_time>[_name]`), and the
  `session.json` metadata sidecar.
- `state`: thin active-recording index at `~/.local/state/convorec/current.json`.
- `__main__`: package entry point.

## External tool usage

- `ffmpeg` (capture/encode): two processes, one per PulseAudio source (mic
  source + sink monitor), each writing its own FLAC output file. Stopped via
  SIGINT so both containers finalize cleanly. (A single process with two
  `-f pulse` inputs deadlocks on this stack — see design.md.)
- `pactl` (device discovery): `get-default-source`, `get-default-sink`
  (→ `<sink>.monitor`), and `list sources` for the `devices` command and the
  monitor fallback.

## State & session format impact

Introduces both on-disk contracts from scratch:

- `~/.local/state/convorec/current.json` — thin index of the active recording
  (capture pids, session directory path).
- `<session>/session.json` — self-contained session metadata; the source of
  truth during recording. Includes `schema_version` (=1) and `convorec_version`
  for forward compatibility, per-track `role`/`path`/`device`/`offset_seconds`,
  `status` (recording|completed|interrupted), timestamps, and `duration_seconds`.
  This shape is the interface the future transcription step will read, so it is
  designed to be additively extensible.

## Capabilities

### New Capabilities
- `device-discovery`: resolve which microphone and system-output source to
  capture (defaults, overrides, listing, monitor fallback).
- `audio-capture`: capture mic + system output into two separate, time-aligned,
  independently playable lossless tracks.
- `session-lifecycle`: start/stop/status of recording sessions — single active
  session, session directory + `session.json`, clean finalization, stale-state
  recovery.

### Modified Capabilities
None (greenfield).

## Impact

- New code: the `convorec` package and its modules; `pyproject.toml` (uv,
  Python 3.13, console-script `convorec`); test suite.
- New CLI surface: `convorec start|stop|status|devices`.
- Runtime prerequisites (already present on the target machine): `ffmpeg`,
  `pactl`, a running PipeWire/PulseAudio server.
- Filesystem: creates `~/Recordings/` (overridable via `--out` / env
  `CONVOREC_DIR`) and `~/.local/state/convorec/`.
