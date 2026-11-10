"""Watch the live transcript for the owner being called and notify on the desktop.

Ping 1 goes out at once from interim text when the owner's name is heard.
Ping 2 replaces it after the utterance ends. ``claude -p`` reads the context and
the owner's task profile and decides whether the owner is addressed. Unsure means
loud. Loud pings stay on screen and beep through the laptop speaker, not the
headset. The "Обсудить в Orca" action opens an omp session in the department.
"""

from __future__ import annotations

import json
import re
import shlex
import subprocess
import threading
import time
import tomllib
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from convorec.live import log

CONFIG_PATH = Path.home() / ".config" / "convorec" / "watch.toml"
PROFILE_CACHE = Path.home() / ".cache" / "convorec" / "profile.json"
PROFILE_TTL = 12 * 3600
CONTEXT_BEFORE = 60.0  # seconds of transcript before the trigger given to Claude and to the Orca session
UTTERANCE_TIMEOUT = 6.0  # check this soon after the trigger even if the speaker has not stopped yet
FOLLOW_EVERY = 1.0  # seconds between notification text updates while waiting for Claude
QUOTE_LEAD = 70  # characters of the chunk before the trigger kept as lead-in
TOPIC_QUIET = 30.0  # a task topic re-heard within this many seconds of any trigger adds no new check
MENTION_DEDUP = 1.5
NOTIFY_SUMMARY = 140  # characters of Claude's summary in a notification
NOTIFY_QUOTE = 160  # characters of transcript quoted in a notification
NOTIFY_LIFETIME = 60.0  # seconds a notification stays before convorec closes it
SOUND = "/usr/share/sounds/freedesktop/stereo/message-new-instant.oga"
APP = "convorec"

DEFAULTS = {
    "owner": "Артём Смолонский, бэкенд-разработчик Bonus Team (ART Marketing)",
    "loud_patterns": [r"\bсмолонск\w*"],
    "name_patterns": [r"\bарт[её]м\w*", r"\bтём(а|у|е|ой|ка|ыч)\b"],
    "extra_keyterms": ["Артём", "Смолонский", "BFF", "MES", "JMX"],
    "extra_topics": [],
    "ignore_topics": [],
    "department_dir": str(Path.home() / "IdeaProjects" / "bonus" / "bonus-department"),
    "jira_jql": "assignee = currentUser() AND (sprint in openSprints() OR sprint in futureSprints() OR resolved >= -21d) ORDER BY updated DESC",
    "claude_model": "haiku",
    "omp_thinking": "low",
    "speaker_sink": "",
    "beep_volume": 1.0,  # stream level of the beep relative to the speaker, above 1.0 amplifies and may crackle
    "beep_speaker_volume": 100,  # percent the laptop speaker is raised to while the beep plays
}


def load_config() -> dict:
    cfg = dict(DEFAULTS)
    if CONFIG_PATH.exists():
        cfg.update(tomllib.loads(CONFIG_PATH.read_text()))
    return cfg


# ---------- owner profile ----------

def jira_tasks(cfg: dict) -> list[dict]:
    cli = Path(cfg["department_dir"]) / "skills" / "jira" / "jira"
    try:
        out = subprocess.run([str(cli), "jql", cfg["jira_jql"]], capture_output=True, text=True, timeout=25,
                             cwd=cfg["department_dir"]).stdout
    except (OSError, subprocess.TimeoutExpired) as exc:
        log(f"jira unavailable: {exc!r}")
        return []
    start = out.find("[{")
    if start < 0:
        log("jira returned no tasks")
        return []
    return [{"key": r["key"], "summary": r["summary"], "status": r["status"]} for r in json.loads(out[start:].splitlines()[0])]


def department_tasks(cfg: dict) -> list[str]:
    out = []
    for path in sorted((Path(cfg["department_dir"]) / "tasks").glob("*.md")):
        if path.name in ("README.md", "_template.md"):
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        status = re.search(r"^- Статус:\s*(.+)$", text, re.M)
        if not status or not re.match(r"(новая|в работе|на приёмке|заблокирована)", status.group(1).strip(), re.I):
            continue
        title = next((line.lstrip("# ").strip() for line in text.splitlines() if line.startswith("#")), path.stem)
        out.append(title)
    return out


