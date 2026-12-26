#!/bin/sh
# Start the phone image in QEMU (scripts/build-mobile.sh makes it): a phone-
# shaped screen, touch as the mouse, and internet through this computer.
#   sh scripts/run-mobile.sh [IMAGE] [more QEMU options]
# Without an ARM computer QEMU emulates one: expect it to be slow.
set -eu
repo=$(cd "$(dirname "$0")/.." && pwd)
img=$repo/dist/mobile/NexaOS-Mobile-$(sed -n 's/^PROJECT_VERSION=//p' "$repo/build.conf" 2>/dev/null).qcow2
case ${1:-} in *.qcow2) img=$1; shift ;; esac
for fw in /usr/share/qemu-efi-aarch64/QEMU_EFI.fd /usr/share/AAVMF/AAVMF_CODE.fd \
          /usr/share/edk2/aarch64/QEMU_EFI.fd /opt/homebrew/share/qemu/edk2-aarch64-code.fd \
          /usr/share/qemu/edk2-aarch64-code.fd; do
    [ -f "$fw" ] && break
done
[ -f "$img" ] || { echo "No such image: $img" >&2; exit 1; }
[ -f "$fw" ] || { echo "The ARM start-up firmware is missing (Debian/Ubuntu: qemu-efi-aarch64)" >&2; exit 1; }
if [ "$(uname -m)" = aarch64 ] && [ -w /dev/kvm ]; then
    accel="-accel kvm -cpu host"
else
    accel="-accel tcg,thread=multi -cpu cortex-a76"
fi
# shellcheck disable=SC2086
exec qemu-system-aarch64 -M virt $accel -smp 4 -m 4G -bios "$fw" \
    -drive "file=$img,if=none,id=disk,format=qcow2" -device virtio-blk-pci,drive=disk \
    -device "virtio-gpu-pci,xres=${NEXA_SCREEN_W:-720},yres=${NEXA_SCREEN_H:-1440}" -device virtio-keyboard-pci -device virtio-tablet-pci \
    -device virtio-rng-pci -nic user,model=virtio-net-pci "$@"
