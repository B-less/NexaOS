# Nexa Mobile: NexaOS on phones (plan, 2026-10-25)

How NexaOS gets onto phones: the base, the first phones, the touch shell,
calls and messages, battery, security, apps, and phases. A plan only: the PC
system comes first, and (AGENTS.md) the installer last.

## 1. The base: Alpine on phones already exists

NexaOS is Alpine Linux underneath, and so is **postmarketOS**, the largest
project putting mainline Linux on phones: 723 device models supported as of
February 2026, its 25.12 release on Alpine 3.23
([Wikipedia](https://en.wikipedia.org/wiki/PostmarketOS),
[AlternativeTo](https://alternativeto.net/news/2025/12/postmarketos-25-12-brings-alpine-3-23-base-gnome-49-plasma-mobile-6-5-and-kernel-updates)).
Devices are graded *main* (reliable for what the phone is for: calls, SMS,
data, Wi-Fi, Bluetooth), *community* and *testing*
([device categories](https://docs.postmarketos.org/pmaports/main/packaging/device-categorization.html)).
New phones start in *testing*: the Fairphone 6 was added in 2025 with Wi-Fi,
cellular and camera not working yet
([AlternativeTo](https://alternativeto.net/news/2025/8/postmarketos-adds-fairphone-6-iphone-x-major-apple-and-vr-support)).

**Decision: mainline Linux, built on postmarketOS's device ports.** The other
road is Droidian or Ubuntu Touch, which run the phone's own Android drivers
through Halium/libhybris. It makes more hardware work today, but depends on
closed drivers and a kernel that stops getting updates when the maker drops
the phone; KDE's Plasma Mobile moved away from it
([Liliputing](https://liliputing.com/mobile-linux-distributions/),
[discussion](https://scribe.disroot.org/post/13095/45575),
[Lemmy](https://lemmy.imagisphe.re/post/1851664/4866458)). NexaOS's rules
(open, Rust/C, security first, everything checked) fit mainline; Halium can
be looked at later only for phones mainline can't reach.

**The fastest real start:** NexaOS becomes a postmarketOS *UI*
(`postmarketos-ui-nexa`): one package that pulls in the Nexa shell, apps and
services. postmarketOS builds the image for any supported phone with its
kernel, firmware and boot tooling; NexaOS supplies everything you see and use.
Later NexaOS can build its own images from the same device packages.

## 2. First phones (and how we test)

| Device | Why | Role |
|---|---|---|
| **OnePlus 6 / 6T** (Snapdragon 845, used ~$80-120) | one of the best-supported mainline Qualcomm phones: GPU (freedreno), modem, Wi-Fi, calls | the reference phone, like the HP EliteBook for PCs |
| **Google Pixel 3a** | common, cheap, well documented | second phone |
| **PinePhone / PinePhone Pro** | designed for Linux, open hardware | development board (slow, but nothing hidden) |
| **QEMU aarch64 (virt)** | no hardware | every-commit tests, like the live-boot test today |

Whether a phone is ready is decided from its postmarketOS wiki page (calls,
modem, camera, suspend), not assumed.

## 3. The touch shell (works the way an iPhone does, in Nexa's own dress)

The compositor: Sway, which NexaOS already ships and tests (**phoc**, built
for phones, stays an option for P1 if rotation or blanking needs it); the Nexa shell parts are
layer-shell clients, as on the PC (the Dock, Nexus, the For you card and the
drives layer already are). On top:

- **Phone or PC?** An upright, tall screen means a phone. The phone image says
  so itself (`/etc/nexa/phone`), whatever the screen; in a virtual machine,
  whose screen follows the window, it also sets its own 720x1440.
- **Home.** Pages of hexagon icons, four across, each with its name under it;
  a clock and a date widget on the first page; the four apps used most in a
  glass dock. In the dock's middle is the **Nexa Core**, NexaOS's mark (the
  hexagon with a ring and a dot, as at start-up): tap it to search, hold it
  for Nexa AI. It also draws itself over the lock screen's date, and turns
  while an app opens (`nexa_core()` in `tools-c/nexa-hive/sky.h`). Swipe sideways for the next page, down
  for quick settings. Hold an icon to keep its app at the front, close it, or
  change the icons' size.
- **Boot animation.** A light; the Nexa Core draws itself round it; the sky of
  the hour comes up with a honeycomb of colours; the Core's ring fills while
  the phone starts, without words; then the comb fades and the Core goes up to
  its place on the lock screen. The PC keeps its own animation.
- **Lock screen.** The date over a large clock, notifications as glass cards
  by the thumb, and the sky's lights drifting slowly behind them (still with
  Reduce motion, on the last 20 % of the battery and while the screen is off).
- **Status bar** (time, signal, Wi-Fi, battery) and, swiped down, **quick
  settings**: Wi-Fi, mobile data, Bluetooth, airplane, flashlight,
  brightness, rotation lock, Do not disturb. Glass, edge-lit, the theme's
  colours.
- **Gestures:** swipe up home, swipe up and hold for open apps (cards),
  swipe from the edge to go back. **Lock screen** with notifications and
  the clock; PIN or password; fingerprint where the phone's sensor has a
  mainline driver.
- **On-screen keyboard**: an existing Wayland input-method keyboard first
  (squeekboard or stevia), themed; a Nexa keyboard (Rust, with word
  suggestions from the on-device model) later.
- **Its own look, not the PC's** (December 2026): no bar, Orbit, window
  buttons or wallpaper. By the owner's decision later that month the phone
  follows the way iOS is laid out: dock, pages, a bar at the bottom edge,
  quick settings as panes, settings in grouped cards. What it's made of
  stays NexaOS's own: the icons, Inter, the sky and its colours, the words.
  Apple's fonts, symbols, icons and names are never used.

## 4. Phone things the PC never needed

| Need | How |
|---|---|
| Calls and SMS | ModemManager (+ eg25-manager on PinePhone), added to the image with the first real phone. Nexa Phone and Messages (`phone-apps/`) are built and tested against a pretend modem; without a modem they say so. **Emergency calls are tested on every release** |
| Mobile data | ModemManager + iwd/NetworkManager-free plumbing in the broker (APN settings in Settings) |
| Wake on a call | suspend with the modem allowed to wake the phone; nexa-kerneld learns phone power states |
| Battery | goal: a day of normal use. Measured per release (screen on, suspended, on a call). nexa-kerneld's power steering, Nexa Patterns warming apps you are about to open |
| Camera | Nexa Camera (`phone-apps/`) takes photos and films from any V4L2 camera; libcamera for the reference phone's sensors comes with P1 |
| Rotation, proximity, light | iio-sensor-proxy; the screen turns off at your ear during calls |
| Notifications | mako-like daemon from the PC, with a phone layout |

## 5. Security and privacy (same rules as the PC)

- Every root action through **nexa-brokerd**; apps confined by **nexa-run**
  (Landlock) with the same `.nexa` permissions, plus `phone`, `sms`,
  `contacts`, `location` (already in the list), `camera`.
- **Disk encryption on by default** (a phone gets lost): see "Encryption"
  below; later bound to hardware where the phone allows.
- Signed images and A/B updates (TODO I6). A phone must never be bricked by
  an update.
- Nexa Mind stays on the phone (a smaller model; nothing sent anywhere).

### Encryption, as built (December 2026)

- The disk has two partitions for what is kept. `nexa-saved` (ext4, readable
  by the start menu) holds only updates and how the PIN screen looks: the
  clock's style, the sky, the time zone. `nexa-private` (LUKS2, AES-XTS)
  holds `/home` and every changed system file, so also accounts, Wi-Fi
  passwords and apps. The system itself is the same on every phone and isn't
  secret.
- **A new phone** makes the encrypted partition at its first start with a
  random key, kept in `nexaos/open.key` on `nexa-saved`, so it starts without
  asking. That protects nothing yet; the first setup offers a PIN.
- **Setting or changing the PIN** (nexa-brokerd, `private.rs`) adds it as a key
  of the partition (argon2id, 256 MB, about a second), changes the account's
  password, then removes the old key and `open.key`. If something fails in
  between, the old PIN still works.
- **At start**, `power/nexa-open-private`, run by the initramfs inside the
  system about to start, asks for the PIN on the screen (`nexa-locker --disk`,
  the lock screen's own pad drawn straight on the framebuffer), and the lock
  screen doesn't ask again that time.
- A disk made before this has no `nexa-private` and stays as it was.
- **Limits, to be honest about.** Without a security chip to slow it down,
  someone with the phone's disk can try PINs on their own computers: four
  digits hold them up for hours, not years. A longer PIN or a password is what
  protects. There's no way back in without it. Calls, alarms and emergency
  calls work only after the first unlock, because nothing has started yet.

## 6. Apps

- **The phone's own apps** (`phone-apps/`, December 2026): Phone, Contacts,
  Messages, Clock, Calendar, Camera, Recorder, Weather, Maps and Android Apps. All but Phone, Android Apps and
  Messages are on the PC too. They share one private SQLite file
  (`~/.local/share/nexa-pocket/pocket.db`), so the keypad knows your people
  and the Calendar their birthdays. **nexa-remind** runs in the background:
  it rings alarms and the timer, shows reminders, takes texts and calls and
  keeps the call list. A ring sounds while the phone is locked, but it is
  stopped after unlocking. Tests: `scripts/test-pocket-apps.sh`.
  Calls and alarms also show on the **lock screen**, which draws them itself
  and talks to nexa-remind over a socket (`nexa_pocket/desk.py`,
  `tools-c/nexa-locker/desk.h`): answer, decline, hang up, stop, 9 more
  minutes, all without unlocking. **Emergency** on the PIN pad calls 112 and
  the other numbers in `telephony.EMERGENCY` (and those the SIM names), and
  no others. Tested by `scripts/test-phone-calls.sh` with the pretend modem;
  a real network, and a SIM that is locked, must be tried on the first real
  phone.
  Still to come: waking a suspended phone for an alarm, picture messages.
- **Maps** (`phone-apps/nexa_maps`): the map, places by name, saved places and
  the way there by car, from OpenStreetMap's servers and OSRM's
  (router.project-osrm.org). What was looked at is kept and works without
  internet. Those servers are run by volunteers for light use and the app
  keeps to their rules (`world.py`); before NexaOS has many users it needs map
  servers of its own (`NEXA_MAPS_TILES`, `_PLACES`, `_ROUTES`). They learn
  which places you look at. No GPS yet: you say where you start; "where am I"
  and spoken directions come with the first real phone. Other apps open it
  with `geo:` addresses; Contacts does for an address.
- **Nexa Browser** says it is a phone, so sites send their phone page; one
  that is still too wide is shown smaller ("PC pages" in the menu asks for
  the other). `scripts/test-phone-browser.sh`.
- **Backup** is also under Settings > Storage.
- The Terminal isn't on the phone's home or in its search.
- **The Store on a phone** has the apps from `apps/` with a phone layout
  (`MOBILE_STORE_APPS` in build.conf, built for aarch64 by
  `NEXA_ARCH=aarch64 sh scripts/build-apps.sh`): Mail, Backup, Video Player
  and Focus Timer. Mail and Backup come installed (`MOBILE_APPS`), put there
  by the system broker like any other, so they can be removed. (The broker
  works only behind the kernel's Landlock, so while the image is made the
  building computer's own copy of it runs, not an imitated ARM one.) The online
  catalogue has the PC's apps, so a phone doesn't list it yet.
- **C and NexaLang apps** get the phone's look from `nexalang/src/phone_ui.h`,
  the counterpart of phone.py: the title and its arrow, the swipe back,
  sliding a list with the finger, a page for choosing a file.
- NexaOS's own apps must already work at 360 px wide (WRITING_NEXA_APPS.md):
  each is checked in a phone-sized headless test (portrait 360x780, touch
  events) and given a one-column layout where it doesn't fit.
- Rust tools cross-compile to `aarch64-unknown-linux-musl` (the build
  container gains the target); C tools build in an aarch64 Alpine container.

## 6b. PC and phone together

**Nexa Link** (docs/NEXA_LINK.md): once paired, the PC and the phone connect
by themselves: notifications, calls and texts on the PC, files, find my
phone. Encrypted, no cloud, every feature a separate permission.

## 7. Phases

| Phase | What | Done when |
|---|---|---|
| **P0 Port** | aarch64 builds of every Rust/C tool and the Python apps; `postmarketos-ui-nexa` package; image for QEMU aarch64 | the NexaOS desktop starts in QEMU aarch64 (test-live-boot for arm) |
| **P1 Reference phone** | OnePlus 6 image: boots, Wi-Fi, touch, the shell, rotation, on-screen keyboard | screenshots from the phone; apps open and work by touch |
| **P2 Phone shell** | home, status bar, quick settings, gestures, lock screen, notifications | daily-use checklist on the phone |
| **P3 Calls and messages** | modem, calls, SMS, mobile data, emergency calls, wake on call | a day with a SIM: calls in and out, texts, data |
| **P4 Battery and sensors** | suspend that lasts, proximity, light, measured battery life | a full day on one charge, measured |
| **P5 Apps** | every Nexa app adapted to phone size; Store with aarch64 packages; Camera | the app checklist at 360 px |
| **P6 Release** | encrypted by default, signed A/B updates, a flashing guide (and a `nexa-flash` tool, Rust, around fastboot) | someone else installs it from the guide |

### P0 as built

`sh scripts/build-mobile.sh` makes `dist/mobile/NexaOS-Mobile-<version>.qcow2`,
a disk any aarch64 UEFI starts; `sh scripts/run-mobile.sh` starts it in QEMU
with a phone-shaped screen, and `python3 scripts/test-mobile-boot.py` starts
it and checks it. GitHub builds and checks it on an ARM runner
(`.github/workflows/build-mobile.yml`). `scripts/mobile/start-nexaos-mobile.bat`
starts it on Windows.

- **One set of build scripts.** `NEXA_ARCH=aarch64` (scripts/arch.sh) picks the
  containers and puts everything in `build/aarch64/`.
- **Kernel:** NexaOS's own (`kernel.config.mobile.*`, built by
  `scripts/build-mobile-kernel.sh`), only for QEMU. It began as Alpine's
  `linux-virt` and has what Android apps need, which none of Alpine's has
  (docs/ANDROID_APPS_PLAN.md). Phones get postmarketOS's kernel for their
  model (P1).
- **Packages:** build.conf's lists, minus `MOBILE_PACKAGES_DROP`.
- **The disk** (`scripts/mobile-disk.sh`) is GRUB, a NexaOS that is never
  written to, and a partition for files and settings, which grows to 10 GB.
  The same as a PC started from the installer's disk, so updates work the same
  way: a signed download, kept beside the one that works, and back to that by
  itself when it doesn't start (docs/UPDATES.md, "Phones").
- **Security that was only on PCs now works on ARM too:** the filter that
  keeps apps without the network permission from opening UDP and raw sockets
  (tools/nexa-sys/src/sandbox.rs). On a processor it wasn't written for, apps
  now refuse to start instead of running without it.
- **Not yet:** the `postmarketos-ui-nexa` package is for P1, when there is a
  phone.
- **What QEMU can't show:** calls, camera, battery life, the phone's own
  graphics. Those need a real phone.

### P2 as built (in QEMU)

- **nexa-hive** (tools-c/nexa-hive, C) is the whole interface: the home, the
  status line, the Cell (tap: home; up: open apps; sideways: next app; hold:
  Nexa AI), the pull-down sheet, notifications as they arrive. Each app has a
  workspace of its own and fills the screen. Icons come in three sizes (hold
  one: 5, 4 or 3 across; kept in `~/.config/nexa/phone-tiles`).
- **The apps** are the same programs with a layout of their own
  (common/nexa_common/phone.py): a large title with an arrow back, side lists
  as a row of pills or as the first page, the actions at the bottom, rows as
  tall as a finger, the colours of the home's night sky (`PHONE_THEME`).
  Whatever is still wider than the screen is folded until it fits.
- **Settings** has a list of its own (settings-app/nexa_settings/phone_pages.py)
  with a search over it. Left out: Overview, Personalization, Layers, Magic
  Layer, Mouse & Touchpad, System, Users, Startup, and the screen's resolution,
  rate and place. Added: Home screen, Screen lock, Battery, Storage, Keyboard,
  Date & time, About phone, brightness, and airplane mode. The PC's names still
  open the page that took over (`nexa-settings power`: Battery). What is chosen
  goes to `~/.config/nexa` (common/nexa_common/phoneconf.py); nexa-hive watches
  that folder and follows at once.
- **The boot animation** is bootsplash built with `NEXA_PHONE`
  (`bootsplash-phone.h`), from the initramfs until Sway has the screen;
  nexa-bootframe then holds its last picture until nexa-locker plays the end
  of it (`draw_phone_boot` in phone.h). All three draw from
  `tools-c/nexa-hive/scene.h`, so they match. See it without a phone:
  `bootsplash --preview 720 1440 SECONDS PERCENT FILE.ppm 0-3` (dawn, day,
  dusk, night) and `NEXA_PHONE=1 nexa-locker --preview 720 1440 FILE.png boot:0.6`.
- **The lock screen** is nexa-locker with a phone layout (phone.h): slide up
  to open; an account with a password gets hexagon PIN keys or letters.
- **The session:** `nexa-desktop` sees a phone's screen, sets `NEXA_PHONE=1`
  and always starts Sway; `nexa-on pc|phone COMMAND` in Sway's config starts
  each part only where it belongs. Apps leave out their window buttons.
- **On-screen keyboard:** wvkbd in NexaOS's colours. It opens by itself
  while a text field has the cursor: nexa-hive listens as the compositor's
  input method (`tools-c/nexa-hive/typing.c`), and `phone.py` takes the cursor
  out when somebody taps beside the field, keeps it out when an app opens, and
  slides the field above the keyboard.
- **First setup** (`nexa-settings --hello`, settings-app/nexa_settings/phone_setup.py):
  at a new phone's first start, one question a page: Wi-Fi, your name, the
  time zone, a PIN. Everything can be skipped and is in Settings later.
- **Swipe from the edge to go back**, from the left or the right:
  nexa-hive sends the app XF86Back; the app goes a page back, or answers in
  `$XDG_RUNTIME_DIR/nexa-back` that it has none, and then the phone goes home.
  Apps that don't know about it (no answer) go home too.
- **Screenshots:** the button in the pulled-down sheet. They are in Pictures;
  the notice opens the picture. (The two side buttons together: with the first
  real phone.)
- **Tests:** `scripts/test-hive.sh`, `scripts/test-phone-lock.sh`,
  `scripts/test-phone-apps.sh` (every app and Settings page fits 360 units),
  `scripts/test-phone-settings.sh` (each setting changes something), and
  `scripts/test-mobile-boot.py` for the whole image.
- **Not yet:** settings for the SIM and mobile data, vibration, rotation and
  the flashlight (they need a phone, so there are no switches for them).

## 8. What it needs from you

- A **OnePlus 6 or 6T** (used) as the reference phone. It can be fully
  flashed back to Android if needed.
- A spare SIM for P3.
- The PC system first: the batch of fixes waiting for the next ISO build.
