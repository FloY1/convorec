## Why

Today convorec can only be driven from a terminal (`start` / `stop` /
`status`). For everyday calls and meetings the user wants a glanceable,
click-to-toggle control: an icon in the GNOME top-right indicator area that
shows whether recording is live and lets them start or stop without opening a
shell.

## What Changes

- Add a **system-tray indicator** — a long-lived process that places a
  StatusNotifierItem (AppIndicator) icon in the GNOME top bar.
  - The icon reflects live state: idle vs. recording (with elapsed time in the
    menu).
  - A drop-down menu offers **Start recording**, **Stop recording** (each
    greyed out when not applicable), **Open recordings folder**, and **Quit**.
- Add a **`convorec install-tray`** command that registers the indicator for
  **autostart at login** (an XDG `.desktop` entry under
  `~/.config/autostart/`) and reports whether the required system GTK packages
  are present.
- Add a **`convorec tray`** entry point that launches the indicator.
- The indicator is **forward-compatible**: it uses the StatusNotifierItem
  protocol (Ayatana AppIndicator), which renders on both X11 (current) and
  Wayland (future Ubuntu default), unlike the legacy X11 XEmbed systray.
- The tray's GTK dependency is **isolated from convorec's uv runtime**: the
  indicator runs on the system `python3` (which carries `python3-gi`), and it
  talks to the core only through the existing state file plus invoking
  `convorec` as a subprocess — so the zero-dependency CLI install via
  `uv tool install` is unchanged.

## Prerequisites

None. Step 1 of 1. Builds on the existing `start`/`stop`/`status` surface and
the active-recording state file, all of which already ship.

## Affected modules

- `cli`: new `tray` and `install-tray` subcommands and their handlers; reuses
  the existing `_resolve_active` / start / stop logic.
- `__main__`: no change expected (dispatch stays in `cli`).
- New module `tray` (indicator process: icon, menu, state polling, subprocess
  calls). Kept self-contained so it imports only stdlib + `gi` at runtime, not
  the audio core.
- `recorder`, `devices`, `session`, `state`: unchanged — the indicator reads
  state and shells out rather than importing capture logic.

## External tool usage

- `ffmpeg`: None — the indicator never invokes ffmpeg directly; it triggers
  capture only by running `convorec start` / `convorec stop`.
- `pactl`: None — device discovery is unchanged.
- New external dependency (system packages, not pip): `python3-gi` and
  `gir1.2-ayatanaappindicator3-0.1` (GTK 3 typelibs), used by the indicator
  process. `install-tray` detects and reports these; it does not install them.

## State & session format impact

None. The indicator is a **read-only consumer** of
`~/.local/state/convorec/current.json` for status and elapsed time, and reads
`session.json` only to display the active session. No field is added, renamed,
or removed; both on-disk contracts stay byte-compatible with `start`/`stop`/
`status` and the future transcription step.

## Capabilities

### New Capabilities
- `tray-indicator`: presence of a StatusNotifierItem icon in the desktop
  indicator area, its state-reflecting appearance, the start/stop/open/quit
  menu, login autostart registration via `install-tray`, and graceful
  degradation when the GTK system packages are absent.

### Modified Capabilities
- (none — no existing requirement changes; the indicator observes the
  session-lifecycle contract rather than altering it)

## Impact

- **CLI surface**: two new subcommands (`tray`, `install-tray`); existing
  commands unchanged.
- **Dependencies**: no new pip/uv runtime dependency. Adds an *optional*
  system-package requirement (apt: `python3-gi`,
  `gir1.2-ayatanaappindicator3-0.1`) that only the indicator needs.
- **Install/runtime model**: introduces a long-lived background process and an
  autostart `.desktop` file; the headless CLI path is unaffected and remains
  installable via `uv tool install` with zero dependencies.
- **Desktop scope**: targets GNOME on Ubuntu (AppIndicator extension present by
  default). Other StatusNotifierItem-capable desktops should work but are not a
  tested target.
