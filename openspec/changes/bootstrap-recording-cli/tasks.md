> ⚠️ **This change looks larger than one session (~1 hour).** Estimated: 2–3 hours.
> Suggested split: tasks 1.1–3.3 as phase 1 (scaffold + discovery + session/state);
> tasks 4.1–6.2 as phase 2 (capture + CLI wiring + smoke/docs).

## 1. Project setup

- [ ] 1.1 `uv init` the package: `pyproject.toml` with `requires-python = ">=3.13"`, console-script `convorec`, and `pytest` in the dev group
- [ ] 1.2 Create the package skeleton: `convorec/{__init__.py (version), __main__.py, cli.py, devices.py, recorder.py, session.py, state.py}` and an empty `tests/`

## 2. Device discovery (`devices`)

- [ ] 2.1 Parse `pactl` output: `default_mic()`, `default_system()` (default sink → `.monitor`), and `list_devices()` — pure functions over captured `pactl` text (unit-tested with fixtures)
- [ ] 2.2 Implement monitor fallback: when the default sink exposes no `.monitor`, select the first available monitor source from `pactl list sources`
- [ ] 2.3 Implement override validation: resolve `--mic`/`--system` against the known source list; unknown device raises a clear error pointing to `devices`

## 3. Session & state (`session`, `state`)

- [ ] 3.1 `session`: output-location resolution (`--out` > `CONVOREC_DIR` > `~/Recordings`) and timestamped session-dir naming (`<date_time>[_name]`)
- [ ] 3.2 `session`: write/update `session.json` per the design schema (schema_version, convorec_version, timestamps, duration, status, format, tracks[]); helpers to mark `recording` → `completed`/`interrupted`
- [ ] 3.3 `state`: read/write `~/.local/state/convorec/current.json` (`{pid, session_dir}`) and a pid-liveness check via `os.kill(pid, 0)`

## 4. Capture (`recorder`)

- [ ] 4.1 `build_ffmpeg_cmd(mic, system, mic_path, system_path)` — pure function producing the two-input/two-output FLAC command (unit-tested)
- [ ] 4.2 `start()`: spawn ffmpeg in the background, detect early failure (immediate exit) and surface its stderr without leaving an active session
- [ ] 4.3 `stop(pid)`: send SIGINT, wait with timeout, escalate to SIGTERM/SIGKILL on hang with a truncation warning

## 5. CLI wiring (`cli`, `__main__`)

- [ ] 5.1 argparse surface and dispatch for `start` / `stop` / `status` / `devices`
- [ ] 5.2 `start`: refuse if a session is already active (show status); resolve devices, create session, spawn capture, write state
- [ ] 5.3 `stop`: graceful refusal when nothing active; finalize capture, update `session.json` (end time, duration, status), clear state, print summary
- [ ] 5.4 `status`: report active/idle using `session.json` + pid liveness, including stale-state recovery (downgrade dead `recording` → `interrupted`); `devices`: print available sources

## 6. Verification & docs

- [ ] 6.1 Opt-in smoke test: record ~2s and assert both `mic.flac` and `system.flac` exist and are valid via `ffprobe` (marked, excluded from the default run)
- [ ] 6.2 Run the full `uv run pytest` suite green

## 7. Wrap-up

- [ ] 7.1 Update `README.md` (and `docs/` if present) to reflect the CLI usage — `start`/`stop`/`status`/`devices`, `--mic`/`--system`/`--name`/`--out`, `CONVOREC_DIR` — then commit
