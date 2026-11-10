import json
import queue
import threading
import time

from convorec import watch


def test_overlapping_beeps_restore_the_original_speaker_level(monkeypatch):
    level = {"value": 40}
    first_playing = threading.Event()
    both_playing = threading.Barrier(2, timeout=0.3)
    calls = {"paplay": 0}

    def fake_run(cmd, **kwargs):
        if cmd[:2] == ["pactl", "get-sink-volume"]:
            class Out:
                stdout = f"Volume: front-left: 1 /  {level['value']}% / -1 dB"
            return Out()
        if cmd[:2] == ["pactl", "set-sink-volume"]:
            level["value"] = int(cmd[3].rstrip("%"))
            return None
        if cmd[0] == "paplay":
            calls["paplay"] += 1
            order = calls["paplay"]
            first_playing.set()
            # Unserialized beeps meet here: the second one has saved the boosted level as the original.
            try:
                both_playing.wait()
            except threading.BrokenBarrierError:
                pass
            time.sleep(0.01 if order == 1 else 0.1)  # the second beep restores last
        return None

    monkeypatch.setattr(watch.subprocess, "run", fake_run)
    monkeypatch.setattr(watch, "speaker_sink", lambda cfg: "speaker")
    cfg = dict(watch.DEFAULTS)
    first = threading.Thread(target=watch.beep, args=(cfg,))
    second = threading.Thread(target=watch.beep, args=(cfg,))
    first.start()
    first_playing.wait(timeout=2)
    second.start()
    first.join()
    second.join()

    assert level["value"] == 40


class FakeHelper:
    """Stands in for notifier.py: answers Notify with a stable id and records close requests."""

    def __init__(self, *args, **kwargs):
        self.lines: queue.Queue = queue.Queue()
        self.closed: list[int] = []
        self.stdin = self
        self.stdout = iter(self.lines.get, None)

    def write(self, text: str) -> None:
        msg = json.loads(text)
        if "close" in msg:
            self.closed.append(msg["close"])
        else:
            self.lines.put(json.dumps({"req": msg["req"], "id": msg["replaces"] or 7}))

    def flush(self) -> None:
        pass


def test_a_newer_notification_outlives_the_older_close_timer(monkeypatch):
    helper = FakeHelper()
    monkeypatch.setattr(watch.subprocess, "Popen", lambda *a, **k: helper)
    monkeypatch.setattr(watch, "NOTIFY_LIFETIME", 0.2)
    notifier = watch.Notifier(on_action=lambda nid: None)

    first = notifier.notify("old", "", loud=False)
    time.sleep(0.12)
    second = notifier.notify("new", "", loud=True)
    assert second == first  # the new message replaced the old one in place

    time.sleep(0.12)  # the old message's timer has fired by now
    assert helper.closed == []

    time.sleep(0.15)  # the new message's own minute is over
    assert helper.closed == [second]


def test_quote_keeps_the_sentence_with_the_name_when_chatter_follows(monkeypatch, tmp_path):
    monkeypatch.setattr(watch, "Notifier", lambda on_action: None)
    w = watch.Watcher(session_dir=tmp_path, cfg=dict(watch.DEFAULTS), profile={})
    w.finals += [
        {"t0": 0, "t1": 26.9, "text": "Ну да, пускай остаётся. Хорошо, принято, спасибо, следующий пункт."},
        {"t0": 26.9, "t1": 29.4, "text": "Дальше перевод на конфиг сервер промоушен сервиса."},
        {"t0": 29.4, "t1": 33.4, "text": "Артём Смолонский."},
        {"t0": 34.0, "t1": 40.0, "text": "О, сейчас слышно. Да, да, слышно теперь. Готово. " * 4},
    ]
    quote = w.recent_text(29.7)

    assert "Артём Смолонский." in quote
    assert "конфиг сервер" in quote
    assert "Ну да, пускай" not in quote  # only one chunk of lead-in before the trigger
    assert len(quote) <= watch.NOTIFY_QUOTE + 1
