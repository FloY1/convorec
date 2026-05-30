"""Device discovery via ``pactl``.

The parsing logic is pure (operates on captured ``pactl`` text) so it can be
unit-tested without a running audio server. Thin wrappers shell out to
``pactl`` and feed their output through the parsers.
"""

from __future__ import annotations

import subprocess
from dataclasses import dataclass


class DeviceError(Exception):
    """Raised when a requested device cannot be resolved."""


@dataclass(frozen=True)
class Source:
    """A capturable PulseAudio source."""

    name: str
    description: str
    monitor_of_sink: str | None = None

    @property
    def is_monitor(self) -> bool:
        return self.monitor_of_sink is not None


def parse_default(text: str) -> str:
    """Parse the single-line output of ``pactl get-default-source|sink``."""
    return text.strip()


def parse_sources(text: str) -> list[Source]:
    """Parse ``pactl list sources`` output into :class:`Source` objects."""
    sources: list[Source] = []
    name: str | None = None
    description = ""
    monitor_of_sink: str | None = None

    def flush() -> None:
        nonlocal name, description, monitor_of_sink
        if name is not None:
            sources.append(Source(name, description, monitor_of_sink))
        name, description, monitor_of_sink = None, "", None

    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("Source #"):
            flush()
        elif line.startswith("Name:"):
            name = line[len("Name:"):].strip()
        elif line.startswith("Description:"):
            description = line[len("Description:"):].strip()
        elif line.startswith("Monitor of Sink:"):
            value = line[len("Monitor of Sink:"):].strip()
            # Non-monitor sources report "n/a" here.
            monitor_of_sink = value if value and value != "n/a" else None
    flush()
    return sources


def monitor_for_sink(sink_name: str, sources: list[Source]) -> str:
    """Resolve the system-output source for ``sink_name``.

    Prefers the sink's own ``.monitor``; falls back to the first available
    monitor source when the default sink exposes none. Raises
    :class:`DeviceError` when no monitor source exists at all.
    """
    expected = f"{sink_name}.monitor"
    names = {s.name for s in sources}
    if expected in names:
        return expected
    for source in sources:
        if source.is_monitor:
            return source.name
    raise DeviceError(
        "no system-output (monitor) source is available; run "
        "`convorec devices` to inspect what exists"
    )


def resolve_override(name: str, sources: list[Source]) -> str:
    """Validate a user-supplied ``--mic``/``--system`` against known sources."""
    if any(s.name == name for s in sources):
        return name
    raise DeviceError(
        f"unknown device {name!r}; run `convorec devices` to list available sources"
    )


def _pactl(*args: str) -> str:
    """Run ``pactl`` with ``args`` and return its stdout."""
    try:
        result = subprocess.run(
            ["pactl", *args],
            capture_output=True,
            text=True,
            check=True,
        )
    except FileNotFoundError as exc:
        raise DeviceError(
            "`pactl` not found; install pulseaudio-utils (or pipewire-pulse)"
        ) from exc
    except subprocess.CalledProcessError as exc:
        raise DeviceError(f"pactl {' '.join(args)} failed: {exc.stderr.strip()}") from exc
    return result.stdout


def list_devices() -> list[Source]:
    """List the capturable sources reported by ``pactl``."""
    return parse_sources(_pactl("list", "sources"))


def default_mic() -> str:
    """Return the system default input source name."""
    return parse_default(_pactl("get-default-source"))


def default_system() -> str:
    """Return the system-output (monitor) source for the default sink."""
    sink = parse_default(_pactl("get-default-sink"))
    return monitor_for_sink(sink, parse_sources(_pactl("list", "sources")))
