## Context

convorec is a zero-dependency Python 3.13 CLI installed via `uv tool install`.
All recording logic already exists behind a clean seam: `cli.py` dispatches,
the audio core lives in `recorder`/`devices`/`session`, and the single source
of truth for "is a recording active" is the state file
`~/.local/state/convorec/current.json`, with `cli._resolve_active()` already
encapsulating live/stale detection.

The target desktop is Ubuntu GNOME, currently on X11, with the requirement that
the indicator keep working on future Ubuntu versions — which default to
Wayland. Ubuntu ships the AppIndicator/StatusNotifierItem extension by default,
so a StatusNotifierItem icon renders out of the box on both X11 and Wayland.

The central constraint is a clash of two packaging worlds: `uv tool install`
gives convorec its own isolated Python 3.13 that cannot see the system's GTK
bindings (`gi.repository`, shipped via apt as `python3-gi`), while a tray icon
fundamentally needs those GTK bindings. The design exists primarily to resolve
that clash without compromising the headless CLI install.

## Goals / Non-Goals

**Goals:**
- A StatusNotifierItem tray icon that reflects recording state and toggles it.
- Forward-compatibility across the X11→Wayland transition.
- Keep the `uv tool install` CLI path zero-dependency and unchanged.
- Reuse the existing recording logic and state file — no duplicated capture
  logic, no new on-disk format.
- Login autostart via a standard XDG mechanism.

**Non-Goals:**
- Cross-desktop polish beyond Ubuntu GNOME (other SNI desktops may work, but are
  not a tested target).
- A full GUI (device pickers, waveform, settings). The menu is start/stop/open/
  quit only.
- Installing system packages for the user (`install-tray` detects and instructs;
  it does not run apt).
- Any change to how ffmpeg or pactl are invoked.

## Decisions

### Decision: StatusNotifierItem (Ayatana AppIndicator) over legacy X11 systray
Use the StatusNotifierItem protocol via `AyatanaAppIndicator3` (GTK 3 typelib
`gir1.2-ayatanaappindicator3-0.1`).

*Why:* SNI is the only tray mechanism that renders on Wayland, which future
Ubuntu defaults to. The legacy XEmbed systray works on X11 only and would break
on the user's stated upgrade path. Ubuntu's default AppIndicator extension
renders SNI on both display servers.

*Alternatives considered:* `Gtk.StatusIcon` (deprecated, X11-only — rejected on
forward-compat). `pystray` (wraps AppIndicator anyway, adds a pip dependency and
less control over icon/menu state — rejected). Qt `QSystemTrayIcon` (drags in a
large toolkit for one icon — rejected).

### Decision: Run the indicator on the system `python3`, not convorec's uv Python
The `tray` process is launched with the system interpreter (which has
`python3-gi`), not the uv-isolated convorec interpreter.

*Why:* GTK bindings are system-level and cannot be cleanly pip-installed into
the uv environment (PyGObject would need a compiler + dev headers and still
needs system typelibs at runtime). Running on system `python3` is the path that
matches how the rest of the desktop uses GTK. This keeps the convorec wheel and
its `uv tool install` truly zero-dependency.

*Alternatives considered:* Add `PyGObject` as an optional `convorec[tray]` extra
inside the uv env (fragile builds, still needs system typelibs — rejected).
`--system-site-packages` on the uv env (defeats the isolation uv provides —
rejected).

### Decision: Indicator talks to the core via state file + subprocess, not imports
The indicator does not import `recorder`/`session`/`state`. It reads
`~/.local/state/convorec/current.json` (and the active `session.json`) directly
for display, and triggers actions by running `convorec start` / `convorec stop`
as subprocesses.

*Why:* This is what makes the system-`python3` decision viable — the indicator
needs no access to convorec's installed package. It also reuses all reliability
behavior (SIGINT clean finalization, stale recovery) for free, since `stop`
runs the real code path. The state file is already the cross-process contract;
the indicator is just one more reader.

*Trade-off:* The indicator must locate the `convorec` executable on PATH (the uv
shim). If it is absent, the menu actions surface an error — acceptable, since
the tray is meaningless without the CLI installed.

*Alternatives considered:* Import the core in-process (impossible from system
`python3` without installing convorec there — rejected). A long-lived daemon
with an IPC socket (overkill; the state file already serves as shared truth —
rejected).

### Decision: Poll the state file on a short timer
The indicator refreshes from the state file on a recurring short interval
(~1 s) to update both the icon and the elapsed-time label.

*Why:* The state file emits no change notifications, and the menu shows a live
elapsed timer that needs a per-second tick anyway. A single timer cheaply
covers both "reflect external start/stop" and "tick the clock", satisfying the
"bounded delay" requirement. inotify would add complexity without removing the
need for the timer.

*Trade-off:* Up to ~1 s lag reflecting an external state change — well within
"a short, bounded delay".

### Decision: Autostart via an XDG `.desktop` entry, written idempotently
`install-tray` writes `~/.config/autostart/convorec-tray.desktop` whose `Exec`
launches `convorec tray`. Writing is idempotent (the file is rewritten to a
known content, so re-running yields exactly one registration).

*Why:* XDG autostart is the standard, desktop-agnostic login-start mechanism and
needs no root. Rewriting a single well-known file is naturally idempotent.

*Alternatives considered:* a systemd user service (heavier, and graphical
session ordering is fiddlier than XDG autostart — rejected for this scope).

### Decision: `install-tray` detects but does not install system packages
The command probes for the GTK/AppIndicator prerequisites and, if missing,
prints the apt package names and does not claim readiness.

*Why:* Installing system packages requires root and policy decisions that belong
to the user. Detection + clear instruction respects that boundary while still
guiding the user.

## Risks / Trade-offs

- **System `python3` lacks `python3-gi` / the AppIndicator typelib** → The
  `tray` entry point probes for the GTK import and the indicator class at
  startup; on failure it prints what to install and exits non-zero rather than
  crashing. `install-tray` performs the same probe up front.
- **`convorec` not on the system PATH the indicator sees** → Menu actions report
  the failure instead of silently no-op'ing; document that the CLI must be
  installed (`uv tool install`) and on PATH.
- **Future Ubuntu drops the bundled AppIndicator extension** → Out of scope to
  guarantee, but SNI is the broadest-supported mechanism available; if the
  extension is absent the startup probe path reports missing indicator support.
- **Two interpreters in play (uv core + system tray)** → Conceptual overhead,
  but they share nothing but the state-file contract and a subprocess boundary,
  which is exactly the existing cross-process seam — no new coupling.
- **Polling races with a stop/start happening mid-tick** → The state file read
  reuses the same liveness/stale logic the CLI uses; a transiently inconsistent
  read self-corrects on the next tick.

## Migration Plan

Additive only. New `tray` and `install-tray` subcommands; no change to existing
commands, the state file, or `session.json`. Rollback = remove the autostart
`.desktop` (an `install-tray --uninstall` or manual delete) and stop launching
`convorec tray`; the CLI is entirely unaffected.

## Open Questions

- Icon assets: ship dedicated idle/recording icons with the package, or reuse
  named theme icons (e.g. a microphone symbolic) tinted for the recording
  state? (Resolve in tasks — affects packaging of icon files.)
- Should `install-tray` also write a launcher `.desktop` under
  `~/.local/share/applications/` (app-menu entry), or autostart only? Proposal
  scopes autostart; an app-menu entry is a cheap add if wanted.
