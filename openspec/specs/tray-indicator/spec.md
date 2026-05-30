# tray-indicator Specification

## Purpose
Provide a glanceable, click-to-toggle desktop tray indicator for convorec: a long-lived icon in the desktop status indicator area that reflects whether a recording is live, lets the user start or stop recording and open the recordings location from a menu, can be registered for login autostart, and degrades gracefully when the platform's indicator support is absent.

## Requirements

### Requirement: Indicator presence in the desktop tray
The system SHALL provide a tray indicator that, while running, places a single
icon in the desktop's status indicator area. The indicator SHALL run as a
long-lived foreground process that the user can launch on demand and that
remains until explicitly quit.

#### Scenario: Icon appears while the indicator runs
- **WHEN** the user launches the tray indicator on a desktop with indicator
  support
- **THEN** a single convorec icon appears in the status indicator area
- **AND** the icon remains until the user quits the indicator

#### Scenario: Quitting removes the icon
- **WHEN** the user selects Quit from the indicator menu
- **THEN** the indicator process exits
- **AND** the icon is removed from the indicator area
- **AND** any active recording continues uninterrupted

### Requirement: Icon reflects recording state
The indicator's appearance SHALL reflect whether a recording is currently
active, distinguishing the idle state from the recording state, and SHALL keep
that appearance in step with the actual recording state regardless of whether
the recording was started or stopped through the indicator or by other means.

#### Scenario: Idle appearance when nothing is recording
- **WHEN** no recording is active
- **THEN** the indicator shows its idle appearance

#### Scenario: Recording appearance while active
- **WHEN** a recording is active
- **THEN** the indicator shows its recording appearance

#### Scenario: Reflects state changed outside the indicator
- **WHEN** a recording is started or stopped by means other than the indicator
- **THEN** the indicator updates its appearance to match the new state within a
  short, bounded delay

### Requirement: Toggle recording from the menu
The indicator menu SHALL let the user start a recording when idle and stop the
active recording when one is running. Each action SHALL be offered only when it
is applicable: starting SHALL be unavailable while a recording is active, and
stopping SHALL be unavailable while idle. Starting and stopping through the
indicator SHALL produce the same recording outcome as starting and stopping by
other means, including clean finalization of the recording on stop.

#### Scenario: Start from the menu while idle
- **WHEN** the user selects Start recording while no recording is active
- **THEN** a new recording begins
- **AND** the indicator updates to its recording appearance

#### Scenario: Stop from the menu while recording
- **WHEN** the user selects Stop recording while a recording is active
- **THEN** the active recording ends and is finalized cleanly
- **AND** the indicator updates to its idle appearance

#### Scenario: Inapplicable action is not offered
- **WHEN** a recording is active
- **THEN** the Start action is unavailable
- **AND** the Stop action is available
- **WHEN** no recording is active
- **THEN** the Stop action is unavailable
- **AND** the Start action is available

### Requirement: Open the recordings location from the menu
The indicator menu SHALL let the user open the location where recordings are
stored using the desktop's default file browser.

#### Scenario: Open recordings folder
- **WHEN** the user selects Open recordings folder
- **THEN** the configured recordings location opens in the desktop file browser

### Requirement: Register the indicator for login autostart
The system SHALL provide a command that registers the tray indicator to start
automatically when the user logs in to their desktop session, so the icon is
present without manual launching. Re-running the command SHALL be safe and
SHALL leave the indicator registered exactly once.

#### Scenario: Autostart registered
- **WHEN** the user runs the install command
- **THEN** the indicator is registered to launch on the next login
- **AND** after the next login the icon appears without manual launching

#### Scenario: Re-running the install command is idempotent
- **WHEN** the user runs the install command again
- **THEN** the indicator remains registered for autostart exactly once
- **AND** no duplicate registration is created

### Requirement: Graceful degradation without desktop indicator support
The system SHALL handle the absence of the platform components required to
display a tray icon by reporting the missing prerequisite clearly and exiting
without crashing or leaving a broken icon. The install command SHALL detect the
missing prerequisite and tell the user what is needed rather than silently
failing.

#### Scenario: Launch without indicator support present
- **WHEN** the user launches the indicator but the required platform components
  are not available
- **THEN** the system reports that indicator support is missing and what is
  required
- **AND** exits without crashing

#### Scenario: Install reports missing prerequisites
- **WHEN** the user runs the install command and the required platform
  components are not available
- **THEN** the command reports what must be installed
- **AND** does not claim the indicator is ready to use
