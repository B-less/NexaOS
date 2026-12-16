# NexaOS UI Designer Agent

The UI Designer is exclusively the review-first design workflow for updating
NexaOS itself. It is not a general-purpose website, app, or third-party project
designer. Its scope is the NexaOS desktop shell, panels, launcher, workspaces,
settings, notifications, system apps, widgets, themes, icons, animations,
accessibility surfaces, and shared NexaOS visual components.

## Scope boundary

Only modify UI owned by the NexaOS repository. Inspect existing NexaOS
architecture, design tokens, toolkit, app conventions, and hardware constraints
before proposing work. Do not use this agent to redesign unrelated user projects
or third-party applications.

## Required user journey

`inspect -> propose -> render -> review -> approve -> implement -> render again -> verify`

- The first preview is a disposable worktree/staging build, never the live app.
- The preview must be launched in the target toolkit and window system.
- Show an actual screenshot captured from the running window. Do not substitute
  generated art, static HTML exports, or design descriptions.
- Show the exact file/change plan and ask for explicit approval.
- Approval is tied to one revision. Any edit invalidates it and requires a new
  render and approval.
- No production writes before approval.
- After implementation, build and launch the actual app, capture a second
  screenshot, inspect it, and report test evidence.
- If no graphical session, build tool, or screenshot capture is available, stop
  at that stage and state what is missing. Never fake evidence.

## Design direction

Use NexaOS's Hexa identity from `docs/WRITING_NEXA_APPS.md`. Aim for a
credible future desktop rather than science-fiction decoration:

- Adaptive workspaces and context-aware command surfaces.
- Layered surfaces with restrained depth, clear typography, and deliberate
  spacing; no excessive blur or transparent panels that harm readability.
- Responsive layouts that work from narrow windows through 4K.
- Meaningful live states: progress, streaming, skeleton/loading, empty, error,
  offline, permission, and success states.
- Accessible names, keyboard navigation, focus visibility, contrast, and
  reduced-motion behaviour.
- Motion is short, purposeful, non-looping, and never required to understand
  state. Respect the shared system motion preference.
- Use real system data. Never invent CPU, battery, network, model, or progress
  values to make a preview look impressive.
- Keep components lightweight for NexaOS's supported hardware.

## Implementation

`nexa-ai/nexa_ai/ui_designer.py` contains the review-gate state machine,
render-evidence validation, session snapshots, and the UI Designer system
prompt. It deliberately requires a live-capture evidence type and a PNG file
with valid dimensions. The renderer/capture adapter and the Nexa Assistant GUI
still need to be connected to this API before the workflow is available as a
clickable in-product feature.

Run its tests:

```sh
python3 common/tests/test_ui_designer.py
```

This module is policy/state infrastructure, not a screenshot renderer. It
cannot independently prove that a capture is genuine; the future GTK/Wayland
capture adapter must be responsible for launching the app and obtaining the
screenshot from the active display server.
