#!/bin/sh
# Populate an ext4 disk image directly from a rootfs directory tree, without
# mounting anything and without host root. Alpine packages leave some files
# root-owned and unreadable-by-design (e.g. busybox-suid's bbsuid), which a
# non-root `mke2fs -d` cannot read, so this always runs as root in a container.
set -eu

ROOTFS_DIR=$1
IMG=$2
SIZE=$3

apk info -e e2fsprogs >/dev/null || apk add --no-cache e2fsprogs >/dev/null  # in nexa-build already

# Embed the kernel and initramfs in the rootfs itself, not just the ISO's own
# /boot (build-iso.sh). Without this, a system booted directly via QEMU
# -kernel/-initrd (as opposed to the live ISO, which still has them on the
# mounted CD) has no copy of its own boot files anywhere on disk, and the
# installer (nexa-setup) has nothing to copy onto the target machine's /boot.
DIST_DIR=$(dirname "$IMG")
if [ "${NEXA_KERNEL:-own}" = own ]; then
mkdir -p "$ROOTFS_DIR/boot"
cp "$DIST_DIR/bzImage" "$ROOTFS_DIR/boot/vmlinuz"
cp "$DIST_DIR/initramfs.cpio.gz" "$ROOTFS_DIR/boot/initramfs.cpio.gz"

# The kernel's loadable drivers (make kernel puts them in dist/modules), for
# exactly this kernel: old versions go, so a module can never be loaded into
# a kernel it wasn't built (and signed) for. depmod writes the index
# (modules.alias) udev uses to load a device's driver: without it nothing
# loads, so a failure here stops the build instead of being a warning.
if [ ! -d "$DIST_DIR/modules/lib/modules" ]; then
    echo "ERROR: $DIST_DIR/modules is missing: run 'make kernel' first" >&2
    exit 1
fi
kver=$(ls "$DIST_DIR/modules/lib/modules")
rm -rf "$ROOTFS_DIR/lib/modules"/[0-9]*
mkdir -p "$ROOTFS_DIR/lib/modules"
cp -a "$DIST_DIR/modules/lib/modules/$kver" "$ROOTFS_DIR/lib/modules/"
chroot "$ROOTFS_DIR" /sbin/depmod -a "$kver"
echo "[OK] kernel modules: $kver, $(find "$ROOTFS_DIR/lib/modules/$kver" -name '*.ko*' | wc -l) modules"
fi  # else a packaged kernel, already in the rootfs (scripts/build-mobile.sh)

# rootfs/ is extracted and staged mostly by the host user, so most of it shows
# up here as uid/gid 1000 -- the same ids as the desktop "user" account, and
# mke2fs -d bakes them into the image. That handed "user" ownership of /etc,
# /usr/bin, /usr/local/bin (home of the passwordless doas helpers) and so on,
# i.e. a free path to root. Everything outside user's home belongs to root;
# other service ids (messagebus, seatd...) are left alone. The two deliberate
# exceptions are restored right after. (-user/-group, not -uid/-gid: this
# runs under BusyBox find in the build container.)
find "$ROOTFS_DIR" -xdev -path "$ROOTFS_DIR/home/user" -prune -o \
    \( -user 1000 -o -group 1000 \) -exec chown -h 0:0 {} +
chown -R 1000:1000 "$ROOTFS_DIR/home/user"
# Settings drops a new wallpaper in here without a privileged helper.
[ -d "$ROOTFS_DIR/usr/share/backgrounds/nexaos" ] && chown -R 1000:1000 "$ROOTFS_DIR/usr/share/backgrounds/nexaos"
# nexa-ai-gui (running as "user") needs to read the api_key; see stage-nexa-ai.sh.
[ -f "$ROOTFS_DIR/etc/nexa-ai/config.json" ] && chown 0:1000 "$ROOTFS_DIR/etc/nexa-ai/config.json"
# Password checks from the desktop account (the lock screen, doas) go through
# PAM's unix_chkpwd, which reads /etc/shadow via the "shadow" group (gid 42).
# Set last: the chown pass above resets groups and a chown clears setgid.
chown 0:42 "$ROOTFS_DIR/etc/shadow"
chmod 640 "$ROOTFS_DIR/etc/shadow"
if [ -f "$ROOTFS_DIR/usr/sbin/unix_chkpwd" ]; then
    chown 0:42 "$ROOTFS_DIR/usr/sbin/unix_chkpwd"
    chmod 2755 "$ROOTFS_DIR/usr/sbin/unix_chkpwd"
fi

# Boot caches, made once here instead of at every start: the live system
# keeps its changes in RAM, so anything it caches for itself is gone at
# shutdown and rebuilt (slowly, from the USB stick) at the next boot.
# - Python bytecode for NexaOS's apps and the Python library (unchecked-hash:
#   valid whatever the file times), so the bar, Dock and apps don't compile
#   themselves each time they start;
# - OpenRC's service dependency tree, which init.sh restores from
#   /var/cache/rc instead of re-reading every init script;
# - font, image-loader, GIO module, MIME, GSettings and icon caches.
run_in_root() { chroot "$ROOTFS_DIR" "$@" >/dev/null 2>&1 || echo "WARN: boot cache step failed: $*"; }
if [ -x "$ROOTFS_DIR/usr/bin/python3" ]; then
    for d in "$ROOTFS_DIR"/usr/local/lib "$ROOTFS_DIR"/usr/lib/python3*; do
        run_in_root /usr/bin/python3 -m compileall -q -j 1 --invalidation-mode unchecked-hash "${d#"$ROOTFS_DIR"}"
    done
fi
mkdir -p "$ROOTFS_DIR/run/openrc" "$ROOTFS_DIR/var/cache/rc"
run_in_root /usr/libexec/rc/bin/rc-depend -u
for f in deptree depconfig; do
    [ -f "$ROOTFS_DIR/run/openrc/$f" ] && mv "$ROOTFS_DIR/run/openrc/$f" "$ROOTFS_DIR/var/cache/rc/$f"
done
rm -rf "$ROOTFS_DIR/run/openrc"
run_in_root /usr/bin/fc-cache -s
run_in_root /usr/bin/gdk-pixbuf-query-loaders --update-cache
run_in_root /usr/bin/gtk-query-immodules-3.0 --update-cache
[ -d "$ROOTFS_DIR/usr/lib/gio/modules" ] && run_in_root /usr/bin/gio-querymodules /usr/lib/gio/modules
[ -d "$ROOTFS_DIR/usr/share/mime" ] && run_in_root /usr/bin/update-mime-database /usr/share/mime
[ -d "$ROOTFS_DIR/usr/share/glib-2.0/schemas" ] && run_in_root /usr/bin/glib-compile-schemas /usr/share/glib-2.0/schemas
for theme in "$ROOTFS_DIR"/usr/share/icons/*/; do
    [ -f "$theme/index.theme" ] && run_in_root /usr/bin/gtk-update-icon-cache -q -t -f "${theme#"$ROOTFS_DIR"}"
done

rm -f "$IMG"
# mke2fs creates the backing file itself when it doesn't exist yet, sized from
# the trailing size argument (accepts K/M/G suffixes) — no qemu-img needed.
mke2fs -F -t ext4 -L nexaos -d "$ROOTFS_DIR" "$IMG" "$SIZE"
# Container root owns the new file; open it up so the host user (and QEMU) can
# read/write it without needing host root.
chmod 666 "$IMG"
