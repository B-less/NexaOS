#!/bin/sh
# NexaOS for phones (aarch64), as a disk image that starts in QEMU
# (docs/MOBILE_PLAN.md, phase P0). The programs are compiled in ARM
# containers: on an ARM computer directly, on a PC through qemu-user
# (binfmt_misc), slowly. Packages and disks are handled in a container of this
# computer's own kind, which only runs ARM programs inside the new system.
#
#   sh scripts/build-mobile.sh           all steps
#   sh scripts/build-mobile.sh STEP...   some of: tools kernel packages system image
#   (tools, kernel and packages need nothing from each other)
#
# Output: dist/mobile/NexaOS-Mobile-<version>.qcow2, a GPT disk that any UEFI
# firmware for aarch64 starts (scripts/run-mobile.sh starts it), and
# build/aarch64/NexaOS-Mobile.iso, the system in it, as updates carry it.
set -eu
repo=$(cd "$(dirname "$0")/.." && pwd)
cd "$repo"
NEXA_ARCH=aarch64
. scripts/arch.sh
conf() { sed -n "s/^$1=//p" build.conf; }
version=$(conf PROJECT_VERSION)
root=$out/rootfs
steps=${*:-tools kernel packages system image}

if ! docker run --rm "$base" true 2>/dev/null; then
    echo "This computer can't run aarch64 programs. On Debian/Ubuntu:" >&2
    echo "  sudo apt-get install qemu-user-static binfmt-support" >&2
    exit 1
fi

# A list from build.conf without what phones leave out (MOBILE_PACKAGES_DROP)
packages() {
    # word splitting wanted, but no file names: the list has patterns
    (set -f
    for p in $(conf "$1" | tr , ' '); do
        for d in $(conf MOBILE_PACKAGES_DROP | tr , ' '); do
            # shellcheck disable=SC2254
            case $p in $d) continue 2 ;; esac
        done
        printf '%s ' "$p"
    done)
}

run() { docker run --rm -v "$repo:/workspace" -w /workspace -e NEXA_ARCH -e NEXA_OUT="$out" "$@"; }

# This computer's own kind of container, for everything but compiling
case $(uname -m) in
    aarch64|arm64) own=linux/arm64 own_base=$base ;;
    *) own=linux/amd64 own_base=alpine:$alpine ;;
esac
builder=nexa-mobile-disk:$alpine
own() {
    docker image inspect "$builder" >/dev/null 2>&1 ||
        printf 'FROM %s\nRUN apk add --no-cache bash coreutils cpio e2fsprogs dosfstools mtools sfdisk xorriso qemu-img findutils rsvg-convert\n' "$own_base" \
            | docker build -q --platform "$own" -t "$builder" - >/dev/null
    run --platform "$own" "$builder" "$@"
}

step_tools() {
    sh scripts/build-native.sh
    sh scripts/build-c-tools.sh
    sh scripts/build-apps.sh
    # Installs the apps that come with the phone, on this computer (stage-store.sh)
    (NEXA_ARCH=$(uname -m); [ "$NEXA_ARCH" != arm64 ] || NEXA_ARCH=aarch64
    export NEXA_ARCH
    ONLY=nexa-brokerd DEST="$out/host" sh scripts/build-native.sh)
    run "nexa-rust:$images" gcc -O2 -Wall -static -DNEXA_PHONE -o "$out/bootsplash_bin" bootsplash.c -lm
}

step_kernel() {
    sh scripts/build-mobile-kernel.sh "$out/kernel"
}

provision() {  # packages|system
    own bash scripts/provision-rootfs.sh "$root" \
        "$(packages ALPINE_PACKAGES_CORE) $(conf MOBILE_PACKAGES_ADD | tr , ' ')" "$(packages ALPINE_PACKAGES_WAYLAND)" \
        "$(packages ALPINE_PACKAGES_SWAY)" "$(packages ALPINE_PACKAGES_TERM)" "$(packages ALPINE_PACKAGES_UTILS)" \
        "$(conf DNS_PRIMARY)" "$(conf DNS_SECONDARY)" "$1"
}

step_packages() {
    own rm -rf "$root"
    mkdir -p "$root"
    # Alpine's own base system for this processor, without Docker's marker:
    # with /.dockerenv OpenRC takes it for a container and sets up no /dev.
    id=$(docker create "$base")
    docker export "$id" | docker run --rm -i --platform "$own" -v "$repo:/workspace" "$builder" tar -x --exclude=.dockerenv -C "/workspace/$root"
    docker rm "$id" >/dev/null
    repo_url=$(conf ALPINE_REPO)
    own sh -c "printf '%s/main\n%s/community\n' '$repo_url' '$repo_url' > $root/etc/apk/repositories"
    provision packages
}

step_system() {
    [ -d build/icons ] || run "$base" sh scripts/build-icons.sh assets/icons build/icons
    provision system
    # nexa-desktop: the phone interface, whatever the screen's shape.
    own sh -c "mkdir -p $root/etc/nexa && echo 'NexaOS for phones' > $root/etc/nexa/phone"
}

step_image() {
    # GRUB for ARM comes from Alpine's ARM packages.
    run "$base" sh -euc "
        apk add -q --no-cache grub grub-efi
        # The file systems it may look for: without this list it complains about
        # every one that isn't in it.
        printf '%s\n' ext2 fat iso9660 > /tmp/fs.lst
        cp /tmp/fs.lst /usr/lib/grub/arm64-efi/fs.lst
        grub-mkstandalone -O arm64-efi -o $out/BOOTAA64.EFI --locales= --fonts= --themes= \
            --modules='part_gpt fat iso9660 search search_fs_file' \
            --install-modules='part_gpt fat iso9660 ext2 loopback regexp loadenv search search_fs_file configfile linux normal echo sleep test reboot halt' \
            boot/grub/grub.cfg=scripts/mobile/grub-start.cfg"
    mkdir -p dist/mobile
    # What the kernel needs before the disk is open; the rest loads by itself.
    own bash -euc "
        [ ! -d $root/lib/modules ] || rm -r $root/lib/modules
        mkdir -p $root/lib
        cp -r $out/kernel/modules/lib/modules $root/lib/modules
        chown -R 0:0 $root/lib/modules
        kver=\$(ls $root/lib/modules)
        chroot $root /sbin/depmod -a \"\$kver\"
        INITRAMFS_MODULES='virtio_blk virtio_gpu ext4 isofs loop overlay dm_crypt aes_ce_blk virtio_input evdev' bash scripts/build-initramfs.sh $root $out/initramfs.cpio.gz
        cp $out/kernel/vmlinuz $out/vmlinuz
        NEXA_KERNEL=packaged sh scripts/build-mobile-image.sh $root $out dist/mobile/NexaOS-Mobile-$version.qcow2"
    (cd dist/mobile && sha256sum "NexaOS-Mobile-$version.qcow2" > SHA256SUMS && ls -lh)
}

for step in $steps; do
    echo "== mobile: $step"
    "step_$step"
done
