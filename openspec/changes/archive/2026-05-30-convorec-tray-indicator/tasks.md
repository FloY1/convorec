## 1. CLI surface

- [x] 1.1 Add `tray` and `install-tray` subparsers in `cli.build_parser`
  (with `install-tray --uninstall` to remove autostart); register handlers in
  `_HANDLERS`.
- [x] 1.2 Add `cmd_tray` handler that locates and execs the indicator on the
  system `python3` (not the uv interpreter), passing through cleanly so the
  process replaces/forwards exit status.
- [x] 1.3 Add `cmd_install_tray` handler that writes/removes the autostart
  `.desktop` and runs the prerequisite probe (see 2.x, 4.x).

## 2. Indicator process (system-python module)

- [x] 2.1 Create the `tray` module as a self-contained script importing only
  stdlib + `gi`; at startup probe for the GTK 3 + AyatanaAppIndicator3 import
  and exit non-zero with an install hint if missing.
- [x] 2.2 Construct the StatusNotifierItem (AppIndicator) with idle/recording
  icons and attach the menu.
- [x] 2.3 Build the menu: Start recording, Stop recording, Open recordings
  folder, Quit — with Start/Stop sensitivity bound to current state.
- [x] 2.4 Decide and add icon assets (ship idle/recording icons, or use tinted
  symbolic theme icons) — resolves the design Open Question.

## 3. State reflection & actions

- [x] 3.1 Read `~/.local/state/convorec/current.json` (honoring
  `XDG_STATE_HOME`) and the active `session.json` read-only to derive
  idle/recording state and elapsed time, reusing the same liveness/stale logic
  the CLI applies.
- [x] 3.2 Add a ~1 s GLib timer that refreshes the icon, menu sensitivity, and
  elapsed-time label from the state file.
- [x] 3.3 Wire Start/Stop menu items to run `convorec start` / `convorec stop`
  as subprocesses; surface failures (e.g. `convorec` not on PATH) in the UI
  instead of silently failing.
- [x] 3.4 Wire Open recordings folder to open the configured recordings
  location with the desktop default file browser; wire Quit to exit the
  indicator without disturbing any active recording.

## 4. Autostart & prerequisites

- [x] 4.1 Implement idempotent write of
  `~/.config/autostart/convorec-tray.desktop` (Exec = `convorec tray`) and its
  removal on `--uninstall`.
- [x] 4.2 Implement the prerequisite probe used by `install-tray`: report
  missing `python3-gi` / `gir1.2-ayatanaappindicator3-0.1` with the apt command
  and do not claim readiness when absent.

## 5. Tests

- [x] 5.1 Unit-test the autostart `.desktop` write/remove idempotency and the
  prerequisite-probe messaging (no real GTK / no real recording needed).
- [x] 5.2 Unit-test the state→display derivation (idle vs recording, elapsed
  time, stale recovery) against synthetic state files.
- [x] 5.3 Unit-test that `cmd_tray` targets the system interpreter and that
  menu actions shell out to `convorec start`/`stop` (mocked subprocess).

## 6. Wrap-up

- [x] 6.1 Update README.md to document the tray indicator: the apt
  prerequisites, `convorec install-tray` (autostart) and `convorec tray`,
  the menu, and the forward-compatible AppIndicator/Wayland note — then commit.
