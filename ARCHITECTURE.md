# NexaOS Architecture

NexaOS is Alpine Linux 3.24 (musl, OpenRC, apk) on a custom monolithic Linux
6.18 kernel, with a Wayland desktop (Hyprland, or Sway as the fallback) and a
set of Python 3 / GTK 3 apps written for it. Packages come from Alpine's
signed HTTPS repositories.

## Boot

1. **Firmware → bootloader.** The ISO is hybrid: isolinux for BIOS, a
   standalone GRUB for UEFI. GRUB waits silently for 2 s (Esc shows the
   menu). Installed disks get GRUB for both BIOS and UEFI.
2. **Kernel.** Almost everything is built in: storage, USB, the firmware
   framebuffer (simpledrm) and virtual-machine graphics, WiFi, Bluetooth,
   WireGuard and the netfilter/policy-routing pieces. The real GPU drivers
   (Intel i915 and xe, AMD amdgpu, NVIDIA nouveau) are loadable modules in
   `/lib/modules`, so a machine loads only its own and their firmware comes
   from the system disk. Modules must be signed with the key made at kernel
   build time (`MODULE_SIG_FORCE`); the kernel refuses any other.
   `regulatory.db` and the firmware of the built-in Wi-Fi and audio drivers
   are inside the initramfs, because built-in drivers ask for firmware before
   the root filesystem exists.
3. **initramfs `/init`** (busybox). On the live medium (`nexa.live` on the
   kernel command line) it loop-mounts `nexa.img` from the USB stick
   read-only and puts a 1 GB RAM overlay on top, so the live session writes
   nothing to the stick and forgets everything at shutdown. On an installed
   disk it finds the root partition and mounts it. Then `switch_root`.
4. **OpenRC.** The boot animation (`bootsplash`, a hexagon that builds itself
   and writes NEXA) runs on the framebuffer while services start, and stays
   up until the desktop's first startup command ends it
   (`nexa-boot-finish --handover`); it clears the old boot text behind it.
   `nexa-gpu` loads each display adapter's driver (udev would too, but in
   the background) before the desktop may start, so the desktop never opens
   the firmware framebuffer just as the real driver takes the screen over.
   `wifi-probe` and `bt-probe` re-offer WiFi and USB Bluetooth adapters to
   their drivers now that `/lib/firmware` is mounted. Then the firewall
   (nftables: inbound dropped except replies), iwd, bluetoothd, PipeWire.
5. **Session.** `nexa-session` logs the desktop user (uid 1000, whatever the
   installer named it) in on tty1 and runs `nexa-desktop`, which starts
   Hyprland on a real GPU (its driver is i915, xe, amdgpu, radeon or nouveau;
   all four are modules here) and Sway otherwise,
   or if Hyprland exits within 20 s. `~/.config/nexa/session` overrides it.
   Sway draws with the GPU (`WLR_RENDERER=gles2`) on those same drivers and
   with the CPU (pixman) on virtual or basic display adapters; if it can't
   start on the GPU it starts again on the CPU and remembers that for this
   machine (`~/.cache/nexa/sway-gpu-failed`) until the driver or kernel
   changes. Video is decoded on the GPU through VA-API (intel-media-driver,
   libva-intel-driver, mesa-va-gallium) where the GPU can.
   On installed systems `nexa-login-lock` asks for the password first.
6. **Timing.** `nexa-boottime` (Rust) measures each step of the boot:
   the firmware and boot loader from ACPI FPDT, then marks written to the
   kernel log (`/dev/kmsg`, kernel timestamps) by the initramfs
   (`initramfs`, `root-found`, `switch-root`), OpenRC's inittab
   (`services-done`, then `nexa-boottime collect` saves them to
   `/run/nexa-boot.json`, readable by users since `dmesg_restrict` hides the
   kernel log), `nexa-session` (`desktop-starting`), `nexa-boot-finish`
   (`desktop-drawn`) and `nexa-login-lock` (`lock-screen`). The user's own
   marks go to `$XDG_RUNTIME_DIR/nexa-boot.marks`. A few minutes after login
   `nexa-boottime save` keeps the boot in
   `~/.local/state/nexa/boot-history.jsonl` (the last 30). The Dock
   (`nexa-orbit`) times each app start from the click to its first window
   (`~/.local/state/nexa/app-starts.tsv`). Pulse's Startup tab and
   `nexa-boottime report` show all of it.

