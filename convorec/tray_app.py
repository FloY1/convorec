#!/usr/bin/env python3
"""StatusNotifierItem (AppIndicator) tray indicator for convorec.

Runs standalone on the **system** ``python3`` (the one with ``python3-gi`` and
the AppIndicator typelib), launched by ``convorec tray``. It must not import the
convorec package — only stdlib, ``gi``, and the sibling ``tray_core`` module,
which it loads by file location so the same code works without the package
being importable here.

It is a read-only view of recording state (polled from the state file) plus a
menu that drives recording by shelling out to the ``convorec`` CLI, so all the
capture and clean-finalization logic lives in one place.
"""

from __future__ import annotations

import os
import subprocess
import sys
from datetime import datetime, timezone

# Load the GTK-free helpers as a top-level module: on the system python3 the
# convorec package is not importable, but tray_core.py sits right next to us.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tray_core  # noqa: E402

IDLE_ICON = "audio-input-microphone-symbolic"
RECORDING_ICON = "media-record-symbolic"
POLL_INTERVAL_MS = 1000


def _require_gtk():
    """Import the GTK/AppIndicator stack or exit with an install hint."""
    try:
        import gi

        gi.require_version("Gtk", "3.0")
        try:
            gi.require_version("AyatanaAppIndicator3", "0.1")
            from gi.repository import AyatanaAppIndicator3 as AppIndicator
        except (ValueError, ImportError):
            gi.require_version("AppIndicator3", "0.1")
            from gi.repository import AppIndicator3 as AppIndicator
        from gi.repository import GLib, Gtk

        return Gtk, GLib, AppIndicator
    except (ValueError, ImportError):
        _, message = tray_core.probe_prerequisites(sys.executable)
        print(message, file=sys.stderr)
        raise SystemExit(1)


def _now() -> datetime:
    return datetime.now(timezone.utc).astimezone()


def _format_elapsed(seconds: int | None) -> str:
    if seconds is None:
        return ""
    h, rem = divmod(max(seconds, 0), 3600)
    m, s = divmod(rem, 60)
    return f"{h:d}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


class TrayIndicator:
    def __init__(self, Gtk, GLib, AppIndicator):
        self._Gtk = Gtk
        self._GLib = GLib
        self._convorec = tray_core.convorec_executable() or "convorec"

        self._indicator = AppIndicator.Indicator.new(
            "convorec",
            IDLE_ICON,
            AppIndicator.IndicatorCategory.APPLICATION_STATUS,
        )
        self._indicator.set_status(AppIndicator.IndicatorStatus.ACTIVE)

        self._menu = Gtk.Menu()
        self._status_item = Gtk.MenuItem(label="Idle")
        self._status_item.set_sensitive(False)
        self._start_item = Gtk.MenuItem(label="Start recording")
        self._start_item.connect("activate", self._on_start)
        self._stop_item = Gtk.MenuItem(label="Stop recording")
        self._stop_item.connect("activate", self._on_stop)
        open_item = Gtk.MenuItem(label="Open recordings folder")
        open_item.connect("activate", self._on_open_folder)
        quit_item = Gtk.MenuItem(label="Quit")
        quit_item.connect("activate", self._on_quit)

        for item in (
            self._status_item,
            Gtk.SeparatorMenuItem(),
            self._start_item,
            self._stop_item,
            Gtk.SeparatorMenuItem(),
            open_item,
            quit_item,
        ):
            self._menu.append(item)
        self._menu.show_all()
        self._indicator.set_menu(self._menu)

        self._refresh()
        GLib.timeout_add(POLL_INTERVAL_MS, self._tick)

    # --- state reflection --------------------------------------------------

    def _tick(self) -> bool:
        self._refresh()
        return True  # keep the timer running

    def _refresh(self) -> None:
        status = tray_core.read_status(_now())
        if status.recording:
            elapsed = _format_elapsed(status.elapsed_seconds)
            self._status_item.set_label(f"● Recording  {elapsed}".rstrip())
            self._indicator.set_icon_full(RECORDING_ICON, "convorec recording")
            self._start_item.set_sensitive(False)
            self._stop_item.set_sensitive(True)
        else:
            self._status_item.set_label("Idle")
            self._indicator.set_icon_full(IDLE_ICON, "convorec idle")
            self._start_item.set_sensitive(True)
            self._stop_item.set_sensitive(False)

    # --- actions -----------------------------------------------------------

    def _run_convorec(self, *cli_args: str) -> None:
        try:
            result = subprocess.run(
                [self._convorec, *cli_args],
                capture_output=True,
                text=True,
            )
        except FileNotFoundError:
            self._notify_error("`convorec` not found on PATH")
            return
        if result.returncode != 0:
            detail = (result.stderr or result.stdout or "").strip().splitlines()
            self._notify_error(detail[-1] if detail else "command failed")
        self._refresh()

    def _on_start(self, _item) -> None:
        self._run_convorec("start")

    def _on_stop(self, _item) -> None:
        self._run_convorec("stop")

    def _on_open_folder(self, _item) -> None:
        folder = tray_core.recordings_dir()
        try:
            subprocess.Popen(["xdg-open", str(folder)])
        except FileNotFoundError:
            self._notify_error("`xdg-open` not found")

    def _on_quit(self, _item) -> None:
        self._Gtk.main_quit()

    def _notify_error(self, message: str) -> None:
        # Surface failures in the menu's status line and on stderr rather than
        # failing silently.
        self._status_item.set_label(f"⚠ {message}")
        print(f"convorec tray: {message}", file=sys.stderr)


def main() -> int:
    Gtk, GLib, AppIndicator = _require_gtk()
    TrayIndicator(Gtk, GLib, AppIndicator)
    Gtk.main()
    return 0


if __name__ == "__main__":
    sys.exit(main())
