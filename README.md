# NexaOS ISO builds

Test builds of the live ISO, kept with Git LFS so normal clones of the repo
don't download them.

| File | Built from | Date |
|---|---|---|
| `NexaOS-3.2.0.iso.xz` (873 MB; 2.2 GB unpacked) | `claude/gpu-drivers-9a1hjs` at 1c4df01 | 2026-12-13 |

Since the previous build this adds **NexaLang 0.12** (the `files` module gains
copy, move, recursive delete, trash/restore, file times and the home folders;
two new app permissions, `files.desktop` and `files.downloads`), on top of the
quick commands, Nexa AI using apps (pressing buttons by name; clicking by sight
after downloading UGround in Settings > Assistant) with a border, a label and
Nexa's own pointer gliding to each button it presses, the boot timer, Sway on
the GPU, and the NexaLang UI widgets, web view and Card Studio.

Verify after unpacking: the ISO's SHA-256 is
`93b5a556c873c89d43a30025fdc4881aab2be72703bd4b516b294089b2835f6d`.

## On an Android tablet

1. Download all of `NexaOS-3.2.0.iso.xz` (easiest from the file's page on
   GitHub: open it on the `iso-builds` branch and use **Download**).
2. Unpack it to `NexaOS-3.2.0.iso`. In Termux: `pkg install xz-utils`, then
   `xz -d NexaOS-3.2.0.iso.xz`. ZArchiver can also open a `.xz`.
3. Boot it:
   - **In a VM app (Vectras VM or Limbo):** machine x86_64 ("q35" or "pc"),
     at least 2048 MB of memory (3-4 GB is better), attach the ISO as the
     CD-ROM and boot from CD. Add a USB tablet/pointer device if the app
     offers one, so taps land where you tap.
   - **In Termux:**
     ```bash
     pkg install qemu-system-x86-64-headless
     qemu-system-x86_64 -m 2048 -smp 4 -cdrom NexaOS-3.2.0.iso -boot d \
       -vnc :0 -device qemu-xhci -device usb-tablet
     ```
     Then connect a VNC viewer app to `localhost:5900`.
4. At the lock screen, press **Enter**; the live system has no password.

**Expect it to be slow.** On an ARM tablet QEMU translates every x86
instruction, so reaching the lock screen can take several minutes and the
desktop feels sluggish. That's the emulation, not NexaOS. The Startup timings
and the GPU/video features are not meaningful under emulation; judge those on a
real PC.

## Get it in a Codespace

```bash
sudo apt-get update
sudo apt-get install -y qemu-system-x86 qemu-utils novnc websockify xz-utils git-lfs
git lfs install
git clone --branch iso-builds --single-branch https://github.com/B-less/NexaOS nexaos-iso
cd nexaos-iso
git lfs pull
xz -d NexaOS-3.2.0.iso.xz
sha256sum -c SHA256SUMS --ignore-missing
```

## Boot it in a Codespace (software emulation: Codespaces have no KVM)

Use a 4-core / 16 GB Codespace or larger.

```bash
qemu-system-x86_64 \
  -m 4096 -smp 4 -accel tcg,thread=multi -cpu max \
  -cdrom NexaOS-3.2.0.iso -boot d \
  -display none -vnc :0 \
  -device qemu-xhci -device usb-tablet \
  -nic user,model=virtio-net-pci \
  -audiodev none,id=snd -device intel-hda -device hda-duplex,audiodev=snd &

websockify --web /usr/share/novnc 6080 localhost:5900
```

1. In the Codespace, open the **Ports** tab and open port **6080** in the
   browser.
2. Add `/vnc.html` to the address and press **Connect**.
3. At the lock screen, press **Enter**; the live system has no password.

To stop: Ctrl+C in the websockify terminal, then `pkill qemu`.
