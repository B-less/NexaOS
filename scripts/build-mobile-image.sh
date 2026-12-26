#!/bin/sh
# The phone image (scripts/build-mobile.sh runs this as root in a container,
# with BOOTAA64.EFI, vmlinuz and initramfs.cpio.gz in WORKDIR). Leaves
# WORKDIR/NexaOS-Mobile.iso too: that is what an update downloads.
# Usage: build-mobile-image.sh ROOTFS WORKDIR OUT.qcow2
set -eu
root=$1 work=$2 img=$3
# Room for files: only what is used takes space in the .qcow2.
saved_mb=${NEXA_SAVED_MB:-5120}      # two updates and the next one coming in
private_mb=${NEXA_PRIVATE_MB:-10240}  # files, settings, apps

used=$(du -sm "$root" | cut -f1)
sh scripts/build-disk-image.sh "$root" "$work/nexa.img" "$((used + used / 10 + 96))M"
sh scripts/mobile-disk.sh iso "$work/nexa.img" "$work/vmlinuz" "$work/initramfs.cpio.gz" "$work/NexaOS-Mobile.iso"
rm -f "$work/nexa.img"
sh scripts/mobile-disk.sh disk "$work/BOOTAA64.EFI" "$work/NexaOS-Mobile.iso" "$saved_mb" "$work/disk.raw" "$private_mb"
rm -f "$img"
qemu-img convert -c -O qcow2 "$work/disk.raw" "$img"
rm -f "$work/disk.raw"
echo "[OK] $img: $(du -h "$img" | cut -f1)"
