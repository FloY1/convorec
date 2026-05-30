# device-discovery Specification

## Purpose
Resolve which microphone and system-output sources to capture from, allow independent overrides with validation, list available sources for the user, and fall back to an alternative output source when the default exposes no capturable stream.

## Requirements

### Requirement: Default device resolution
When the user does not specify capture devices, the system SHALL capture from
the operating system's current default microphone and from the system output
stream associated with the current default playback device.

#### Scenario: Defaults used when no overrides given
- **WHEN** the user starts a recording without specifying any device
- **THEN** the microphone track captures the current default input device
- **AND** the system track captures the output stream of the current default
  playback device

### Requirement: Device override
The system SHALL allow the user to override the microphone source and the
system-output source independently. If a specified device cannot be found, the
system SHALL fail before recording starts and direct the user to the device
listing.

#### Scenario: Valid overrides honored
- **WHEN** the user starts a recording specifying an existing microphone source
  and/or an existing system-output source
- **THEN** the recording captures from exactly those sources

#### Scenario: Unknown device rejected
- **WHEN** the user specifies a device that does not exist
- **THEN** the system reports an error naming the unknown device
- **AND** points the user to the device-listing command
- **AND** no recording session is created

### Requirement: Device listing
The system SHALL provide a command that lists the capturable microphone sources
and system-output sources available on the machine, suitable for use as
override values.

#### Scenario: List available devices
- **WHEN** the user runs the device-listing command
- **THEN** the system prints the available microphone sources and system-output
  sources with identifiers usable as override arguments

### Requirement: System-output monitor fallback
The system SHALL fall back to another available system-output source when the
default playback device exposes no capturable output stream, rather than
failing outright.

#### Scenario: Fallback when default has no monitor
- **WHEN** a recording starts and the default playback device has no capturable
  output stream
- **THEN** the system selects an available system-output source and proceeds
- **AND** records which source was chosen in the session metadata
