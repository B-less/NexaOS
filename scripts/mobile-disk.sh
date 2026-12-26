#!/bin/sh
# The two layers of the phone's disk (docs/MOBILE_PLAN.md, docs/UPDATES.md),
# run as root in the container of scripts/build-mobile.sh.
#
#   mobile-disk.sh iso NEXA_IMG VMLINUZ INITRAMFS OUT.iso
#       A NexaOS: the system (nexa.img), its kernel, its start menu. What an
#       update downloads is this same file.
#   mobile-disk.sh disk BOOTAA64.EFI ISO SAVED_MB OUT.raw [PRIVATE_MB]
#       partition 1  EFI system partition: GRUB
#       partition 2  the ISO, never written to again
#       partition 3  ext4 NEXA_PERSIST: updates (and files and settings
#                    when there is no partition 4)
#       partition 4  files and settings, encrypted; empty here: the phone
#                    makes it at its first start (power/nexa-open-private)
set -eu
here=$(cd "$(dirname "$0")" && pwd)
what=$1; shift
case $what in
iso)
    tree=$(mktemp -d)
    chmod 755 "$tree"  # everybody may look: Settings reads the start menu
    mkdir -p "$tree/boot/grub"
    cp "$2" "$tree/boot/vmlinuz"
    cp "$3" "$tree/boot/initramfs.cpio.gz"
    cp "$here/mobile/grub.cfg" "$tree/boot/grub/grub.cfg"
    echo "NexaOS for phones" > "$tree/boot/nexaos-phone"
    chmod -R a+rX "$tree"
    rm -f "$4"
    xorriso -as mkisofs -quiet -iso-level 3 -R -V NEXAOS_PHONE -o "$4" -graft-points "$tree" "/nexa.img=$1"
    rm -rf "$tree"
    ;;
disk)
    esp_mb=16
    private_mb=${5:-0}
    iso_mb=$((($(stat -c %s "$2") + 1048575) / 1048576))
    rm -f "$4" "$4.esp" "$4.saved"
    truncate -s "${esp_mb}M" "$4.esp"
    mkfs.vfat -F 16 -n NEXABOOT "$4.esp" >/dev/null
    MTOOLS_SKIP_CHECK=1 mmd -i "$4.esp" ::/EFI ::/EFI/BOOT
    MTOOLS_SKIP_CHECK=1 mcopy -i "$4.esp" "$1" ::/EFI/BOOT/BOOTAA64.EFI
    # Only what GRUB can read: it keeps its notes about updates in here.
    truncate -s "$3M" "$4.saved"
    mke2fs -q -F -t ext4 -L NEXA_PERSIST -O ^metadata_csum_seed,^orphan_file -m 1 \
        -E lazy_itable_init=0,lazy_journal_init=0 "$4.saved"
    truncate -s "$((1 + esp_mb + iso_mb + $3 + private_mb + 1))M" "$4"
    { cat <<PARTS
label: gpt
start=1MiB, size=${esp_mb}MiB, type=U, name=nexaboot
start=$((1 + esp_mb))MiB, size=${iso_mb}MiB, type=L, name=nexaos
start=$((1 + esp_mb + iso_mb))MiB, size=$3MiB, type=L, name=nexa-saved
PARTS
    [ "$private_mb" = 0 ] || echo "start=$((1 + esp_mb + iso_mb + $3))MiB, size=${private_mb}MiB, type=L, name=nexa-private"
    } | sfdisk -q "$4"
    # coreutils dd (BusyBox has no "sparse"): the empty space is never written
    dd if="$4.esp" of="$4" bs=1M seek=1 conv=notrunc,sparse status=none
    dd if="$2" of="$4" bs=1M seek=$((1 + esp_mb)) conv=notrunc,sparse status=none
    dd if="$4.saved" of="$4" bs=1M seek=$((1 + esp_mb + iso_mb)) conv=notrunc,sparse status=none
    rm -f "$4.esp" "$4.saved"
    ;;
*) echo "usage: mobile-disk.sh iso|disk ..." >&2; exit 2 ;;
esac
