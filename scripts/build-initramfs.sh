#!/bin/bash
# Build a minimal early-boot initramfs: busybox + the switch_root /init script only.
#
# The persistent Wayland/Sway desktop lives entirely on the ext4 disk image
# (see build-disk-image.sh); the initramfs's only job is to find that disk and
# switch_root into it, so it stays a few hundred KB instead of embedding the
# whole ~300MB rootfs (which the initramfs target used to do).
set -euo pipefail

ROOTFS_DIR=$1
OUT=$2
STAGE=$(mktemp -d)
trap 'rm -rf "$STAGE"' EXIT

mkdir -p "$STAGE"/{proc,sys,dev/pts,run,tmp,mnt/root,bin,sbin,usr/bin,usr/sbin,lib}

# x86_64 on PCs, aarch64 on phones
arch=$(cd "$ROOTFS_DIR/lib" && ls ld-musl-*.so.1); arch=${arch#ld-musl-}; arch=${arch%.so.1}
cp -a "$ROOTFS_DIR/lib/ld-musl-$arch.so.1" "$STAGE/lib/"
ln -s "ld-musl-$arch.so.1" "$STAGE/lib/libc.musl-$arch.so.1"
cp -a "$ROOTFS_DIR/bin/busybox" "$STAGE/bin/busybox"
ln -sf bin/busybox "$STAGE/sbin/busybox"

link_applets() {
    srcdir=$1; dstsub=$2; relprefix=$3
    find "$ROOTFS_DIR/$srcdir" -maxdepth 1 -type l 2>/dev/null | while read -r link; do
        tgt=$(readlink "$link")
        case "$tgt" in
            */busybox|busybox)
                name=$(basename "$link")
                ln -sf "${relprefix}busybox" "$STAGE/$dstsub/$name"
                ;;
        esac
    done
}
link_applets bin bin ""
link_applets sbin sbin "../bin/"
link_applets usr/bin usr/bin "../../bin/"
link_applets usr/sbin usr/sbin "../../bin/"

# link_applets only harvests *symlinks to busybox* from the full rootfs, so
# it silently drops an applet the moment some other package's real binary
# shadows it there (found by hand: adding util-linux for the installer put
# a real setuid /bin/mount in rootfs/, which replaced busybox's own mount
# symlink -- link_applets then stopped linking "mount" into the initramfs
# at all, since a real ELF file isn't a symlink to match on. This left the
# initramfs unable to mount *anything*, breaking every boot). The
# initramfs's job runs before any real root is mounted, so it must own a
# guaranteed-busybox copy of what it actually calls, independent of
# whatever the full system later installs over the same names.
for applet in mount umount switch_root mkdir mknod cat grep sed cut ls \
              sleep basename losetup mktemp readlink dirname cp rm stat blkid; do
    ln -sf busybox "$STAGE/bin/$applet"
done

# Drivers for a kernel that has them as modules (NexaOS's own PC kernel has
# what it needs built in; phones run Alpine's or postmarketOS's kernel).
# INITRAMFS_MODULES names them; they go in uncompressed, with everything
# they need, and are loaded in this order before anything else.
if [ -n "${INITRAMFS_MODULES:-}" ]; then
    kver=$(ls "$ROOTFS_DIR/lib/modules" | head -n 1)
    mkdir -p "$STAGE/lib/early"
    n=100
    # $INITRAMFS_MODULES is a list: split it
    # shellcheck disable=SC2086
    chroot "$ROOTFS_DIR" /sbin/modprobe -S "$kver" -a --show-depends $INITRAMFS_MODULES \
        | sed -n 's/^insmod \([^ ]*\).*/\1/p' | awk '!seen[$0]++' | while read -r ko; do
        name=$(basename "$ko"); name=${name%%.*}
        case $ko in
            *.gz) gzip -dc "$ROOTFS_DIR$ko" ;;
            *.zst) zstd -dcq "$ROOTFS_DIR$ko" ;;
            *) cat "$ROOTFS_DIR$ko" ;;
        esac > "$STAGE/lib/early/$n-$name.ko"
        n=$((n + 1))
    done
    ln -sf ../bin/busybox "$STAGE/sbin/insmod"
    [ -n "$(ls "$STAGE/lib/early")" ] || { echo "ERROR: none of these drivers were found: $INITRAMFS_MODULES" >&2; exit 1; }
    echo "[*] early drivers: $(ls "$STAGE/lib/early" | wc -l)"
