"""Desktop notification helper for ``convorec live``, run on the system python3 (python3-gi).

GNOME delivers ActionInvoked only to the D-Bus connection that created the
notification, so one long-lived connection both sends notifications and hears
button clicks. Protocol is JSON lines.

stdin:  {"req": 1, "summary": "...", "body": "...", "loud": true, "replaces": 0}  or  {"close": 42}
stdout: {"req": 1, "id": 42}  and on a click  {"action": 42, "key": "open"}
"""

import json
import os
import sys

from gi.repository import Gio, GLib

ACTIONS = ["default", "Обсудить в Orca", "open", "Обсудить в Orca"]
bus = Gio.bus_get_sync(Gio.BusType.SESSION)
pending = b""


def out(obj: dict) -> None:
    sys.stdout.write(json.dumps(obj) + "\n")
    sys.stdout.flush()


def on_action(conn, sender, path, iface, name, params):
    nid, key = params.unpack()
    out({"action": nid, "key": key})


def on_stdin(fd, condition):
    # Raw reads: a buffered readline would swallow queued lines and the fd watch would not fire for them.
    global pending
    chunk = os.read(fd, 65536)
    if not chunk:
        loop.quit()
        return False
    pending += chunk
    while b"\n" in pending:
        line, pending = pending.split(b"\n", 1)
        handle(json.loads(line))
    return True


def handle(req: dict) -> None:
    if "close" in req:
        try:
            bus.call_sync("org.freedesktop.Notifications", "/org/freedesktop/Notifications",
                          "org.freedesktop.Notifications", "CloseNotification", GLib.Variant("(u)", (req["close"],)),
                          None, Gio.DBusCallFlags.NONE, -1, None)
        except GLib.Error:
            pass  # already closed by the user
        return
    hints = {"urgency": GLib.Variant("y", 2 if req["loud"] else 1)}
    if req["loud"]:
        hints["resident"] = GLib.Variant("b", True)
    try:
        res = bus.call_sync(
            "org.freedesktop.Notifications", "/org/freedesktop/Notifications", "org.freedesktop.Notifications",
            "Notify", GLib.Variant("(susssasa{sv}i)", ("convorec", req["replaces"], "", req["summary"], req["body"],
                                                       ACTIONS, hints, 0 if req["loud"] else 8000)),
            None, Gio.DBusCallFlags.NONE, -1, None)
        out({"req": req["req"], "id": res.unpack()[0]})
    except GLib.Error as exc:
        out({"req": req["req"], "id": req["replaces"], "error": exc.message})


bus.signal_subscribe("org.freedesktop.Notifications", "org.freedesktop.Notifications", "ActionInvoked",
                     "/org/freedesktop/Notifications", None, Gio.DBusSignalFlags.NONE, on_action)
GLib.unix_fd_add_full(GLib.PRIORITY_DEFAULT, sys.stdin.fileno(), GLib.IOCondition.IN | GLib.IOCondition.HUP, on_stdin)
loop = GLib.MainLoop()
loop.run()
