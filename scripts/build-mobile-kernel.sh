#!/bin/sh
# The phone's own kernel (aarch64), from the same source as the PC's:
#   sh scripts/build-mobile-kernel.sh OUT_DIR [SOURCE_DIR]
# OUT_DIR gets `vmlinuz` and `modules/lib/modules/<version>`; nothing is done
# if they are there already, from the same settings. SOURCE_DIR is an unpacked
# linux-$KERNEL_VERSION; without one it is fetched and checked. Works on an ARM
# computer, and on a PC with gcc-aarch64-linux-gnu. Needs flex, bison, bc and
# the headers of OpenSSL.
#
# Why not Alpine's: its ARM kernels are built without CROSS_MEMORY_ATTACH, and
# Android's Java engine reads its own memory through that call to tell a
# program's harmless mistake from a real crash. Without it Android's main part
# stops 40 seconds after every start. Its small kernel has no binder either.
set -eu
out=$1
repo=$(cd "$(dirname "$0")/.." && pwd)
conf() { sed -n "s/^$1=//p" "$repo/build.conf"; }
version=$(conf KERNEL_VERSION)
stamp=$(cat "$repo/kernel.config.mobile.$version" "$repo/scripts/build-mobile-kernel.sh" | sha256sum | cut -d' ' -f1)
if [ -f "$out/vmlinuz" ] && [ "$(cat "$out/stamp" 2>/dev/null)" = "$stamp" ]; then
    echo "[OK] phone kernel: already built"
    exit 0
fi
src=${2:-}
if [ -z "$src" ]; then
    # Not the PC's tree in kernel/: a tree is set up for one processor.
    src=$repo/kernel/mobile/linux-$version
    if [ ! -f "$src/Makefile" ]; then
        mkdir -p "$repo/kernel/mobile"
        tar=$repo/kernel/mobile/linux-$version.tar.xz
        curl -fL --retry 3 -o "$tar" "https://cdn.kernel.org/pub/linux/kernel/v${version%%.*}.x/linux-$version.tar.xz"
        echo "$(conf KERNEL_SHA256)  $tar" | sha256sum -c -
        tar -C "$repo/kernel/mobile" -xf "$tar"
        rm "$tar"
    fi
fi
[ "$(uname -m)" = aarch64 ] || export CROSS_COMPILE=aarch64-linux-gnu-
export ARCH=arm64
cp "$repo/kernel.config.mobile.$version" "$src/.config"
make -C "$src" olddefconfig >/dev/null
# olddefconfig drops what it can't keep without a word: these must be in
for o in EFI_ZBOOT CROSS_MEMORY_ATTACH ANDROID_BINDER_IPC ANDROID_BINDERFS PSI DMABUF_HEAPS_SYSTEM USER_NS SECURITY_LANDLOCK; do
    grep -q "^CONFIG_$o=y" "$src/.config" || { echo "[ERROR] the phone kernel would have no $o" >&2; exit 1; }
done
make -C "$src" -j"$(nproc)" vmlinuz.efi modules
mkdir -p "$out"
# The packed kernel that UEFI and GRUB can start by themselves. (Image.gz only
# starts when QEMU is handed it directly: GRUB stops at its menu.)
[ "$(head -c 2 "$src/arch/arm64/boot/vmlinuz.efi")" = MZ ] || { echo "[ERROR] not a kernel that UEFI can start" >&2; exit 1; }
cp "$src/arch/arm64/boot/vmlinuz.efi" "$out/vmlinuz"
[ ! -d "$out/modules" ] || rm -r "$out/modules"
make -s -C "$src" modules_install INSTALL_MOD_PATH="$(cd "$out" && pwd)/modules" INSTALL_MOD_STRIP=1 DEPMOD=true
rm -f "$out"/modules/lib/modules/*/build "$out"/modules/lib/modules/*/source
echo "$stamp" > "$out/stamp"
echo "[OK] phone kernel: $(du -h "$out/vmlinuz" | cut -f1), modules $(du -sh "$out/modules" | cut -f1)"
