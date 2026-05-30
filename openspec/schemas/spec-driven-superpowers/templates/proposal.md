## Why

<!-- Explain the motivation for this change. What problem does this solve? Why now? -->

## What Changes

<!-- Describe what will change. Be specific about new capabilities, modifications, or removals.
     Mark breaking changes with **BREAKING**. -->

## Prerequisites

<!-- List changes that must be complete before this one can be implemented.
     Include the step number in the current sequence (e.g., "Step 2 of 4").
     Write "None" if this change has no dependencies on other active changes. -->

## Affected modules

<!-- List convorec modules touched by this change, using names from the package layout
     (cli, devices, recorder, session, state, __main__).
     Write "None" only if the change is confined to packaging/tooling
     (pyproject.toml, tests, docs). -->

- `<module>`: <how it's affected>

## External tool usage

<!-- List the external binaries this change invokes or changes how it invokes:
     ffmpeg (capture/encode) and pactl (device discovery). Call out any change to the
     constructed ffmpeg command line or the pactl queries being parsed.
     Write "None" if no change to external-process interaction. -->

- `<tool>`: <what changes>

## State & session format impact

<!-- Note whether the change alters the on-disk contracts: the active-recording state file
     (~/.local/state/convorec/current.json) or the per-session session.json sidecar.
     These are consumed across start/stop/status and by the future transcription step,
     so a shape change must stay backward-compatible or document a migration.
     Write "None" if no format changes. -->

## Capabilities

### New Capabilities
<!-- Capabilities being introduced. Replace <name> with kebab-case identifier
     (e.g., audio-capture, session-lifecycle, device-discovery). Each creates specs/<name>/spec.md -->
- `<name>`: <brief description of what this capability covers>

### Modified Capabilities
<!-- Existing capabilities whose REQUIREMENTS are changing (not just implementation).
     Only list here if spec-level behavior changes. Each needs a delta spec file.
     Use existing spec names from openspec/specs/. Leave empty if no requirement changes. -->
- `<existing-name>`: <what requirement is changing>

## Impact

<!-- Affected code, CLI surface, dependencies, systems -->
