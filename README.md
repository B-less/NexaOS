# NexaOS ISO builds

Test builds of the live ISO, kept with Git LFS so normal clones of the repo
don't download them.

| File | Built from | Date |
|---|---|---|
| `NexaOS-3.2.0.iso.xz` (873 MB; 2.2 GB unpacked) | `claude/gpu-drivers-9a1hjs` at b78801e (merged in PR #21) | 2026-12-13 |

This build has the quick commands and Nexa AI using apps (pressing buttons
by name; clicking by sight after downloading UGround in Settings >
Assistant) with a border, a label and Nexa's own pointer gliding to each
button it presses, the boot timer, and Sway on the GPU.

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

## Boot it (software emulation: Codespaces have no KVM)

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