fi

# No GPU firmware here: the GPU drivers (i915, xe, amdgpu, nouveau) are
# loadable modules, loaded by nexa-gpu after the system disk is mounted, so
# they read their firmware from its /lib/firmware. Only built-in drivers that
# ask for firmware while probing (Intel Wi-Fi and audio DSP, below) need it
# in here. The kernel's firmware loader waits for this initramfs to unpack.
# The boot animation starts from here, in the first second of boot, and keeps
# running across switch_root (see bootsplash.c).
if [ -x "$ROOTFS_DIR/usr/local/bin/bootsplash" ]; then
    cp "$ROOTFS_DIR/usr/local/bin/bootsplash" "$STAGE/bin/bootsplash"
fi

# Updates (tools/nexa-update): carries what was set up into a newer image's
# layer of saved changes.
if [ -x "$ROOTFS_DIR/usr/local/bin/nexa-update" ]; then
    cp "$ROOTFS_DIR/usr/local/bin/nexa-update" "$STAGE/bin/nexa-update"
fi

# Boot readahead (tools/nexa-preload): reads what the boot will need from
# nexa.img in large in-order pieces, started below as soon as the image is found.
if [ -x "$ROOTFS_DIR/usr/local/bin/nexa-preload" ]; then
    cp "$ROOTFS_DIR/usr/local/bin/nexa-preload" "$STAGE/bin/nexa-preload"
fi

