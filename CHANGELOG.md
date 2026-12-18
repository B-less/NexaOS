# Changelog

## Unreleased

### Base
- GPU drivers (Intel i915 and xe, AMD amdgpu, NVIDIA nouveau) are signed
  loadable modules: each machine loads only its own, with firmware from the
  system disk, so NVIDIA and Intel Lunar Lake+ graphics get their real
  driver. The kernel refuses unsigned modules. `nexa-gpu` loads the driver
  before the desktop starts.
- The initramfs no longer carries GPU firmware (up to ~27 MB less for GRUB
  to read on AMD machines).

### Desktop
- Sway (the desktop when Hyprland isn't used) draws with the GPU on Intel,
  AMD and NVIDIA (nouveau) graphics instead of always with the CPU. If the
  GPU can't start it, it starts on the CPU and remembers that for the
  machine until the driver or kernel changes.
- Video is decoded on the GPU (VA-API drivers for Intel, AMD and NVIDIA) in
  Media and the Browser, where the hardware supports the format.
- Startup timing: Nexa Pulse has a Startup tab showing how long this boot
  took, step by step (the PC's own start-up, boot loader, kernel, finding
  the system, services, desktop, lock screen), recent boots, and how long
  each app takes to open from the Dock, first and later starts.
  `nexa-boottime report` prints the same.

### Apps
- Nexa AI answers faster: replies stream in word by word (on-device and
  Claude), and file results reach the model as short text instead of
  indented JSON, so on the on-device model the answer about a 41-file
  folder starts after ~20 s instead of ~85 s. Slips like `~Downloads`,
  `/Downloads` and searching from `/` now mean the home folders.

- Nexa AI can use other apps for you: it reads a window's buttons,
  switches, dropdowns, sliders and fields by name and presses, chooses or
  fills them (about 50 ms to read Settings). For web pages and apps that
  don't list their buttons, an optional on-device vision model (UGround,
  2.3 GB, Settings > Assistant > Using apps) finds what to click from a
  screenshot of that window, about 15 s per click on a 4-core CPU. It asks
  first before anything that deletes, buys or sends, never reads or types
  passwords, does nothing while the screen is locked, and Super+Escape
  stops it. Sway only for now.
- You can watch Nexa AI use an app: a border in the accent colour runs
  round the screen with "Nexa AI is using <app> · Super+Escape to stop",
  and Nexa's own pointer glides to each button before it is pressed and
  outlines it. Your own mouse and keyboard keep working underneath, the
  overlay never appears in the screenshots the vision model sees, and it
  goes when the answer is finished or at Super+Escape.
- Nexa AI has a second safety check: `nexa-guard`, a tiny on-device model
  (~0.5 MB) that recognises when an action would delete data, spend money,
  send a message to others or change a security setting, from its wording
  rather than single keywords. It asks before such an action when the model
  OR the existing word list says risky, so it only ever adds caution (and a
  phone with MicroBrain off still has the word list). Catches "get rid of my
  files", "move to bin", "place the order", a button named "Discard all".
- "Open the Trash" from Nexa AI, the search or Settings opens the Trash in
  Files again, instead of an error about a folder called "/trash:".
  "Open recent files", "show my starred files" and "open the photos
  folder" are now quick commands too.
- Nexa AI does plain commands at once ("turn down the volume", "open
  Downloads", "lock the screen") with MicroBrain's tiny command model,
  without the language model: about 60 ms instead of 6-39 s with the
  on-device model, which also got some of them wrong. It works even with
  no language model installed. Anything more (two requests, questions,
  summarising, deleting) still goes to the language model. Plan:
  docs/SMALL_MODELS_PLAN.md.
- Settings > Assistant: the Voice rows and their labels are readable on
  the dark theme (they were nearly invisible).

## 3.2.0 (2026-10-12)

Everything since the 3.1.0 import. Tested in QEMU (BIOS and UEFI); the
first real-hardware boot (HP EliteBook 840 G6) worked for USB boot, Wi-Fi
and sound with an earlier build. Bluetooth and Hyprland still need a
real-hardware test.

### Base
- Alpine 3.24.2 (3.19 is end-of-life); Linux 6.18.33, monolithic, with
  real-hardware drivers: Intel and AMD graphics, Intel/Realtek/MediaTek/
  Atheros/Broadcom Wi-Fi, USB Bluetooth, WireGuard; GPU firmware in the
  initramfs. (NVIDIA and Intel Lunar Lake+ graphics use the basic display
  driver for now.)
- Hybrid ISO for Rufus/dd: BIOS and UEFI, silent GRUB (Esc for the menu)
  with diagnostic entries.
- Boot animation: a hexagon builds itself, a light beam writes NEXA, the
  hexagon becomes the progress loader.

### Desktop
- Hyprland session with animations, blur and rounded corners on machines
  with a real GPU; Sway otherwise, or if Hyprland fails to start.
- Top bar, start menu (Super+D), Control Centre (Super+N), Dock with
  magnification, Launchpad (Super+Space), notifications with Do Not Disturb.
- Five themes (Horizon, Nebula, Aurora, Eclipse, Daybreak) that every app
  follows live; glass (see-through) app windows; adjustable bar/panel
  transparency; wallpaper gallery and your own pictures.
- Display fixes across the apps: dialogs, cursor, minimize/maximize, sizing.

### Apps
- **Nexa Pulse** (Ctrl+Shift+Esc): open apps and processes with search, End
  task and Force quit; live CPU, memory, disk and network graphs. Replaces
  Nexa Tasks and Nexa System Monitor.
- **Nexa Browser**: history with address-bar suggestions, saved sign-ins,
  third-party cookies blocked, download manager with live speed and time
  left, private windows (Ctrl+Shift+N), Tor windows (`nexadark`).
- **Settings**: Bluetooth (pair, connect, forget), VPN (WireGuard files),
  Personalization, password-at-startup switch.
- **NexaOS Assistant**: current Claude model, handles refusals and cut-off
  replies.

### Security
- Password needed for package installs and the assistant's system actions
  on installed systems; installed systems start at the lock screen.
- Browser pages run in a sandbox; WebRTC and DNS prefetching off.
- Firewall drops unsolicited inbound traffic; kernel and network sysctl
  hardening; SSH off.
- Fixed a hole where a `.nexa` package could replace root helpers or system
  commands (package names were used as paths by a root helper).
- VPN files that would run commands as root are refused.
- Plan for the next steps: docs/HARDENING.md.

### Installer
- Choose your username and password; disk installs boot via GRUB on both
  BIOS and UEFI; Wi-Fi networks from the live session carry over.

### Build and tests
- `make refresh` (rebuild image and ISO in ~5 min), `make test` (15 suites),
  QEMU live-boot and install-cycle tests, headless app screenshots.
- Old one-off scripts moved to `legacy/`.
