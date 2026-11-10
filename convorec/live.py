"""Live transcription of the system track through xAI streaming STT.

A separate ffmpeg process reads the same pulse source as the recording and feeds
16 kHz mono PCM to ``wss://api.x.ai/v1/stt``. Every transcript event is appended
to ``transcript.live.jsonl`` in the session directory and handed to a callback.
The recording itself is never touched, so a crash here cannot damage it.

Times in events are seconds of live audio since ``convorec live`` started.
The ``live_start`` header carries ``rec_offset`` to map them onto the recording.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import time
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable
from urllib.parse import urlencode

import websockets

STT_URL = "wss://api.x.ai/v1/stt"
SAMPLE_RATE = 16000
FRAME_BYTES = 3200  # 100 ms of s16le mono
FRAME_SECONDS = FRAME_BYTES / (SAMPLE_RATE * 2)
LIVE_FILE = "transcript.live.jsonl"
ENDPOINTING_MS = 1500
BACKLOG_SEND_PAUSE = 0.02  # replaying buffered audio after a reconnect runs about 5x real time


def log(msg: str) -> None:
    print(f"[{datetime.now():%H:%M:%S}] {msg}", file=sys.stderr, flush=True)


def xai_key() -> str:
    key = os.environ.get("XAI_API_KEY")
    if not key:
        path = Path.home() / ".config" / "xai" / "api_key"
        if path.exists():
            key = path.read_text().strip()
    if not key:
        raise RuntimeError("no XAI_API_KEY and no ~/.config/xai/api_key")
    return key


def capture_cmd(*, device: str | None = None, replay: str | None = None, ss: float = 0, duration: float = 0) -> list[str]:
    """ffmpeg command producing raw 16 kHz mono PCM on stdout."""
    if replay:
        src = ["-re", "-ss", str(ss)] + (["-t", str(duration)] if duration else []) + ["-i", replay]
    else:
        src = ["-f", "pulse", "-i", device]
    return ["ffmpeg", "-nostdin", "-loglevel", "error", *src, "-ac", "1", "-ar", str(SAMPLE_RATE), "-f", "s16le", "-"]


def stream_url(keyterms: list[str]) -> str:
    query = [
        ("sample_rate", SAMPLE_RATE),
        ("encoding", "pcm"),
        ("language", "ru"),
        ("interim_results", "true"),
        ("endpointing", ENDPOINTING_MS),
    ] + [("keyterm", t[:50]) for t in keyterms[:100]]
    return f"{STT_URL}?{urlencode(query)}"


class LiveTranscriber:
    """Pump audio from ffmpeg to xAI, reconnecting with buffered audio on failures."""

    def __init__(self, *, out_dir: Path, cmd: list[str], keyterms: list[str], on_event: Callable[[dict], None],
                 should_stop: Callable[[], bool], rec_offset: float | None):
        self.out_path = out_dir / LIVE_FILE
        self.cmd = cmd
        self.keyterms = keyterms
        self.on_event = on_event
        self.should_stop = should_stop
        self.rec_offset = rec_offset
        self.frames: deque[bytes] = deque()
        self.frames_sent = 0
        self.eof = False
        self.wall0 = time.time()

    def emit(self, event: dict) -> None:
        event["wall"] = round(time.time(), 2)
        with self.out_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(event, ensure_ascii=False) + "\n")
        self.on_event(event)

    async def read_audio(self, proc: asyncio.subprocess.Process) -> None:
        while True:
            try:
                chunk = await proc.stdout.readexactly(FRAME_BYTES)
            except asyncio.IncompleteReadError as exc:
                if exc.partial:
                    self.frames.append(exc.partial)
                break
            self.frames.append(chunk)
        self.eof = True

    async def run(self) -> None:
        proc = await asyncio.create_subprocess_exec(*self.cmd, stdout=asyncio.subprocess.PIPE)
        self.emit({"type": "live_start", "rec_offset": self.rec_offset, "started_at": datetime.now(timezone.utc).astimezone().isoformat()})
        reader = asyncio.create_task(self.read_audio(proc))
        key = xai_key()
        backoff = 1.0
        try:
            while True:
                try:
                    done = await self.session(key)
                    backoff = 1.0
                    if done:
                        break
                except (OSError, websockets.WebSocketException, asyncio.TimeoutError, RuntimeError) as exc:
                    log(f"xAI stream dropped: {exc!r}, reconnecting in {backoff:.0f}s with {len(self.frames)} buffered frames")
                    self.emit({"type": "stream_error", "message": repr(exc)[:300]})
                    await asyncio.sleep(backoff)
                    backoff = min(backoff * 2, 15)
        finally:
            if proc.returncode is None:
                proc.terminate()
            await proc.wait()
            reader.cancel()
            self.emit({"type": "live_end"})

    async def session(self, key: str) -> bool:
        """One websocket session. Returns True when all audio is transcribed and the run should end."""
        base = self.frames_sent * FRAME_SECONDS
        async with websockets.connect(stream_url(self.keyterms), additional_headers={"Authorization": f"Bearer {key}"},
                                      max_size=None, open_timeout=30) as ws:
            created = json.loads(await asyncio.wait_for(ws.recv(), 30))
            if created.get("type") != "transcript.created":
                raise RuntimeError(f"unexpected first event: {created}")
            log(f"xAI stream connected at audio {base:.1f}s")
            sender = asyncio.create_task(self.send_audio(ws))
            try:
                while True:
                    try:
                        raw = await asyncio.wait_for(ws.recv(), 15 if sender.done() else None)
                    except asyncio.TimeoutError:
                        log("no transcript.done 15s after audio.done, finishing")
                        return True
                    ev = json.loads(raw)
                    kind = ev.get("type")
                    if kind == "transcript.partial":
                        self.handle_partial(ev, base)
                    elif kind == "transcript.done":
                        return True
                    elif kind == "error":
                        raise RuntimeError(f"xAI error: {ev.get('message')}")
            finally:
                sender.cancel()

    async def send_audio(self, ws) -> None:
        while True:
            # The live source never runs dry, so the stop check cannot wait for an empty buffer.
            if self.should_stop() or (self.eof and not self.frames):
                await ws.send(json.dumps({"type": "audio.done"}))
                return
            if not self.frames:
                await asyncio.sleep(0.05)
                continue
            backlog = len(self.frames) > 5
            await ws.send(self.frames.popleft())
            self.frames_sent += 1
            if backlog:
                await asyncio.sleep(BACKLOG_SEND_PAUSE)

    def handle_partial(self, ev: dict, base: float) -> None:
        t0 = round(base + ev["start"], 2)
        t1 = round(t0 + ev["duration"], 2)
        words = [{"text": w["text"], "start": round(base + w["start"], 2), "end": round(base + w["end"], 2)}
                 for w in ev.get("words", [])]
        if not ev["is_final"]:
            self.emit({"type": "partial", "t0": t0, "t1": t1, "text": ev["text"], "words": words})
            return
        if ev["speech_final"]:
            # speech_final repeats the whole utterance after its chunk finals were already sent.
            # Utterance end comes from the server-side VAD on the audio timeline, not from arrival times.
            self.emit({"type": "speech_end", "t0": t0, "t": t1, "text": ev["text"]})
        elif ev["text"]:
            self.emit({"type": "final", "t0": t0, "t1": t1, "text": ev["text"], "words": words})
