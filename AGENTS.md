# NexaOS: instructions for AI coding assistants

NexaOS is an Alpine Linux 3.24 based OS with a custom monolithic kernel, a
Sway/Hyprland desktop, and its own design language (Hexa). Build and test
steps: `BUILDING.md`. How it fits together: `ARCHITECTURE.md`.

## Rules that apply to all work here

- **Languages:** use what fits the job: Rust, C, C++ (Hyprland plugins
  are C++), Python or another language. Say why in the commit when it's a
  new one for the repo.
- **Root:** nothing runs as root except through the system broker
  (`nexa-brokerd`, `docs/SYSTEM_BROKER.md`). Don't add doas rules or new
  root helpers; add a checked broker action instead. Python user
  interfaces never run as root.
- **Apps** are `.nexa` packages: follow `docs/WRITING_NEXA_APPS.md`
  exactly (language, permissions, Hexa design, testing).
- **Secrets:** never commit, print or package `*.key` files. The release
  key lives only in `~/.config/nexaos-keys/` on the build machine.
- **Evidence:** don't say something works until you have built it and run
  it, and looked at the output or screenshot. Report failures plainly.
- **Look:** NexaOS has its own identity. Don't copy macOS, Windows or
  GNOME layouts, icons or wording.
- **Order:** the OS installer and bootloader work comes last.

## Where things are

- `tools/`: Rust workspace (nexa-sys, nexa-pack, nexa-mindd, nexa-tools, nexa-brokerd)
- `apps/`: .nexa apps (reference: `apps/video-player`)
- `common/nexa_common/`: shared Python UI code (themes, design tokens, clients)
- `docs/`: PACKAGES, WRITING_NEXA_APPS, SYSTEM_BROKER, NEXA_MIND, HARDENING, ROADMAP
- Tests: `make test` (Python), `make test-native` (Rust), `scripts/test-live-boot.py` (ISO in QEMU)