def claude(prompt: str, cfg: dict, timeout: int = 90) -> str:
    # cwd=/tmp keeps project instructions out of the prompt and the latency down.
    res = subprocess.run(["claude", "-p", "--model", cfg["claude_model"], prompt], capture_output=True, text=True,
                         timeout=timeout, cwd="/tmp")
    if res.returncode != 0:
        raise RuntimeError(f"claude -p failed: {res.stderr.strip()[:300]}")
    return res.stdout


def parse_json(text: str) -> dict:
    match = re.search(r"\{.*\}", text, re.S)
    if not match:
        raise ValueError(f"no JSON in: {text[:200]}")
    return json.loads(match.group(0))


def build_profile(cfg: dict) -> dict:
    """Owner tasks plus spoken topic words for them. Cached so a mid-meeting start is fast."""
    if PROFILE_CACHE.exists() and time.time() - PROFILE_CACHE.stat().st_mtime < PROFILE_TTL:
        return json.loads(PROFILE_CACHE.read_text())
    jira = jira_tasks(cfg)
    local = department_tasks(cfg)
    if not jira and PROFILE_CACHE.exists():
        log("jira empty, using the stale cached profile")
        return json.loads(PROFILE_CACHE.read_text())
    lines = [f"{t['key']} [{t['status']}] {t['summary']}" for t in jira] + [f"задача отдела: {t}" for t in local]
    prompt = (
        "Ниже задачи разработчика. На созвонах их обсуждают устно, по-русски, с жаргоном.\n"
        "Верни только JSON без пояснений: {\"topics\": [{\"key\": \"AMRKT-…\", \"words\": [\"…\"]}], \"keyterms\": [\"…\"]}.\n"
        "words: 1-4 коротких слова или фразы на задачу, как их произносят вслух (например «BFF», «лидерборд», «JMX-команда», «промокод»). "
        "Только специфичные для задачи, не общие слова вроде «задача», «апи», «сервис», «бонус».\n"
        "keyterms: до 60 терминов из всех задач для подсказки распознаванию речи.\n\n" + "\n".join(lines)
    )
    try:
        gen = parse_json(claude(prompt, cfg, timeout=120))
    except (RuntimeError, ValueError, subprocess.TimeoutExpired, json.JSONDecodeError) as exc:
        log(f"topic extraction failed: {exc!r}")
        gen = {"topics": [], "keyterms": []}
    profile = {"tasks": lines, "topics": gen.get("topics", []), "keyterms": gen.get("keyterms", []),
               "built_at": datetime.now().isoformat(timespec="seconds")}
    PROFILE_CACHE.parent.mkdir(parents=True, exist_ok=True)
    PROFILE_CACHE.write_text(json.dumps(profile, ensure_ascii=False, indent=1))
    return profile


def keyterms(cfg: dict, profile: dict) -> list[str]:
    return list(dict.fromkeys(cfg["extra_keyterms"] + profile.get("keyterms", [])))[:100]


# ---------- desktop notifications ----------

