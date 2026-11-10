"""argparse surface and dispatch for ``start`` / ``stop`` / ``status`` / ``devices``."""

from __future__ import annotations

import argparse
import os
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

from convorec import __version__, devices, recorder, session, state


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="convorec",
        description="Record microphone + system output into two FLAC tracks.",
    )
    parser.add_argument("--version", action="version", version=f"convorec {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    start = sub.add_parser("start", help="start a recording")
    start.add_argument("--mic", help="microphone source (default: system default)")
    start.add_argument("--system", help="system-output source (default: default sink monitor)")
    start.add_argument("--name", help="optional label appended to the session name")
    start.add_argument("--out", help="output directory (default: $CONVOREC_DIR or ~/Recordings)")

    sub.add_parser("stop", help="stop the active recording")
    sub.add_parser("status", help="report whether a recording is active")
    sub.add_parser("devices", help="list capturable sources")

    live = sub.add_parser("live", help="live transcript of the system track with alerts when you are called")
    live.add_argument("--session", help="session directory (default: the active recording)")
    live.add_argument("--replay", help="stream this audio file instead of the live source, for testing")
    live.add_argument("--ss", type=float, default=0, help="replay start offset in seconds")
    live.add_argument("--duration", type=float, default=0, help="replay length in seconds (default: to the end)")
    live.add_argument("--no-profile", action="store_true", help="skip the Jira and department task profile")
    live.add_argument("--linger", type=float, default=60,
                      help="seconds to keep notification buttons working after the stream ends (default: 60, "
                           "the notification lifetime)")
    live.add_argument("--system", help="source to transcribe (default: the recording's system track source)")

    sub.add_parser("tray", help="run the system-tray indicator")
    install = sub.add_parser(
        "install-tray", help="register the tray indicator to start at login"
    )
    install.add_argument(
        "--uninstall", action="store_true", help="remove the login autostart entry"
    )
    return parser


def _now() -> datetime:
    return datetime.now(timezone.utc).astimezone()


def _resolve_active() -> tuple[dict, Path, dict] | None:
    """Return ``(state, session_dir, metadata)`` for a truly-active recording.

    Performs stale-state recovery as a side effect: a session marked
    ``recording`` whose pid is dead is downgraded to ``interrupted`` and its
    state cleared, and ``None`` is returned.
    """
    st = state.read_state()
    if st is None:
        return None
    session_dir = Path(st["session_dir"])
    try:
        meta = session.read_session(session_dir)
    except (OSError, ValueError):
        state.clear_state()
        return None

    if not any(state.is_alive(pid) for pid in st["pids"]):
        if meta.get("status") == "recording":
            meta = session.finalize_metadata(meta, ended_at=_now(), status="interrupted")
            session.write_session(session_dir, meta)
        state.clear_state()
        return None
    return st, session_dir, meta


def cmd_devices(args: argparse.Namespace) -> int:
    sources = devices.list_devices()
    mics = [s for s in sources if not s.is_monitor]
    monitors = [s for s in sources if s.is_monitor]
    print("Microphone sources:")
    for s in mics or []:
        print(f"  {s.name}  ({s.description})")
    if not mics:
        print("  (none)")
    print("System-output sources:")
    for s in monitors or []:
        print(f"  {s.name}  ({s.description})")
    if not monitors:
        print("  (none)")
    return 0


def cmd_start(args: argparse.Namespace) -> int:
    active = _resolve_active()
    if active is not None:
        _, session_dir, meta = active
        print("A recording is already active:", file=sys.stderr)
        print(f"  {meta['session_id']} at {session_dir}", file=sys.stderr)
        return 1

    sources = devices.list_devices() if (args.mic or args.system) else None
    mic = devices.resolve_override(args.mic, sources) if args.mic else devices.default_mic()
    system = (
        devices.resolve_override(args.system, sources) if args.system else devices.default_system()
    )

    out_dir = session.resolve_output_dir(args.out)
    session_dir, meta = session.create_session(
        output_dir=out_dir,
        started_at=_now(),
        name=args.name,
        mic_device=mic,
        system_device=system,
    )
    specs = [
        (
            recorder.build_ffmpeg_cmd(device=mic, out_path=str(session_dir / session.MIC_TRACK)),
            session_dir / recorder.MIC_STDERR_LOG,
        ),
        (
            recorder.build_ffmpeg_cmd(
                device=system, out_path=str(session_dir / session.SYSTEM_TRACK)
            ),
            session_dir / recorder.SYSTEM_STDERR_LOG,
        ),
    ]
    try:
        pids = recorder.start(specs)
    except recorder.CaptureError as exc:
        shutil.rmtree(session_dir, ignore_errors=True)
        print(f"error: {exc}", file=sys.stderr)
        return 1

    state.write_state(pids=pids, session_dir=str(session_dir))
    print(f"Recording started: {session_dir}")
    print(f"  mic:    {mic}")
    print(f"  system: {system}")
    return 0


def cmd_stop(args: argparse.Namespace) -> int:
    active = _resolve_active()
    if active is None:
        print("No active recording.", file=sys.stderr)
        return 1
    st, session_dir, meta = active

    result = recorder.stop(st["pids"])
    meta = session.finalize_metadata(meta, ended_at=_now(), status="completed")
    session.write_session(session_dir, meta)
    state.clear_state()

    if result == "forced":
        print(
            "warning: capture did not stop gracefully; forced termination — "
            "the recording tail may be truncated.",
            file=sys.stderr,
        )
    print(f"Recording stopped: {session_dir}")
    print(f"  duration: {meta['duration_seconds']}s")
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    active = _resolve_active()
    if active is None:
        print("No active recording.")
        return 0
    st, session_dir, meta = active
    started = datetime.fromisoformat(meta["started_at"])
    elapsed = int((_now() - started).total_seconds())
    print(f"Recording active: {meta['session_id']}")
    print(f"  session: {session_dir}")
    print(f"  elapsed: {elapsed}s")
    return 0


def cmd_tray(args: argparse.Namespace, *, _exec=os.execv) -> int:
    """Launch the indicator on the system python3 (which carries python3-gi).

    convorec itself may run under a uv-isolated interpreter that cannot see the
    system GTK bindings, so we hand off to ``/usr/bin/python3`` running the
    standalone ``tray_app.py`` next to this module. ``os.execv`` replaces this
    process, so the call does not return on success.
    """
    from convorec import tray_core

    python = tray_core.system_python()
    app = str(Path(__file__).with_name("tray_app.py"))
    _exec(python, [python, app])
    return 0  # pragma: no cover - execv does not return on success


def cmd_install_tray(args: argparse.Namespace) -> int:
    """Register (or remove) the login-autostart entry for the tray indicator."""
    from convorec import tray_core

    if args.uninstall:
        removed = tray_core.remove_autostart()
        print("Autostart removed." if removed else "No autostart entry to remove.")
        return 0

    convorec = tray_core.convorec_executable() or "convorec"
    path = tray_core.write_autostart(f"{convorec} tray")
    print(f"Autostart installed: {path}")

    ok, message = tray_core.probe_prerequisites(tray_core.system_python())
    print(message)
    if not ok:
        return 1
    print("Run `convorec tray` now, or it will start on next login.")
    return 0


def cmd_live(args: argparse.Namespace) -> int:
    import asyncio
    import json
    import signal
    import tempfile
    import time

    from convorec import live, tray_core, watch  # websockets is only needed for this command

    if args.replay:
        session_dir = Path(args.session) if args.session else Path(tempfile.mkdtemp(prefix="convorec-replay-"))
        session_dir.mkdir(parents=True, exist_ok=True)
        cmd = live.capture_cmd(replay=args.replay, ss=args.ss, duration=args.duration)
        rec_offset = None

        def should_stop() -> bool:
            return False
    else:
        if args.session:
            session_dir = Path(args.session).expanduser().resolve()
            meta = session.read_session(session_dir)
        else:
            active = _resolve_active()
            if active is None:
                print("error: no active recording; start one with `convorec start`", file=sys.stderr)
                return 1
            _, session_dir, meta = active
        if meta.get("status") != "recording":
            print(f"error: session {session_dir} is not recording", file=sys.stderr)
            return 1
        # The meeting plays where the output is now, which may differ from the device at `start`.
        device = args.system or devices.default_system()
        cmd = live.capture_cmd(device=device)
        rec_offset = round((_now() - datetime.fromisoformat(meta["started_at"])).total_seconds(), 1)
        checked = {"at": 0.0, "stop": False}

        def should_stop() -> bool:
            # The recording is over once session.json leaves the recording status.
            if time.monotonic() - checked["at"] > 3:
                checked["at"] = time.monotonic()
                try:
                    checked["stop"] = session.read_session(session_dir).get("status") != "recording"
                except (OSError, ValueError):
                    checked["stop"] = True
            return checked["stop"]

    # The tray stops the live mode with SIGTERM. Exit through the finally below so the state file goes too.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    live_state = tray_core.live_state_path()
    if not args.replay:
        running = tray_core.read_live(_now())
        if running.running:
            print(f"error: live mode already runs (pid {running.pid})", file=sys.stderr)
            return 1
        live_state.parent.mkdir(parents=True, exist_ok=True)
        live_state.write_text(json.dumps({"pid": os.getpid(), "session_dir": str(session_dir)}) + "\n")
    try:
        cfg = watch.load_config()
        profile = {} if args.no_profile else watch.build_profile(cfg)
        live.log(f"session {session_dir}; source {cmd[cmd.index('-i') + 1]}; profile: "
                 f"{len(profile.get('tasks', []))} tasks, {len(profile.get('topics', []))} topics")
        watcher = watch.Watcher(session_dir=session_dir, cfg=cfg, profile=profile)
        transcriber = live.LiveTranscriber(out_dir=session_dir, cmd=cmd, keyterms=watch.keyterms(cfg, profile),
                                           on_event=watcher.on_event, should_stop=should_stop, rec_offset=rec_offset)
        try:
            asyncio.run(transcriber.run())
        except KeyboardInterrupt:
            live.log("interrupted")
        watcher.drain(timeout=120)
        watcher.linger(args.linger)
        live.log(f"done: {session_dir / live.LIVE_FILE}, mentions: {len(watcher.mentions)}")
    finally:
        # A newer live mode may already own the file once this one only lingered for clicks.
        try:
            if not args.replay and json.loads(live_state.read_text()).get("pid") == os.getpid():
                live_state.unlink()
        except (OSError, ValueError):
            pass
    return 0


_HANDLERS = {
    "start": cmd_start,
    "stop": cmd_stop,
    "status": cmd_status,
    "devices": cmd_devices,
    "tray": cmd_tray,
    "install-tray": cmd_install_tray,
    "live": cmd_live,
}


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return _HANDLERS[args.command](args)
    except (devices.DeviceError, recorder.CaptureError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