# Firmware goes in archives of its own (below), so a boot loader can load
# only what this machine needs (the ISO's GRUB leaves Intel audio out on AMD).
FW_STAGE=$(mktemp -d)
trap 'rm -rf "$STAGE" "$FW_STAGE"' EXIT
# Intel Wi-Fi firmware too: iwlwifi is built into the kernel and looks for
# its firmware the moment it finds the card, before the system disk is
# there - without it here, Wi-Fi depended on re-probing the card later (a
# race the faster boot lost). Only the newest firmware of each card model
# (what the driver loads first) and the .pnvm calibration files: ~17 MB.
mkdir -p "$FW_STAGE/iwlwifi/lib/firmware"
for f in "$ROOTFS_DIR"/lib/firmware/iwlwifi-*.ucode*; do
    [ -e "$f" ] || continue
    n=$(basename "$f"); api=${n##*-}
    echo "${n%-*} ${api%%.*} $n"
done | sort -k1,1 -k2,2n | awk '{newest[$1] = $3} END {for (m in newest) print newest[m]}' | while read -r n; do
    cp -L "$ROOTFS_DIR/lib/firmware/$n" "$FW_STAGE/iwlwifi/lib/firmware/$n"
done
for f in "$ROOTFS_DIR"/lib/firmware/iwlwifi-*.pnvm*; do
    [ -e "$f" ] && cp -L "$f" "$FW_STAGE/iwlwifi/lib/firmware/"
done
# Intel audio DSP firmware (Sound Open Firmware), for the same reason: on
# laptops with a digital microphone array the built-in SOF driver runs the
# sound card, and it loads the DSP firmware and topology while probing.
# Without them here the probe fails and the laptop has no sound at all.
# Only what the drivers in the kernel can use: the Intel-signed DSP images
# (SOF_ACPI is off, so no Baytrail/Broadwell ones), the HDA+DMIC
# topologies (the only machine driver built in) and the IPC4 libraries.
SOF_SRC="$ROOTFS_DIR/lib/firmware/intel"
SOF_DST="$FW_STAGE/sof/lib/firmware/intel"
mkdir -p "$FW_STAGE/sof"
if [ -d "$SOF_SRC/sof" ]; then
    mkdir -p "$SOF_DST/sof" "$SOF_DST/sof-tplg" "$SOF_DST/sof-ipc4-tplg"
    for f in "$SOF_SRC"/sof/sof-*.ri; do
        case "$(basename "$f")" in sof-bdw.ri|sof-byt.ri|sof-cht.ri) continue ;; esac
        [ -e "$f" ] && cp -L "$f" "$SOF_DST/sof/"
    done
    for d in "$SOF_SRC"/sof-ipc4/*/; do
        p=$(basename "$d")
        for f in "$d"sof-*.ri; do
            [ -e "$f" ] || continue
            mkdir -p "$SOF_DST/sof-ipc4/$p"
            cp -L "$f" "$SOF_DST/sof-ipc4/$p/"
        done
    done
    [ -d "$SOF_SRC/sof-ipc4-lib" ] && cp -a "$SOF_SRC/sof-ipc4-lib" "$SOF_DST/"
    for t in sof-tplg sof-ipc4-tplg; do
        for f in "$SOF_SRC/$t"/sof-hda-generic*.tplg; do
            [ -e "$f" ] && cp -L "$f" "$SOF_DST/$t/"
        done
    done
    # Meteor Lake and newer look in sof-ace-tplg (a link in the package)
    [ -L "$SOF_SRC/sof-ace-tplg" ] && cp -a "$SOF_SRC/sof-ace-tplg" "$SOF_DST/"
    # xz'd one by one (20 MB -> a third of that to read at boot); the
    # kernel's loader takes NAME.xz when NAME isn't there, and its xz
    # decoder needs the crc32 check.
    find "$SOF_DST" -type f -exec xz -9 -C crc32 {} +
fi
# Same timing for the Wi-Fi regulatory database: cfg80211 is built in and
# reads it at startup, so without it Wi-Fi falls back to the most
# restrictive worldwide channel rules.
for f in regulatory.db regulatory.db.p7s; do
    for src in "$ROOTFS_DIR/lib/firmware/$f" "$ROOTFS_DIR/lib/firmware/$f.zst"; do
        if [ -f "$src" ]; then
            mkdir -p "$STAGE/lib/firmware"
            cp -a "$src" "$STAGE/lib/firmware/"
        fi
    done
done

cat > "$STAGE/init" << 'INIT_EOF'
#!/bin/sh
PATH=/sbin:/bin:/usr/sbin:/usr/bin

mkdir -p /proc /sys /dev /run /tmp /mnt/root

mount -t proc proc /proc 2>/dev/null || echo "[INIT] WARN: could not mount proc"
mount -t sysfs sysfs /sys 2>/dev/null || echo "[INIT] WARN: could not mount sysfs"
mount -t devtmpfs devtmpfs /dev 2>/dev/null || echo "[INIT] WARN: could not mount devtmpfs"
mkdir -p /dev/pts
mount -t devpts devpts /dev/pts 2>/dev/null || true

if [ -e /proc/sys/kernel/hotplug ]; then
    ( echo /sbin/mdev > /proc/sys/kernel/hotplug ) 2>/dev/null || true
fi
# Drivers this kernel has as modules (phones; none on PCs)
for KO in /lib/early/*.ko; do
    [ -e "$KO" ] && { /sbin/insmod "$KO" || echo "[INIT] WARN: could not load $KO"; }
done
[ -x /sbin/mdev ] && /sbin/mdev -s 2>/dev/null || true

# Boot animation: only with "splash" on the kernel command line (the debug
# boot entry leaves it off and shows every message). /init's own messages
# then go to the kernel log (dmesg) instead of the screen.
SPLASH=
if grep -qw splash /proc/cmdline 2>/dev/null && [ -x /bin/bootsplash ]; then
    SPLASH=1
    /bin/bootsplash --daemon </dev/null >/dev/null 2>&1 &
    exec >/dev/kmsg 2>&1
fi
splash() { [ -n "$SPLASH" ] && /bin/bootsplash "$@" >/dev/null 2>&1; return 0; }
# Boot timing marks: the kernel timestamps them; nexa-boottime reads them
# back from the kernel log once the system is up.
bootmark() { echo "nexa-boot: $1" > /dev/kmsg 2>/dev/null; return 0; }
bootmark initramfs
splash 5 "Starting NexaOS..."

ensure_block_node() {
    DEV="$1"
    [ -b "/dev/$DEV" ] && return 0
    # /sys/block/$DEV only has a "dev" file for a *whole disk* (e.g.
    # /sys/block/sda/dev) -- a partition's is under its parent instead
    # (/sys/block/sda/sda3/dev, not /sys/block/sda3/dev). /sys/class/block
    # is the flat namespace that has every disk AND every partition as a
    # direct entry, so it resolves both uniformly. Found by hand: an
    # installed system on a non-virtio disk (e.g. plain IDE/AHCI) failed to
    # boot because this fallback silently did nothing for the root
    # partition specifically -- devtmpfs/mdev hadn't auto-created its node
    # yet, and this path never found it to mknod it manually either.
    SYSDEV_FILE="/sys/class/block/$DEV/dev"
    if [ -f "$SYSDEV_FILE" ]; then
        MAJOR=$(cut -d: -f1 "$SYSDEV_FILE")
        MINOR=$(cut -d: -f2 "$SYSDEV_FILE")
        echo "[INIT] Creating /dev/$DEV ($MAJOR:$MINOR)"
        mknod "/dev/$DEV" b "$MAJOR" "$MINOR" 2>/dev/null || true
    fi
}

try_mount_root() {
    DEV="$1"
    ensure_block_node "$DEV"
    [ -b "/dev/$DEV" ] || return 1
    echo "[INIT] Attempting to mount /dev/$DEV..."
    if mount -t ext4 "/dev/$DEV" /mnt/root 2>/dev/null; then
        echo "[INIT] Successfully mounted /dev/$DEV"
        if [ -x /mnt/root/sbin/init ]; then
            echo "[INIT] Found /sbin/init, executing switch_root..."
            splash 35 "Starting services..."
            bootmark root-found
            bootmark switch-root
            exec switch_root /mnt/root /sbin/init
        fi
        echo "[INIT] ERROR: /sbin/init not found in /mnt/root"
        umount /mnt/root 2>/dev/null || true
    fi
    return 1
}

# nexa.live is only on the live ISO/USB's own boot entries (build-iso.sh).
# It skips the installed-disk search below entirely: on a real PC that search
# would happily mount and boot any other Linux it found on the internal disk.
LIVE=
grep -qw nexa.live /proc/cmdline 2>/dev/null && LIVE=1

if [ -z "$LIVE" ]; then
splash 12 "Looking for the system disk..."
echo "[INIT] Waiting for block device..."
TIMEOUT=20
COUNTER=0
while [ $COUNTER -lt $TIMEOUT ]; do
    if grep -qE " (sd|vd|hd|xvd)[a-z]$| nvme[0-9]+n[0-9]+$" /proc/partitions 2>/dev/null; then
        echo "[INIT] Found block device in /proc/partitions"
        break
    fi
    sleep 1
    COUNTER=$((COUNTER + 1))
done

ROOT_FROM_CMDLINE=$(sed -n 's/.*root=\([^ ]*\).*/\1/p' /proc/cmdline 2>/dev/null | sed 's#^/dev/##')
if [ -n "$ROOT_FROM_CMDLINE" ]; then
    echo "[INIT] Trying root= from cmdline: /dev/$ROOT_FROM_CMDLINE"
    try_mount_root "$ROOT_FROM_CMDLINE"