class Notifier:
    """Talks to ``notifier.py`` on the system python3: one D-Bus connection sends and hears clicks.

    convorec keeps a single notification on screen. Each new message replaces the previous
    one and closes NOTIFY_LIFETIME seconds after its own update. The timer of an older
    message never closes a newer one."""

    def __init__(self, on_action):
        from convorec import tray_core

        helper = str(Path(__file__).with_name("notifier.py"))
        self.proc = subprocess.Popen([tray_core.system_python(), helper], stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, text=True, bufsize=1)
        self.on_action = on_action
        self.lock = threading.Lock()
        self.next_req = 0
        self.current = 0  # id of the notification on screen, 0 when none
        self.generation = 0  # bumps on every update so stale close timers can tell they are stale
        self.replies: dict[int, int] = {}
        self.arrived = threading.Condition()
        threading.Thread(target=self.read_loop, daemon=True).start()

    def send(self, msg: dict) -> None:
        self.proc.stdin.write(json.dumps(msg, ensure_ascii=False) + "\n")
        self.proc.stdin.flush()

    def read_loop(self) -> None:
        for line in self.proc.stdout:
            msg = json.loads(line)
            if "action" in msg:
                threading.Thread(target=self.on_action, args=(msg["action"],), daemon=True).start()
                continue
            if "error" in msg:
                log(f"notify failed: {msg['error']}")
            with self.arrived:
                self.replies[msg["req"]] = msg["id"]
                self.arrived.notify_all()

    def notify(self, summary: str, body: str, *, loud: bool) -> int:
        # The lock spans request and reply, so two pings cannot both open a fresh notification.
        with self.lock:
            self.next_req += 1
            req = self.next_req
            self.send({"req": req, "summary": summary, "body": body, "loud": loud, "replaces": self.current})
            with self.arrived:
                if not self.arrived.wait_for(lambda: req in self.replies, timeout=10):
                    log("notify timed out")
                    return self.current
                self.current = self.replies.pop(req)
            self.generation += 1
            timer = threading.Timer(NOTIFY_LIFETIME, self.expire, args=(self.generation,))
            timer.daemon = True
            timer.start()
            return self.current

    def expire(self, generation: int) -> None:
        with self.lock:
            if generation != self.generation or not self.current:
                return
            self.send({"close": self.current})
            self.current = 0


def speaker_sink(cfg: dict) -> str | None:
    """The laptop's built-in output, so the beep is heard while the meeting plays in the headset."""
    if cfg["speaker_sink"]:
        return cfg["speaker_sink"]
    out = subprocess.run(["pactl", "list", "sinks"], capture_output=True, text=True).stdout
    for block in out.split("Sink #"):
        name = re.search(r"Name: (\S+)", block)
        desc = re.search(r"Description: (.*)", block)
        if name and desc and "alsa_output" in name.group(1) and "Speaker" in block and "HDMI" not in desc.group(1):
            return name.group(1)
    return None


BEEP_LOCK = threading.Lock()


def beep(cfg: dict) -> None:
    """Play the alert on the laptop speaker, turned up for the beep and restored after.

    The meeting plays in the headset, so the speaker is otherwise idle and its own level
    (often low) would make the alert too quiet. Beeps run one at a time. Overlapping ones
    would save the temporary level as the original and leave the speaker turned up."""
    with BEEP_LOCK:
        sink = speaker_sink(cfg)
        cmd = ["paplay", f"--volume={int(65536 * cfg['beep_volume'])}", SOUND] + ([f"--device={sink}"] if sink else [])
        before = None
        if sink:
            level = subprocess.run(["pactl", "get-sink-volume", sink], capture_output=True, text=True).stdout
            before = re.search(r"/\s*(\d+)%", level)
            subprocess.run(["pactl", "set-sink-volume", sink, f"{cfg['beep_speaker_volume']}%"])
        try:
            subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10)
        finally:
            if before:
                subprocess.run(["pactl", "set-sink-volume", sink, f"{before.group(1)}%"])


