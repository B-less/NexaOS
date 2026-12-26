#!/bin/sh
# The phone's part of scripts/test-update-boot.sh (MODE=phone): two tiny ARM
# NexaOSes around the real kernel, initramfs, start menu and updater, a signed
# phone release of the second, and a disk made as scripts/build-mobile.sh does.
# Usage: test-update-boot-phone.sh WORKDIR ALPINE_VERSION
set -eu
repo=$(cd "$(dirname "$0")/.." && pwd)
W=$1
cd "$repo"
NEXA_ARCH=aarch64
. scripts/arch.sh
docker run --rm -v "$W:/w" "$base" sh -c '
apk add -q --root /w/root --initdb --keys-dir /etc/apk/keys --repositories-file /etc/apk/repositories \
    alpine-base openssh-keygen curl xz kmod cryptsetup device-mapper e2fsprogs \
    cairo pango libxkbcommon xkeyboard-config wayland-libs-client wayland-libs-cursor linux-pam font-dejavu'
case $(uname -m) in aarch64|arm64) own=linux/arm64 ;; *) own=linux/amd64 ;; esac
docker run --rm --platform "$own" -v "$repo:/src:ro" -v "$W:/w" "nexa-mobile-disk:$alpine" sh -c '
set -e
apk add -q openssh-keygen xz >/dev/null
r=/w/root A=/src/build/aarch64
install -m 0755 $A/native/nexa-update $A/native/nexa-brokerd $A/native/nexa-locker /src/power/nexa-open-private $r/usr/local/bin/
install -m 0755 $A/bootsplash_bin $r/usr/local/bin/bootsplash
rm $r/sbin/init; install -m 0755 /w/init $r/sbin/init
mkdir -p $r/mnt $r/etc/nexa; echo phone > $r/etc/nexa/phone
chroot $r adduser -D kofi && chroot $r addgroup kofi wheel  # the person holding it
# The drivers are for the initramfs only: the system starts with them loaded.
mkdir -p /tmp/withmods && cp -a $r/. /tmp/withmods/ && mkdir -p /tmp/withmods/lib/modules
cp -a $A/rootfs/lib/modules/* /tmp/withmods/lib/modules/
for n in 1 2; do
    printf "{\"version\": \"3.2.0\", \"build\": %s}\n" $n > $r/etc/nexaos-build
    mke2fs -q -t ext4 -d $r /w/nexa$n.img 300M
    mkdir -p /w/dist$n
    INITRAMFS_MODULES="virtio_blk virtio_gpu ext4 isofs loop overlay dm_crypt aes_ce_blk virtio_input evdev" \
        bash /src/scripts/build-initramfs.sh /tmp/withmods /w/dist$n/initramfs.cpio.gz >/dev/null
    sh /src/scripts/mobile-disk.sh iso /w/nexa$n.img $A/vmlinuz /w/dist$n/initramfs.cpio.gz /w/iso$n.iso
done
sh /src/scripts/mobile-disk.sh disk $A/BOOTAA64.EFI /w/iso1.iso 1200 /w/disk.img 300
mkdir -p /w/release /w/forged && cd /w/release
xz -T0 -1 -c /w/iso2.iso > NexaOS.iso.xz
mkdir -p $r/w && cp /w/iso2.iso NexaOS.iso.xz $r/w/  # an ARM program: run inside its own system
chroot $r nexa-update release --for phone --version 3.2.0 --build 2 --date 2026-12-26 --tag test \
    --iso /w/iso2.iso --xz /w/NexaOS.iso.xz > manifest.json
rm -rf $r/w
ssh-keygen -q -t ed25519 -N "" -f /w/key
ssh-keygen -q -t ed25519 -N "" -f /w/other-key
ssh-keygen -q -Y sign -f /w/key -n nexaos-update manifest.json
printf "nexaos-update namespaces=\"nexaos-update\" %s\n" "$(cut -d" " -f1,2 /w/key.pub)" > /w/allowed_signers
cp manifest.json NexaOS.iso.xz /w/forged/
ssh-keygen -q -Y sign -f /w/other-key -n nexaos-update /w/forged/manifest.json
rm -rf /w/nexa1.img /w/nexa2.img /w/root
chmod -R a+rX /w; chmod a+rw /w/disk.img
'