fi

for DEV in vda sda hda xvda nvme0n1; do
    try_mount_root "$DEV"
done

# The whole-disk names above only help when the disk itself IS the root
# filesystem; a normal installed system has root on a *partition*, and the
# device name a partition gets (e.g. vdb3 at install time) is not guaranteed
# to match what it's called on a later boot -- it depends on which bus/slot
# the disk is attached to (seen in practice: the same disk was vdb during
# install, but sda when booted alone under a different QEMU disk
# interface). grub.cfg's root= is only a hint, so on a mismatch, fall back
# to trying every partition of every detected disk. The disk can be visible
# here before the kernel finishes registering its partitions, so retry
# briefly rather than scanning once and giving up.
for SYSDEV in /sys/block/vd* /sys/block/sd* /sys/block/hd* /sys/block/xvd* /sys/block/nvme*n*; do
    [ -e "$SYSDEV" ] || continue
    DEV=$(basename "$SYSDEV")
    case "$DEV" in
        loop*|ram*|sr*|fd*) continue ;;
    esac
    PART_TRIES=0
    while [ "$PART_TRIES" -lt 10 ]; do
        FOUND_PART=
        for PART in "$SYSDEV"/"$DEV"*; do
            [ -e "$PART/dev" ] || continue
            FOUND_PART=1
            try_mount_root "$(basename "$PART")"
        done
        [ -n "$FOUND_PART" ] && break
        PART_TRIES=$((PART_TRIES + 1))
        sleep 0.5
    done
done

