# Android apps on NexaOS (plan)

Asked for by the owner in December 2026: an icon like NexaOS's own apps that
opens an Android environment, with the Play Store, to install Android apps such
as WhatsApp. **Steps A and B are built for the phone version** (26 December
2026); the result is under step A.

## 1. What it is

**Waydroid**: a real Android (LineageOS) in a container on NexaOS's own
kernel, drawn in a Wayland window. It isn't an emulated phone, so on real
hardware it runs at close to normal speed. One icon opens Android's own home;
every app installed in it also gets its own icon on NexaOS's home (Waydroid
writes `waydroid.<package>.desktop` files) and can open by itself.

**Icons (the owner's choice, 26 December 2026):** an Android app shows its own
original icon on NexaOS's home, in search and among the open apps, as Android
shows it: not redrawn, not put in a hexagon. The icon comes from the installed
app itself (Waydroid saves it), so NexaOS ships none of them. Only "Android
Apps", which is NexaOS's own app, has a hexagon of ours.

## 2. What was checked (26 December 2026)

| Question | Answer |
|---|---|
| Packaged for Alpine 3.24? | Yes, `waydroid` 1.6.2, with lxc, gbinder-python, dnsmasq, iptables |
| Phone kernel | **None of Alpine's will do**, so NexaOS builds its own (below) |
| PC kernel | NexaOS's own: `ANDROID_BINDER_IPC` and `VETH` are off and have to be turned on, then a new ISO |
| Android with the Play Store (GAPPS) | about 1.5 GB to download on ARM, 1.4 GB on a PC |
| Android without Google (VANILLA) | about 1.1 GB, 1.0 GB |
| Graphics | Waydroid knows Qualcomm (OnePlus 6), Intel, AMD and nouveau (the owner's GTX 970). NVIDIA's own driver isn't supported |

### What Android needs of the kernel

Each was found by Android failing without it, in QEMU:

| Option | Without it |
|---|---|
| `ANDROID_BINDER_IPC`, `ANDROID_BINDERFS` | nothing starts. Not in Alpine's `linux-virt` |
| `PSI`, and not switched off by default | Android watches the memory with it: its memory watcher stops, and with it Android, after 30 seconds. Alpine has it switched off |
| `CROSS_MEMORY_ATTACH` | Android's Java engine reads its own memory through this call to tell a program's harmless mistake from a crash. Its main part stops 40 seconds into every start. Not in Alpine's `linux-lts` for ARM |
| `VETH`, a bridge, nftables' NAT | no internet |

`kernel.config.mobile.*` has them, and `scripts/build-mobile-kernel.sh` refuses
to build a kernel that lost one. A phone's own kernel (postmarketOS) has to be
checked for the same list.

### Without a graphics card

QEMU has none that Android knows. Waydroid 1.6 then asks for "swiftshader",
which this Android no longer has: the screen stays black. `nexa-android` gives
it the names that are there (`angle` and `pastel`), and it draws with the
processor. Two more settings go with that, or a slow processor never gets to
the end of a start: `service.sf.prime_shader_cache=0` (Android otherwise
prepares its effects first, for over a minute, and its watchdog starts
everything again) and `ro.hw_timeout_multiplier=10`. With a graphics card
Android knows, none of these are set.

## 3. WhatsApp

- It needs a number that can get a text or call for the code. Registering a
  number here **signs it out of the phone it is on now**.
- WhatsApp may refuse: people with modified Androids report being told they
  need "the official WhatsApp", even with the device registered at Google. We
  found no word from WhatsApp about Waydroid. **It can't be promised**, and the
  owner should try with a spare number first.
- Calls over Waydroid are hit and miss (people report one-way sound).
- NexaOS will not fake Google's device checks to get past a refusal: it breaks
  the services' rules and can get the owner's account banned.
- **The safe way in meanwhile:** WhatsApp Web in Nexa Browser, linked to the
  phone that has WhatsApp now. To be tried before Android is built.

Banking, payment and some streaming apps use the same checks and will often
refuse too.

## 4. Google Play

Google's apps can't be part of NexaOS's download: only certified devices may
come with them. The user chooses at the first opening, and Android is then
downloaded from Waydroid's own servers:

- **With Play Store:** a Google account, and the device registered once on
  Google's page for uncertified devices. The app shows the number to copy.
- **Without Google:** smaller and more private; apps come as APK files or from
  F-Droid.

## 5. Safety

- Waydroid's container runs as root, so installing, starting and stopping it
  are commands of **nexa-brokerd** (`android_install`, `_cancel`, `_start`,
  `_stop`, `_remove`), done by `nexa-android` (Rust). Downloading and removing
  it need the password or PIN.
- Waydroid lets any program wake its root service over D-Bus and tell it which
  folder to give to Android. NexaOS takes that away: only the broker starts
  the service, and only the owner (group `wheel`) may talk to it.
- What is downloaded must have the SHA-256 that Waydroid's list gives, and the
  list and files only come over HTTPS.
- Android lives in `/home/.nexa-android`, on the phone's encrypted partition,
  and stays when NexaOS is updated.
- Android sees none of the user's files, contacts or messages. One folder,
  `Android` in the home, is shared, and only once it is turned on.
- Microphone and camera are off until allowed, like for any app.
- When no Android window is open Waydroid freezes the container by itself:
  Android rests, uses no power and gets no messages. Opening an app wakes it.
  Seen five times in a row in QEMU, with the app there after about 13 seconds.
  (Once before, Android's screen program crashed on waking and Android started
  again; not seen since.) To come (C): a choice to let it stay awake, for the
  messages.
- The firewall lets it reach the internet, and nothing of NexaOS itself but
  the address and name service it needs.

## 6. Steps

| Step | What | Done when |
|---|---|---|
| **A Proof** | NexaOS's own phone kernel and Waydroid, started in QEMU | a picture of Android's home in NexaOS, or a clear reason why not |
| **B The app** | The icon; first opening (what it is, with or without Google, space needed, download that can be continued); start, freeze, stop, remove through the broker | someone who knows nothing about Waydroid gets to Android's home |
| **C Belonging** | Android apps with their original icons on the home, in search and in the open apps; the keyboard; notifications; the shared folder; a Settings page | an installed app is used like a Nexa app |
| **D PC** | Binder and veth in the PC's kernel, a new ISO, the GTX 970 | the same on the owner's PC |
| **E WhatsApp** | The owner tries it with a spare number: code, texts, a call | what works is written here |

QEMU imitates a processor and has no graphics card, so Android will be very
slow there: good enough to prove it, not to use it. It also needs more memory,
so the phone gets 4 GB there instead of 3. The owner's PC (step D) or a real
phone is where it is meant to be used.

### Result of step A

In the phone version in QEMU (an imitated ARM processor with 4 cores, 7 GB of
memory for this test, no graphics card), with the Android without Google:

- Android's home opens in NexaOS. The first start took about 14 minutes, the
  second about 9; an app then opens in about 20 seconds.
- An app installed from an APK came on NexaOS's home by itself, with its own
  icon, and opens in a window of its own. Its taps arrive (5 + 3 was 8 in
  Android's calculator).
- Android's notifications come as NexaOS's banners.
- Android reaches the internet, and doesn't reach NexaOS's own services.
- NexaOS's swipe from the edge is Android's Back: `nexa-hive` sends the key
  with the number a phone's button has (158). Android goes by that, not by the
  key's name.

Then all of it in the finished image with the 4 GB `start-nexaos-mobile.bat`
gives it, the same Android served from this computer: download with checksum
and unpacking (5 minutes here), "Open Android" to its home (11 minutes, 2 GB of
memory still free), an app installed with its own icon on the home, typing with
Android's keyboard and with the computer's, and "Remove Android", which left
nothing behind. That run found three things the test system had and the image
had not (dnsmasq's account, cgroup v2, 127.0.0.1); the boot test checks them.

Not tried: the Android with the Play Store, and the download from Waydroid's
own servers.
