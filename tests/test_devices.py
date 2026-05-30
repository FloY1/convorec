"""Tests for pactl parsing and device resolution (pure functions)."""

import pytest

from convorec import devices

# A trimmed but realistic ``pactl list sources`` sample: one monitor source
# (system output) and one regular microphone source.
LIST_SOURCES = """\
Source #8448
\tState: SUSPENDED
\tName: alsa_output.usb-Razer_Nommo-02.analog-stereo.monitor
\tDescription: Monitor of Nommo Chroma Analog Stereo
\tDriver: PipeWire
\tMonitor of Sink: alsa_output.usb-Razer_Nommo-02.analog-stereo
\tProperties:
\t\tdevice.class = "monitor"
Source #8449
\tState: RUNNING
\tName: alsa_input.usb-SteelSeries_Arctis_7-00.mono-fallback
\tDescription: Arctis 7 Mono
\tDriver: PipeWire
\tMonitor of Sink: n/a
\tProperties:
\t\tdevice.class = "sound"
"""


def test_parse_default_strips_whitespace():
    assert devices.parse_default("alsa_input.foo\n") == "alsa_input.foo"


def test_parse_sources_returns_all_sources():
    sources = devices.parse_sources(LIST_SOURCES)
    assert [s.name for s in sources] == [
        "alsa_output.usb-Razer_Nommo-02.analog-stereo.monitor",
        "alsa_input.usb-SteelSeries_Arctis_7-00.mono-fallback",
    ]


def test_parse_sources_captures_description():
    sources = devices.parse_sources(LIST_SOURCES)
    assert sources[1].description == "Arctis 7 Mono"


def test_parse_sources_flags_monitor_sources():
    sources = devices.parse_sources(LIST_SOURCES)
    monitor, mic = sources
    assert monitor.is_monitor is True
    assert monitor.monitor_of_sink == "alsa_output.usb-Razer_Nommo-02.analog-stereo"
    assert mic.is_monitor is False
    assert mic.monitor_of_sink is None


def test_parse_sources_empty_text():
    assert devices.parse_sources("") == []


# --- resolution helpers ---------------------------------------------------

SOURCES = [
    devices.Source(
        "alsa_output.dock.analog-stereo.monitor",
        "Monitor of Dock",
        monitor_of_sink="alsa_output.dock.analog-stereo",
    ),
    devices.Source("alsa_input.mic.mono", "USB Mic", monitor_of_sink=None),
]


def test_monitor_for_sink_uses_sink_monitor():
    assert (
        devices.monitor_for_sink("alsa_output.dock.analog-stereo", SOURCES)
        == "alsa_output.dock.analog-stereo.monitor"
    )


def test_monitor_for_sink_falls_back_to_first_monitor():
    # The default sink has no matching ``.monitor`` source; fall back.
    chosen = devices.monitor_for_sink("alsa_output.nonexistent", SOURCES)
    assert chosen == "alsa_output.dock.analog-stereo.monitor"


def test_monitor_for_sink_raises_when_no_monitor_exists():
    mic_only = [devices.Source("alsa_input.mic.mono", "USB Mic")]
    with pytest.raises(devices.DeviceError):
        devices.monitor_for_sink("alsa_output.dock", mic_only)


def test_resolve_override_accepts_known_source():
    assert devices.resolve_override("alsa_input.mic.mono", SOURCES) == "alsa_input.mic.mono"


def test_resolve_override_rejects_unknown_source():
    with pytest.raises(devices.DeviceError) as exc:
        devices.resolve_override("does.not.exist", SOURCES)
    msg = str(exc.value)
    assert "does.not.exist" in msg
    assert "devices" in msg


def test_default_mic_wraps_pactl(monkeypatch):
    monkeypatch.setattr(devices, "_pactl", lambda *a: "alsa_input.mic.mono\n")
    assert devices.default_mic() == "alsa_input.mic.mono"


def test_list_devices_parses_pactl_output(monkeypatch):
    monkeypatch.setattr(devices, "_pactl", lambda *a: LIST_SOURCES)
    names = [s.name for s in devices.list_devices()]
    assert "alsa_input.usb-SteelSeries_Arctis_7-00.mono-fallback" in names


def test_default_system_resolves_monitor(monkeypatch):
    def fake_pactl(*args):
        if args == ("get-default-sink",):
            return "alsa_output.dock.analog-stereo\n"
        if args == ("list", "sources"):
            return LIST_SOURCES.replace(
                "alsa_output.usb-Razer_Nommo-02.analog-stereo",
                "alsa_output.dock.analog-stereo",
            )
        raise AssertionError(args)

    monkeypatch.setattr(devices, "_pactl", fake_pactl)
    assert devices.default_system() == "alsa_output.dock.analog-stereo.monitor"
