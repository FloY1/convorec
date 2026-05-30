# session-lifecycle Specification

## Purpose
Govern the lifecycle of a recording session: enforce a single active session, start and stop recordings with timestamped names and summaries, report status, carry self-describing metadata, recover from stale recordings, and honor a configurable output location.

## Requirements

### Requirement: Single active session
The system SHALL allow at most one recording session to be active at a time.
Starting a recording while one is already active SHALL be refused without
disturbing the running recording.

#### Scenario: Start refused while recording
- **WHEN** the user starts a recording and a recording is already active
- **THEN** the system refuses to start a second recording
- **AND** reports the status of the already-active recording
- **AND** the active recording continues uninterrupted

### Requirement: Start a recording session
Starting a recording SHALL create a new session whose name always includes the
session start date and time, with an optional user-supplied label appended. The
session SHALL be marked as in progress from the moment it starts.

#### Scenario: Session created with timestamped name
- **WHEN** the user starts a recording without a label
- **THEN** a new session is created whose name contains the start date and time
- **AND** the session is marked as recording in progress

#### Scenario: Optional label appended
- **WHEN** the user starts a recording and supplies a label
- **THEN** the session name contains the start date and time followed by the
  label

### Requirement: Stop a recording session
Stopping SHALL end the active recording, record its end time and total duration,
and report a summary of the result. Stopping when no recording is active SHALL
be refused gracefully.

#### Scenario: Active recording stopped
- **WHEN** the user stops an active recording
- **THEN** the recording ends and is marked completed
- **AND** the end time and total duration are recorded
- **AND** the system reports a summary including the session location and
  duration

#### Scenario: Stop with nothing recording
- **WHEN** the user stops and no recording is active
- **THEN** the system reports that there is no active recording
- **AND** exits with a non-success status

### Requirement: Status reporting
The system SHALL report whether a recording is currently active and, if so,
which session it is and how long it has been running.

#### Scenario: Status while recording
- **WHEN** the user requests status during an active recording
- **THEN** the system reports that a recording is active, identifies the
  session, and reports the elapsed time

#### Scenario: Status while idle
- **WHEN** the user requests status and no recording is active
- **THEN** the system reports that no recording is active

### Requirement: Self-describing session metadata
Each session SHALL carry a self-describing metadata record sufficient for a
later processing step to consume it without inspecting the audio files. The
record SHALL include a metadata schema version, the version of the tool that
produced it, the session timestamps and duration, the session status, and, for
each track, its role (microphone or system output), its location within the
session, the source device it was captured from, and its time offset relative
to the session start.

#### Scenario: Metadata describes a completed session
- **WHEN** a session has been recorded and stopped cleanly
- **THEN** its metadata record states status completed with start time, end
  time, and duration
- **AND** lists each track with its role, location, source device, and offset
- **AND** includes the metadata schema version and the producing tool version

### Requirement: Stale recording recovery
The system SHALL treat a session as interrupted when it is marked in progress
but its capture process is no longer running, and SHALL not consider a recording
active in that case.

#### Scenario: Recover from a dead capture process
- **WHEN** a session is marked in progress but its capture process no longer
  exists
- **THEN** the system treats the session as interrupted
- **AND** reports that no recording is currently active
- **AND** allows a new recording to be started

### Requirement: Configurable output location
Sessions SHALL be written under a default recordings location, and the user
SHALL be able to override that location.

#### Scenario: Default location used
- **WHEN** the user starts a recording without overriding the output location
- **THEN** the session is created under the default recordings location

#### Scenario: Output location overridden
- **WHEN** the user overrides the output location
- **THEN** the session is created under the specified location