## Desktop

| Part | What it is |
|---|---|
| Bar | waybar, with the start button, clock, Deck, tray |
| `nexa-start` | Start menu: search, pinned apps, power (Super+D) |
| `nexa-deck` | Deck (C, tools-c/nexa-deck): quick settings as cards on the right: Wi-Fi, Bluetooth, sound, brightness, VPN, Quiet, now playing, notifications (Super+N; `nexa-deck wifi` opens on a card) |
| `nexa-orbit` | Orbit (C, tools-c/nexa-orbit): the app rail on the left edge; hexagon frames show running, CPU activity, in front, waiting, starting; Super+O for the keyboard |
| `nexa-hypr.so` | NexaOS's Hyprland plugin (C++, tools-cpp/nexa-hypr; built by scripts/build-cpp-tools.sh, in /usr/local/lib/nexa): windows pop in from the Orbit icon they were launched from (`hyprctl dispatch nexalaunchfrom X Y layer=NS class=CLS`), minimise into their icon and grow back out of it, and an app's last window closes toward its icon (Orbit keeps it told where the icons are: `nexaicons layer=NS CLASS:X:Y ...`, none while folded away). Loaded by `nexa-hypr-plugin` after start-up; off with `off` in ~/.config/nexa/hypr-plugin, and by itself for a Hyprland version it was loaded in when that Hyprland died |
| `nexa-lens.so` | NexaOS's glass lens (C++, tools-cpp/nexa-hypr, lens.cpp; a plugin of its own): Hyprland's blur behind Orbit's rail and Deck's cards bends near their edges, like thick glass, with a faint light along the rim. The panels say where their glass is (`nexalens layer=NS X,Y X,Y X,Y; ...`, tools-c/nexa-frost/lens.h; none while they move or close); the blurred copy behind them is drawn with the lens shader (lens-shader.hpp), everything else is Hyprland's. The shader is run in Mesa's software OpenGL ES at build time and its pixels checked. Loaded by `nexa-hypr-plugin`; `nolens` in ~/.config/nexa/hypr-plugin turns only it off, and it turns itself off for a Hyprland version if that Hyprland died with it loaded |
| `nexa-constellation` | Constellation (C, drawn inside Orbit; graph by `nexa-starmap`, Rust): the window overview, every window a star with its live picture inside (grim -T over ext-image-copy-capture, in memory only) and the picked one a larger preview, an app's windows one figure, lines between windows of one project (Super+Tab; Alt+Tab cycles windows) |
| `nexa-launchpad` | Full-screen app grid with type-to-search (Super+Space) |
| `nexa-lock` | Lock screen: starts `nexa-locker` (C, ext-session-lock), swaylock as fallback; idle lock/blank set in Settings > Power |
| `nexa-signald` + `nexa-signals` | Signals, the notifications: the service (Rust: org.freedesktop.Notifications, Quiet, muted apps, history in memory) and the tabs hanging from the bar (C); `nexa-signalctl` for Deck, the bar and Settings |

The shell panels are GTK layer-shell surfaces (namespaces `nexa-*`, which
Hyprland blurs). `common/nexa_common/compositor.py` hides the
Hyprland/Sway differences (window list, focus, minimize, wallpaper, keyboard
layout).

**Themes.** `themes.py` holds five themes (Horizon, Nebula, Aurora, Eclipse,
Daybreak) and renders them into waybar, the C parts (nexa/lock.conf), foot, Sway, Hyprland and GTK
settings, plus a palette of `@nexa_*` colours that every Nexa app's
stylesheet uses. Apps watch `~/.config/nexa/theme.json` and restyle live.
"Glass windows" makes app windows partly see-through (84% solid and blurred
on Hyprland, 94% on Sway); `titlebar.py` paints that colour once per window.

## Apps

Each app is a Python package `<dir>/nexa_<name>/` staged to
`/usr/local/lib/nexa-<name>/` with a launcher in `/usr/local/bin` and a
`.desktop` file (see `scripts/stage-*.sh`). All use the shared titlebar
(minimize, maximize, close) and theme palette.