def esc(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


# ---------- watcher ----------

@dataclass
class Mention:
    t: float  # audio time of the trigger word
    kind: str  # name | loud | topic
    word: str
    topic_key: str = ""
    notification: int = 0
    checked: bool = False
    verdict: str = ""
    summary: str = ""
    context_file: Path | None = None
    opened: bool = False
    created: float = field(default_factory=time.time)


class Watcher:
    def __init__(self, *, session_dir: Path, cfg: dict, profile: dict):
        self.session_dir = session_dir
        self.cfg = cfg
        self.profile = profile
        self.name_re = re.compile("|".join(cfg["name_patterns"]), re.I)
        self.loud_re = re.compile("|".join(cfg["loud_patterns"]), re.I)
        ignore = {w.lower() for w in cfg["ignore_topics"]}
        self.topics: list[tuple[re.Pattern, str, str]] = []
        for topic in profile.get("topics", []) + [{"key": "", "words": cfg["extra_topics"]}]:
            for word in topic.get("words", []):
                if len(word) >= 3 and word.lower() not in ignore:
                    self.topics.append((re.compile(r"(?<!\w)" + re.escape(word) + r"(?!\w)", re.I), word, topic.get("key", "")))
        self.finals: list[dict] = []
        self.mentions: list[Mention] = []
        self.by_notification: dict[int, Mention] = {}
        self.lock = threading.Lock()
        self.last_speech_end = 0.0
        self.workers: list[threading.Thread] = []
        self.shown_t = -1.0  # audio time of the newest mention on screen; older verdicts must not replace it
        self.partial = ""  # the sentence still being spoken, from interim results
        self.followed_at = 0.0
        self.followed_body = ""
        self.notifier = Notifier(self.on_click)
        threading.Thread(target=self.timeout_loop, daemon=True).start()

    # events from LiveTranscriber, called on the asyncio thread
    def on_event(self, ev: dict) -> None:
        kind = ev["type"]
        if kind in ("partial", "final"):
            with self.lock:
                if kind == "final":
                    self.finals.append(ev)
                    self.partial = ""
                else:
                    self.partial = ev["text"]
            for w in ev["words"]:
                if self.loud_re.search(w["text"]):
                    self.add_mention(w["start"], "loud", w["text"])
                elif self.name_re.search(w["text"]):
                    self.add_mention(w["start"], "name", w["text"])
            if kind == "final":
                for pattern, word, key in self.topics:
                    if pattern.search(ev["text"]):
                        self.add_mention(ev["t0"], "topic", word, key)
                        break
            self.follow_speech()
        elif kind == "speech_end":
            self.last_speech_end = ev["t"]
            with self.lock:
                self.partial = ""
            for m in self.pending(ev["t"]):
                self.start_check(m, heuristic=False)

    def follow_speech(self) -> None:
        """While Claude has not answered, the notification shows what is being said right now."""
        with self.lock:
            waiting = [m for m in self.mentions if m.kind != "topic" and not m.verdict and m.notification]
        if not waiting or time.monotonic() - self.followed_at < FOLLOW_EVERY:
            return
        m = waiting[-1]
        if m.t < self.shown_t:
            return
        body = esc(self.recent_text(m.t))
        if body == self.followed_body:
            return  # nothing new was said into the quote, so the banner is not re-shown
        self.followed_at = time.monotonic()
        self.followed_body = body
        self.notifier.notify(self.ping1_title(m), body, loud=m.kind == "loud")

    def add_mention(self, t: float, kind: str, word: str, key: str = "") -> None:
        """One exchange gives one notification: repeats and topic words around a trigger fold into it."""
        rank = {"topic": 0, "name": 1, "loud": 2}
        ping = None
        with self.lock:
            for m in self.mentions:
                if kind == "topic" and m.t >= t - TOPIC_QUIET:
                    return
                if not m.checked and (abs(m.t - t) < MENTION_DEDUP or m.kind == "topic"):
                    if rank[kind] > rank[m.kind]:
                        m.kind, m.word = kind, word
                        ping = m
                    break
            else:
                ping = Mention(t=t, kind=kind, word=word, topic_key=key)
                self.mentions.append(ping)
                log(f"trigger {kind} '{word}' at {t:.1f}s")
        if ping is not None and ping.kind != "topic":
            self.ping1(ping)

    def ping1_title(self, m: Mention) -> str:
        return "Тебя зовут!" if m.kind == "loud" else f"Упомянули: {m.word}"

    def ping1(self, m: Mention) -> None:
        loud = m.kind == "loud"
        line = esc(self.recent_text(m.t))
        m.notification = self.notifier.notify(self.ping1_title(m), line, loud=loud)
        self.followed_at = time.monotonic()
        self.followed_body = line
        self.by_notification[m.notification] = m
        self.shown_t = max(self.shown_t, m.t)
        if loud:
            threading.Thread(target=beep, args=(self.cfg,), daemon=True).start()

    def recent_text(self, t: float) -> str:
        """The sentence with the trigger, a short lead-in, and what follows while it fits.

        The quote is anchored on the trigger. Later chatter fills the tail but never pushes
        the sentence with the name out of the notification."""
        with self.lock:
            lead = [f["text"] for f in self.finals if f["t1"] < t][-1:]
            after = [f["text"] for f in self.finals if f["t1"] >= t] + [self.partial]
        lead_text = lead[0] if lead else ""
        if len(lead_text) > QUOTE_LEAD:
            lead_text = "…" + lead_text[-QUOTE_LEAD:].split(" ", 1)[-1]
        text = " ".join(x for x in [lead_text, *after] if x)
        if len(text) <= NOTIFY_QUOTE:
            return text or "…"
        return text[:NOTIFY_QUOTE].rsplit(" ", 1)[0] + "…"

    def pending(self, t_end: float) -> list[Mention]:
        with self.lock:
            out = [m for m in self.mentions if not m.checked and m.t <= t_end]
            for m in out:
                m.checked = True
        return out

    def timeout_loop(self) -> None:
        while True:
            time.sleep(1)
            now = time.time()
            with self.lock:
                stale = [m for m in self.mentions if not m.checked and now - m.created > UTTERANCE_TIMEOUT]
                for m in stale:
                    m.checked = True
            for m in stale:
                self.start_check(m, heuristic=True)

    def start_check(self, m: Mention, *, heuristic: bool) -> None:
        worker = threading.Thread(target=self.check, args=(m, heuristic), daemon=True)
        self.workers.append(worker)
        worker.start()

    def drain(self, timeout: float) -> None:
        """Let checks for mentions near the end of the stream finish before exit."""
        deadline = time.time() + timeout
        while time.time() < deadline:
            with self.lock:
                waiting = any(not m.checked for m in self.mentions)
            if not waiting and not any(w.is_alive() for w in self.workers):
                return
            time.sleep(0.5)

    def task_context(self) -> str:
        """Tasks for the prompt: open ones in full, finished ones shortened.

        Finished work stays in. A question about something the owner already did is still for him."""
        tasks = self.profile.get("tasks", [])
        done = re.compile(r"\[(Resolved|Closed)\]\s*")
        open_tasks = [t for t in tasks if not done.search(t)]
        finished = [done.sub("", t)[:70] for t in tasks if done.search(t)]
        return "\n".join(open_tasks) + ("\n\nНедавно сделал:\n" + "\n".join(finished) if finished else "")

    def context(self, m: Mention) -> str:
        with self.lock:
            return "\n".join(f"[{f['t0']:.0f}s] {f['text']}" for f in self.finals if f["t1"] >= m.t - CONTEXT_BEFORE)

    def check(self, m: Mention, heuristic: bool) -> None:
        ctx = self.context(m)
        trigger = {"name": f"прозвучало имя «{m.word}»", "loud": f"прозвучала фамилия «{m.word}»",
                   "topic": f"прозвучала тема задачи {m.topic_key} («{m.word}»)"}[m.kind]
        prompt = (
            f"Ты следишь за созвоном за пользователя: {self.cfg['owner']}. Он сам не слушает. "
            "В команде есть ещё как минимум один Артём (Мандрик Артём).\n"
            f"Триггер: {trigger}.\n\nЗадачи пользователя:\n" + self.task_context() +
            f"\n\nРасшифровка последней минуты (ASR, возможны искажения):\n{ctx}\n\n"
            "Реши, нужно ли пользователю срочно вернуться в разговор. Верни только JSON: "
            "{\"verdict\": \"to_me|unsure|about_me|not_me\", \"summary\": \"…\"}.\n"
            "to_me: к пользователю обращаются, задают ему вопрос, ждут ответа или назначают на него задачу.\n"
            "unsure: непонятно, к нему ли или к другому Артёму, или ждут ли от него ответа.\n"
            "about_me: говорят о нём или его задаче, но ответа от него не ждут.\n"
            "not_me: речь о другом Артёме или тема не про него.\n"
            "summary: одна фраза по-русски до 100 символов: кто и что спрашивает, что от пользователя нужно."
        )
        try:
            res = parse_json(claude(prompt, self.cfg))
            m.verdict, m.summary = res.get("verdict", "unsure"), res.get("summary", "")
        except (RuntimeError, ValueError, subprocess.TimeoutExpired, json.JSONDecodeError) as exc:
            log(f"claude check failed: {exc!r}")
            m.verdict, m.summary = "unsure", "Claude не ответил, проверь сам."
        log(f"check {m.kind} '{m.word}' at {m.t:.1f}s -> {m.verdict}: {m.summary}")
        m.context_file = self.write_context(m, ctx, heuristic)
        self.ping2(m, heuristic)

    def ping2(self, m: Mention, heuristic: bool) -> None:
        if m.t < self.shown_t:
            log(f"verdict for {m.t:.1f}s not shown, a newer mention is on screen")
            return
        self.shown_t = m.t
        loud = m.verdict in ("to_me", "unsure") or m.kind == "loud"
        if m.kind == "topic" and m.verdict == "not_me":
            return
        title = {"to_me": "Тебя спрашивают!", "unsure": "Возможно, зовут тебя"}.get(m.verdict, "Упомянули тебя или твою задачу")
        if m.verdict == "not_me":
            title = "Не тебя"
        note = "\n<i>Реплика ещё шла, проверено по первым секундам.</i>" if heuristic else ""
        body = f"<b>{esc(m.summary[:NOTIFY_SUMMARY])}</b>\n{esc(self.recent_text(m.t))}{note}"
        m.notification = self.notifier.notify(title, body, loud=loud)
        self.by_notification[m.notification] = m
        if loud:
            threading.Thread(target=beep, args=(self.cfg,), daemon=True).start()

    def write_context(self, m: Mention, ctx: str, heuristic: bool) -> Path:
        folder = self.session_dir / "mentions"
        folder.mkdir(exist_ok=True)
        path = folder / f"{datetime.now():%H%M%S}-{m.kind}.md"
        path.write_text(
            f"# Упоминание на созвоне {datetime.now():%Y-%m-%d %H:%M:%S}\n\n"
            f"- Триггер: {m.kind} «{m.word}» {m.topic_key}, {m.t:.0f} с живой расшифровки\n"
            f"- Вердикт Claude: {m.verdict}{' (проверено до конца реплики)' if heuristic else ''}\n"
            f"- Суть: {m.summary}\n"
            f"- Живая расшифровка целиком: {self.session_dir / 'transcript.live.jsonl'}\n\n"
            f"## Контекст\n\n{ctx}\n", encoding="utf-8")
        return path

    # notification button -> omp session in the department
    def on_click(self, notification: int) -> None:
        m = self.by_notification.get(notification)
        if m is not None:
            self.open_orca(m)

    def open_orca(self, m: Mention) -> None:
        if m.opened:
            return
        m.opened = True
        if m.context_file is None:
            m.context_file = self.write_context(m, self.context(m), heuristic=False)
        prompt = (
            f"На созвоне ко мне, похоже, обратились. Контекст и суть: {m.context_file}. "
            f"Живая расшифровка дописывается сюда: {self.session_dir / 'transcript.live.jsonl'} (строки type=final). "
            "Прочитай контекст и свежий хвост расшифровки, коротко скажи, что от меня хотят, "
            "и помоги быстро сформулировать ответ по моим задачам. Код и файлы не меняй."
        )
        # agent launch cannot pass omp flags, so a plain terminal runs omp with low thinking and the
        # department's advisor switched off by a config overlay.
        overlay = PROFILE_CACHE.with_name("omp-meeting.yml")
        overlay.write_text("advisor:\n  enabled: false\n")
        command = (f"omp --thinking {shlex.quote(self.cfg['omp_thinking'])} --config {shlex.quote(str(overlay))} "
                   f"{shlex.quote(prompt)}")
        cmd = ["orca-ide", "terminal", "create", "--worktree", f"path:{self.cfg['department_dir']}",
               "--title", f"Митинг: {m.word}", "--command", command, "--focus", "--json"]
        res = subprocess.run(cmd, capture_output=True, text=True, cwd=self.cfg["department_dir"], timeout=60)
        log(f"orca terminal rc={res.returncode}: {(res.stdout or res.stderr).strip()[:200]}")
        if res.returncode != 0:
            m.opened = False  # a failed launch must not block the next click

    def linger(self, seconds: float) -> None:
        """Keep notification buttons alive after the stream ends. Clicks only reach this process."""
        if not self.by_notification or seconds <= 0:
            return
        log(f"кнопки уведомлений работают ещё {seconds / 60:.0f} мин, Ctrl+C завершит раньше")
        try:
            time.sleep(seconds)
        except KeyboardInterrupt:
            pass