fi  # end of installed-disk search (skipped for nexa.live)

# Live boot: the ISO carries the same nexa.img this script mounts directly on
# real disk boots, just embedded as a plain file at its root -- loop-mount it
# read-only and layer a tmpfs on top via overlayfs so the session is normally
# writable but discards changes on reboot, like any other live CD.
#
# The medium can be a CD/DVD (sr0, iso9660), a USB stick written by Rufus
# in DD mode (the hybrid ISO's iso9660 on the whole disk, e.g. sdb) or in
# ISO mode (files copied onto a FAT32/exFAT/NTFS partition, e.g. sdb1), so
# every block device is checked. USB sticks can take several seconds to
# show up after the kernel starts, hence the retry loop.
if [ -n "$LIVE" ]; then
    echo "[INIT] Live boot requested; looking for nexa.img..."
    splash 12 "Looking for NexaOS..."
else
    echo "[INIT] No direct root device found; trying live boot..."
fi
mkdir -p /mnt/cdrom
LIVE_DEV=
LIVE_TRIES=0
# Looked for every 0.2 s (up to 30 s): the stick usually appears a moment
# after the first look, and a whole second between looks was mostly waiting.
while [ -z "$LIVE_DEV" ] && [ "$LIVE_TRIES" -lt 150 ]; do
    for SYSDEV in /sys/class/block/*; do
        [ -e "$SYSDEV" ] || continue
        DEV=$(basename "$SYSDEV")
        case "$DEV" in
            loop*|ram*|zram*) continue ;;
        esac
        ensure_block_node "$DEV"
        [ -b "/dev/$DEV" ] || continue
        for FS in iso9660 vfat exfat ntfs3; do
            if mount -t "$FS" -o ro "/dev/$DEV" /mnt/cdrom 2>/dev/null; then
                if [ -f /mnt/cdrom/nexa.img ]; then
                    echo "[INIT] Found nexa.img on /dev/$DEV ($FS)"
                    splash 25 "Loading the system..."
                    LIVE_DEV=$DEV
                    break 2
                fi
                umount /mnt/cdrom 2>/dev/null || true
            fi
        done
    done
    [ -n "$LIVE_DEV" ] && break
    LIVE_TRIES=$((LIVE_TRIES + 1))
    sleep 0.2
done

if [ -n "$LIVE_DEV" ] && [ -f /mnt/cdrom/nexa.img ]; then
    # A whole-disk medium (a USB stick written in DD mode) is remounted
    # through a loop device: Linux refuses to mount a partition of a disk a
    # filesystem holds directly, and the persistence partition (below) is on
    # this same stick. CDs (sr*) and partitions (Rufus ISO mode) stay as is.
    if [ ! -e "/sys/class/block/$LIVE_DEV/partition" ]; then
        case "$LIVE_DEV" in
            sr*) ;;
            *)
                MEDIUM_FS=$(grep " /mnt/cdrom " /proc/mounts | cut -d' ' -f3)
                [ -b /dev/loop1 ] || mknod /dev/loop1 b 7 1
                if umount /mnt/cdrom && losetup -r /dev/loop1 "/dev/$LIVE_DEV" \
                    && mount -t "$MEDIUM_FS" -o ro /dev/loop1 /mnt/cdrom; then
                    echo "[INIT] Medium /dev/$LIVE_DEV mounted through /dev/loop1"
                else
                    losetup -d /dev/loop1 2>/dev/null
                    mount -t "$MEDIUM_FS" -o ro "/dev/$LIVE_DEV" /mnt/cdrom
                fi
                ;;
        esac
    fi
    # Persistent live USB: a partition labelled NEXA_PERSIST on the same
    # stick (made by Settings > System, see nexa_common/persist.py) keeps
    # changes instead of RAM, and NexaOS updates (tools/nexa-update).
    PERSIST_DEV=
    # The disk of the medium, which may itself be one of its partitions (a
    # phone's; a stick made in ISO mode).
    LIVE_DISK=$LIVE_DEV
    [ -e "/sys/class/block/$LIVE_DEV/partition" ] && \
        LIVE_DISK=$(basename "$(dirname "$(readlink -f "/sys/class/block/$LIVE_DEV")")")
    for P in /sys/class/block/*; do
        [ -e "$P/partition" ] || continue
        [ "$(basename "$(dirname "$(readlink -f "$P")")")" = "$LIVE_DISK" ] || continue
        N=$(basename "$P")
        ensure_block_node "$N"
        if /bin/busybox blkid "/dev/$N" 2>/dev/null | grep -q 'LABEL="NEXA_PERSIST"'; then
            PERSIST_DEV=$N
            break
        fi
    done
    # nexa.nopersist: start without the saved changes (an update's ISO is
    # still read from there, without writing).
    NOPERSIST=
    grep -qw nexa.nopersist /proc/cmdline 2>/dev/null && NOPERSIST=1
    UPDATE=$(sed -n 's/.*nexa\.update=\([A-Za-z0-9][A-Za-z0-9._-]*\).*/\1/p' /proc/cmdline 2>/dev/null)
    [ -n "$NOPERSIST" ] && [ -z "$UPDATE" ] && PERSIST_DEV=
    if [ -n "$PERSIST_DEV" ]; then
        mkdir -p /mnt/persist
        MODE=rw
        [ -n "$NOPERSIST" ] && MODE=ro
        if ! mount -t ext4 -o "$MODE,noatime" "/dev/$PERSIST_DEV" /mnt/persist 2>/dev/null; then
            echo "[INIT] WARN: could not mount /dev/$PERSIST_DEV; changes will not be saved"
            PERSIST_DEV=
        fi
    fi
    # Started from an update (the boot menu read this kernel out of its ISO):
    # the system comes from the same ISO.
    IMG_FROM=/mnt/cdrom
    if [ -n "$UPDATE" ] && [ -n "$PERSIST_DEV" ] && [ -f "/mnt/persist/nexaos/updates/$UPDATE" ]; then
        mkdir -p /mnt/update
        [ -b /dev/loop2 ] || mknod /dev/loop2 b 7 2
        if losetup -r /dev/loop2 "/mnt/persist/nexaos/updates/$UPDATE" \
            && mount -t iso9660 -o ro /dev/loop2 /mnt/update && [ -f /mnt/update/nexa.img ]; then
            IMG_FROM=/mnt/update
            echo "[INIT] Starting the update $UPDATE"
        else
            echo "[INIT] WARN: could not open the update $UPDATE; using what's on the disk"
        fi
    fi
    # Read ahead what this boot will need (recorded on a reference boot by
    # `make preload-map`), in the background while the system starts.
    if [ -x /bin/nexa-preload ] && [ -f $IMG_FROM/boot/nexa-preload.map ]; then
        /bin/nexa-preload replay $IMG_FROM/nexa.img $IMG_FROM/boot/nexa-preload.map >/dev/null 2>&1 &
    fi
    echo "[INIT] Setting up loop + overlay..."
    mkdir -p /mnt/lower /mnt/live
    # noload: nexa.img's ext4 journal may be "dirty" (not cleanly unmounted --
    # a previous disk boot that was powered off rather than shut down leaves
    # it this way) and a read-only mount can't replay a journal to clean it,
    # so without this a dirty image would refuse to mount at all here. Safe
    # to skip replay: this filesystem is only ever the read-only lower layer
    # of the live overlay below, never written to directly.
    if losetup /dev/loop0 $IMG_FROM/nexa.img 2>/dev/null \
        && mount -t ext4 -o ro,noload /dev/loop0 /mnt/lower 2>/dev/null; then
        # system-<id> holds system changes for this exact nexa.img; a newer
        # image starts a new one, with what was set up carried into it, and
        # keeps the one before (to go back to). home/ is shared by all.
        SAVE=
        # What is kept is on the saved-files partition; on a phone it is on
        # one of its own, encrypted (power/nexa-open-private), and that one
        # keeps only what the start menu has to read: the updates.
        KEEP=/mnt/persist
        PRIVATE_DEV=
        for P in /sys/class/block/*; do
            grep -qx PARTNAME=nexa-private "$P/uevent" 2>/dev/null || continue
            [ "$(basename "$(dirname "$(readlink -f "$P")")")" = "$LIVE_DISK" ] && PRIVATE_DEV=$(basename "$P")
        done
        if [ -n "$PRIVATE_DEV" ] && [ -n "$PERSIST_DEV" ] && [ -z "$NOPERSIST" ] \
            && [ -x /mnt/lower/usr/local/bin/nexa-open-private ]; then
            ensure_block_node "$PRIVATE_DEV"
            mkdir -p /mnt/persist/nexaos/look/nexa /mnt/private
            for D in dev proc sys; do mount -o bind /$D /mnt/lower/$D; done
            mount -t tmpfs -o mode=755 tmpfs /mnt/lower/run
            mount -t tmpfs tmpfs /mnt/lower/tmp
            mkdir -p /mnt/lower/run/saved
            mount -o bind /mnt/persist/nexaos /mnt/lower/run/saved
            chroot /mnt/lower /usr/local/bin/nexa-open-private "/dev/$PRIVATE_DEV"
            OPENED=$?
            [ -e /mnt/lower/run/opened ] && PIN_GIVEN=1
            umount /mnt/lower/run/saved
            for D in tmp run sys proc dev; do umount /mnt/lower/$D 2>/dev/null || umount -l /mnt/lower/$D; done
            [ "$OPENED" = 3 ] && { sync; poweroff -f; }
            if [ "$OPENED" = 0 ] && mount -t ext4 -o noatime /dev/mapper/nexa-private /mnt/private; then
                KEEP=/mnt/private
            else
                echo "[INIT] WARN: the encrypted files could not be opened; starting without them"
                NOPERSIST=1
                CLOSED=1
            fi
        fi
        if [ -n "$PERSIST_DEV" ] && [ -z "$NOPERSIST" ]; then
            IMG_ID=$(/bin/busybox stat -c '%s-%Y' $IMG_FROM/nexa.img)
            SYSDIR=
            if [ -x /bin/nexa-update ]; then
                SYSDIR=$(/bin/nexa-update layers $KEEP "$IMG_ID" /mnt/lower) || SYSDIR=
            fi
            [ -n "$SYSDIR" ] || SYSDIR=$KEEP/system-$IMG_ID
            mkdir -p "$SYSDIR/upper" "$SYSDIR/work" $KEEP/home
            UPPER=$SYSDIR/upper
            WORK=$SYSDIR/work
            SAVE=1
            echo "[INIT] Keeping changes on /dev/$PERSIST_DEV"
            splash 30 "Opening your saved files..."
        fi
        if [ -z "$SAVE" ]; then
            mount -t tmpfs -o size=1G tmpfs /mnt/live
            mkdir -p /mnt/live/upper /mnt/live/work
            UPPER=/mnt/live/upper
            WORK=/mnt/live/work
        fi
        if mount -t overlay overlay \
            -o lowerdir=/mnt/lower,upperdir="$UPPER",workdir="$WORK" \
            /mnt/root 2>/dev/null; then
            echo "[INIT] Live overlay mounted"
            bootmark root-found
            if [ -n "$SAVE" ]; then
                # /home lives on the partition itself (not in system-<id>),
                # seeded from the image the first time.
                [ -n "$(ls -A $KEEP/home 2>/dev/null)" ] || cp -a /mnt/root/home/. $KEEP/home/
                mount -o bind $KEEP/home /mnt/root/home
                if [ "$KEEP" = /mnt/private ]; then
                    # How the screen that asks for the PIN looks next time:
                    # nothing private, and only plain, short files.
                    LOOK=/mnt/persist/nexaos/look
                    for F in clock phone-sky; do
                        FROM=$KEEP/home/user/.config/nexa/$F
                        rm -f "$LOOK/nexa/$F"
                        [ -f "$FROM" ] && [ ! -L "$FROM" ] && head -c 16 "$FROM" > "$LOOK/nexa/$F"
                    done
                    chroot /mnt/root cat /etc/localtime > "$LOOK/localtime" 2>/dev/null
                    mkdir -p /mnt/root/mnt/nexa-private
                    mount -o move /mnt/private /mnt/root/mnt/nexa-private
                    # The PIN was just given: the lock screen needn't ask
                    # again (power/nexa-login-lock). OpenRC keeps this /run.
                    if [ -n "$PIN_GIVEN" ] && mount -t tmpfs -o mode=755,nosuid,nodev tmpfs /mnt/root/run; then
                        : > /mnt/root/run/nexa-pin-given
                    fi
                fi
                mkdir -p /mnt/root/mnt/nexa-persist
                mount -o move /mnt/persist /mnt/root/mnt/nexa-persist \
                    || echo "[INIT] WARN: could not move the persistence mount"
            fi
            # Said on the screen by power/nexa-hello.
            if [ -n "$CLOSED" ] && mount -t tmpfs -o mode=755,nosuid,nodev tmpfs /mnt/root/run; then
                : > /mnt/root/run/nexa-files-closed
            fi
            # A phone's boot animation has the sky of its lock screen.
            [ -e /mnt/root/etc/nexa/phone ] && splash --sky /mnt/root
            # The update's ISO (and, with nexa.nopersist, the partition it's
            # on) stays in view while the system runs from it.
            if [ "$IMG_FROM" = /mnt/update ]; then
                mkdir -p /mnt/root/mnt/nexa-update
                mount -o move /mnt/update /mnt/root/mnt/nexa-update 2>/dev/null
                if [ -z "$SAVE" ]; then
                    mkdir -p /mnt/root/mnt/nexa-update-store
                    mount -o move /mnt/persist /mnt/root/mnt/nexa-update-store 2>/dev/null
                fi
            fi
            if [ -x /mnt/root/sbin/init ]; then
                # Keep the medium visible after switch_root at a fixed path
                # so the OS installer can tell which disk it is and never
                # offer to wipe the USB stick the session is running from
                # (see diskinstall._live_medium_disk).
                mkdir -p /mnt/root/mnt/nexa-live
                mount -o move /mnt/cdrom /mnt/root/mnt/nexa-live 2>/dev/null \
                    || echo "[INIT] WARN: could not move live medium mount"
                echo "[INIT] Found /sbin/init, executing switch_root (live)..."
                splash 35 "Starting services..."
                bootmark switch-root
                exec switch_root /mnt/root /sbin/init
            fi
            echo "[INIT] ERROR: /sbin/init not found in live overlay"
        else
            echo "[INIT] ERROR: overlay mount failed"
        fi
    else
        echo "[INIT] ERROR: loop/ext4 mount of nexa.img failed"
    fi
fi

# Boot failed: give the screen and console back so the error is visible.
if [ -n "$SPLASH" ]; then
    /bin/bootsplash --quit >/dev/null 2>&1
    exec </dev/console >/dev/console 2>&1
fi
echo "[INIT] ERROR: Could not mount any block device"
ls -la /dev/ | grep -E '^b' || true
echo "[INIT] Dropping to emergency shell..."
exec /bin/sh
INIT_EOF
chmod +x "$STAGE/init"

# Three archives: the core (gzip), and Intel Wi-Fi and Intel audio DSP
# firmware (stored as plain cpio: the Wi-Fi files are zstd-compressed
# already). The kernel unpacks archives laid end to end, so $OUT - the one
# installed systems and direct QEMU boots use - is simply all of them
# together. (The GPU firmware archives of older builds are removed.)
dir=$(dirname "$OUT")
rm -f "$dir/initramfs-i915.cpio" "$dir/initramfs-amdgpu.cpio"
( cd "$STAGE" && find . -print0 | cpio --null -o --format=newc 2>/dev/null | gzip -9 ) > "$dir/initramfs-core.cpio.gz"
# The kernel skips an uncompressed archive that doesn't start at a multiple of
# 4 bytes ("invalid magic"): pad the core, or the firmware goes missing
# whenever its size happens not to be one.
core=$dir/initramfs-core.cpio.gz
truncate -s "$(( ($(stat -c %s "$core") + 3) / 4 * 4 ))" "$core"
for fwdir in iwlwifi sof; do
    mkdir -p "$FW_STAGE/$fwdir"
    ( cd "$FW_STAGE/$fwdir" && find . -print0 | cpio --null -o --format=newc 2>/dev/null ) > "$dir/initramfs-$fwdir.cpio"
done
cat "$dir/initramfs-core.cpio.gz" "$dir/initramfs-iwlwifi.cpio" "$dir/initramfs-sof.cpio" > "$OUT"
echo "[OK] initramfs: core $(du -h "$dir/initramfs-core.cpio.gz" | cut -f1), Intel Wi-Fi $(du -h "$dir/initramfs-iwlwifi.cpio" | cut -f1), Intel audio DSP $(du -h "$dir/initramfs-sof.cpio" | cut -f1); all together $(du -h "$OUT" | cut -f1)"