Files, Nexa Browser, Settings, Nexa Software, NexaOS Assistant (Claude),
Nexa Pulse (task manager + system monitor, Ctrl+Shift+Esc), Editor, Nexa
Notes, Music, Calculator, Nexa Viewer, Nexa PDF, Nexa Archive, Screenshot,
Clipboard, Color Picker, Characters, Network, Volume, Power, Install NexaOS
(live only). Nexa Tasks and Nexa System Monitor are still installed but
hidden; Nexa Pulse replaces them.

**Browser** (WebKitGTK 4.1): web content runs in WebKit's bubblewrap sandbox;
history and sign-in cookies are saved per user, third-party cookies are
refused; downloads go to `~/Downloads` with live speed; private windows keep
nothing; Tor windows (`nexadark`) are private and send everything, DNS
included, through a per-user Tor on 127.0.0.1:9150 started on demand.

**Using apps for you** (`nexa-screen`, Rust, runs as the user): the
assistant reads other windows' buttons and fields through the accessibility
bus (AT-SPI) and presses or fills them by name; where a window doesn't list
them, it screenshots that window and Nexa Mind's vision model (UGround) says
where to click. Password fields are never read or typed into, nothing
happens while the screen is locked, Super+Escape stops it, and the assistant
asks first before anything that deletes, buys or sends. While it works,
`nexa-presence` (C, tools-c/nexa-presence, a click-through layer-shell
overlay started by nexa-screen) draws a border round the screen, a label
saying which app it is using, and its own pointer gliding to each element
before it is pressed. Sway only. Details:
docs/NEXA_MIND.md, "Using apps as built".

## Privileges

The desktop user is not root. Root-level actions go through small helper
programs, each run with `doas` and each accepting one JSON request on stdin,
checking every field, and touching only what it is for:

| Helper | Does | Password on installed systems |
|---|---|---|
| `nexa-software-helper` | install/remove Alpine packages | yes |
| `nexa-install-helper` | install `.nexa` app bundles | yes |
| `nexa-ai-control-helper` | the assistant's system actions | yes |
| `nexa-settings-helper` | hostname, time zone, assistant config, VPN tunnels, Bluetooth rfkill | no |
| `nexa-power-helper` | suspend, reboot, power off | no |
| `nexa-mount-helper` | mount/unmount USB drives | no |
| `nexa-setup-helper` | partition and install to a disk | live USB only; removed by the installer |

`common/nexa_common/elevate.py` runs a helper with `doas -n` and, when doas
wants a password, asks for it in a dialog (`askpass.py`) and passes it to
doas through a pseudo-terminal. The installer rewrites `/etc/doas.conf` on
the new system accordingly (`harden_privileges`).

**VPN.** Settings > VPN imports WireGuard `.conf` files through the settings
helper, which refuses `PreUp`/`PostUp`/`PreDown`/`PostDown` (wg-quick would
run them as root) and any unknown setting, stores tunnels in
`/etc/wireguard` (root only), runs one at a time with `wg-quick`, and applies
and restores the tunnel's DNS itself.

**Bluetooth.** Settings > Bluetooth talks to BlueZ over D-Bus (allowed for
local users by BlueZ's policy) and registers a pairing agent that shows or
asks for codes; only lifting an rfkill block goes through the helper.

## Hardening

- nftables: inbound traffic dropped unless it answers something we sent
- sysctl: `kptr_restrict=2`, `dmesg_restrict`, no ICMP redirects, rp_filter,
  SYN cookies, protected symlinks/hardlinks
- sshd installed but off
- password for package installs and assistant actions; lock screen after
  every boot on installed systems
- browser content sandboxed (bubblewrap); WebRTC and DNS prefetching off

See `docs/HARDENING.md` for the plan beyond this (AppArmor, signed boot).

## Installer

`installer-os` (live USB only) asks for disk, username, password, host name,
time zone and keyboard, then (`common/nexa_common/diskinstall.py`):
GPT with an EFI partition and an ext4 root, copies the running system minus
mounts, installs the kernel and GRUB for BIOS and UEFI, renames the account
(uid stays 1000), sets the password, hardens doas, and turns on the startup
lock. Wi-Fi networks joined in the live session come along.
