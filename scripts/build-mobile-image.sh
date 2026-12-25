#!/bin/sh
# The phone image's disk (scripts/build-mobile.sh runs this as root in a
# container, with BOOTAA64.EFI, vmlinuz and initramfs.cpio.gz in WORKDIR):
#   partition 1  EFI system partition: GRUB, the kernel, the initramfs
#   partition 2  ext4 "nexaos": the whole system
# Usage: build-mobile-image.sh ROOTFS WORKDIR OUT.qcow2
set -eu
root=$1 work=$2 img=$3
esp_mb=96
raw=$work/disk.raw

# The system partition: what's in it plus room to use it
used=$(du -sm "$root" | cut -f1)
size=$((used + 2048))
sh scripts/build-disk-image.sh "$root" "$work/system.img" "${size}M"

rm -f "$work/esp.img"
truncate -s "${esp_mb}M" "$work/esp.img"
mkfs.vfat -F 32 -n NEXABOOT "$work/esp.img" >/dev/null
export MTOOLS_SKIP_CHECK=1
mmd -i "$work/esp.img" ::/EFI ::/EFI/BOOT ::/nexaos
mcopy -i "$work/esp.img" "$work/BOOTAA64.EFI" ::/EFI/BOOT/BOOTAA64.EFI
mcopy -i "$work/esp.img" "$work/vmlinuz" "$work/initramfs.cpio.gz" scripts/mobile/grub.cfg ::/nexaos/

rm -f "$raw" "$img"
truncate -s "$((esp_mb + size + 2))M" "$raw"
sfdisk -q "$raw" <<PARTS
label: gpt
start=1MiB, size=${esp_mb}MiB, type=U, name=nexaboot
start=$((esp_mb + 1))MiB, size=${size}MiB, type=L, name=nexaos
PARTS
# coreutils dd (BusyBox has no "sparse"): the empty space is never written
dd if="$work/esp.img" of="$raw" bs=1M seek=1 conv=notrunc,sparse status=none
dd if="$work/system.img" of="$raw" bs=1M seek=$((esp_mb + 1)) conv=notrunc,sparse status=none
rm -f "$work/esp.img" "$work/system.img"
qemu-img convert -c -O qcow2 "$raw" "$img"
rm -f "$raw"
echo "[OK] $img: $(du -h "$img" | cut -f1)"
