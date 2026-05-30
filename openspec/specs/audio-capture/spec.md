# audio-capture Specification

## Purpose
Capture a conversation as two separate, time-aligned, lossless tracks (microphone and system output), finalize them cleanly on stop, and fail safely when the capture backend is unavailable or a capture process dies early.

## Requirements

### Requirement: Dual-track lossless capture
Within a single recording session the system SHALL capture the microphone and
the system output stream into two separate, independently playable, lossless
tracks. The two tracks SHALL be time-aligned (sharing a common start) so that
playing them together reproduces the conversation.

#### Scenario: Two separate tracks produced
- **WHEN** a recording session runs and is stopped cleanly
- **THEN** the session contains one track for the microphone and one track for
  the system output
- **AND** each track is an independently playable lossless file
- **AND** the two tracks start from the same point in time

### Requirement: Clean finalization on stop
When a recording is stopped cleanly, the system SHALL finalize both tracks so
that each is a complete, valid file with no truncation of its container.

#### Scenario: Tracks valid after clean stop
- **WHEN** the user stops an active recording through the normal stop path
- **THEN** both tracks are complete and valid lossless files
- **AND** their reported duration matches the elapsed recording time

### Requirement: Capture backend availability
If the required audio-capture backend is not available, the system SHALL fail
when a recording is requested, report the cause, and leave no partial session
behind.

#### Scenario: Capture tool missing
- **WHEN** the user requests a recording and the capture backend is unavailable
- **THEN** the system reports a clear error identifying what is missing
- **AND** no session directory or active-recording state is created

### Requirement: Early capture failure handling
The system SHALL detect a capture process that fails immediately after launch
(for example, an invalid device), surface the underlying error, and not leave a
recording marked as in progress.

#### Scenario: Capture process exits immediately
- **WHEN** the capture process terminates abnormally right after starting
- **THEN** the system surfaces the capture process's error output
- **AND** the recording is not left marked as active
