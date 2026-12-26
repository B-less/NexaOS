# Android apps on NexaOS (plan)

Asked for by the owner in December 2026: an icon like NexaOS's own apps that
opens an Android environment, with the Play Store, to install Android apps such
as WhatsApp. Nothing here is built yet.

## 1. What it is

**Waydroid**: a real Android (LineageOS) in a container on NexaOS's own
kernel, drawn in a Wayland window. It isn't an emulated phone, so on real
hardware it runs at close to normal speed. One icon opens Android's own home;
every app installed in it also gets its own icon on NexaOS's home (Waydroid
writes `waydroid.<package>.desktop` files) and can open by itself.

The icon is NexaOS's own hexagon. Google's and Android's logos aren't ours.

## 2. What was checked (26 December 2026)

| Question | Answer |
|---|---|
| Packaged for Alpine 3.24? | Yes, `waydroid` 1.6.2, with lxc, gbinder-python, dnsmasq, iptables |
| Phone kernel | Today's `linux-virt` has **no binder**, which Android needs. Alpine's `linux-lts` 6.18.71 for aarch64 has it (`ANDROID_BINDER_IPC`, `ANDROID_BINDERFS`), and is about 100 MB bigger installed |
| PC kernel | NexaOS's own: `ANDROID_BINDER_IPC` and `VETH` are off and have to be turned on, then a new ISO |
| Android with the Play Store (GAPPS) | about 1.5 GB to download on ARM, 1.4 GB on a PC |
| Android without Google (VANILLA) | about 1.1 GB, 1.0 GB |
| Graphics | Waydroid knows Qualcomm (OnePlus 6), Intel, AMD and nouveau (the owner's GTX 970). NVIDIA's own driver isn't supported |

Not checked: that it runs under Sway without a graphics card, which is what
QEMU has. Step A answers that.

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
  are new, checked commands of **nexa-brokerd**, never a password in the app.
- Android sees none of the user's files, contacts or messages. One folder,
  `Android` in the home, is shared, and only once it is turned on.
- Microphone and camera are off until allowed, like for any app.
- The container is frozen when no Android window is open, for the battery, and
  Settings can stop it or remove it with everything in it.
- The firewall treats it as an app: it reaches the internet, not the PC.

## 6. Steps

| Step | What | Done when |
|---|---|---|
| **A Proof** | A test image with `linux-lts` and Waydroid, started in QEMU | a picture of Android's home in NexaOS, or a clear reason why not |
| **B The app** | The icon; first opening (what it is, with or without Google, space needed, download that can be continued); start, freeze, stop, remove through the broker | someone who knows nothing about Waydroid gets to Android's home |
| **C Belonging** | Android apps as icons on the home, in search and in the open apps; the keyboard; notifications; the shared folder; a Settings page | an installed app is used like a Nexa app |
| **D PC** | Binder and veth in the PC's kernel, a new ISO, the GTX 970 | the same on the owner's PC |
| **E WhatsApp** | The owner tries it with a spare number: code, texts, a call | what works is written here |

QEMU imitates a processor and has no graphics card, so Android will be very
slow there: good enough to prove it, not to use it. It also needs more than the
3 GB of memory the phone gets now. The owner's PC (step D) or a real phone is
where it is meant to be used.
