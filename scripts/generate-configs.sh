#!/bin/bash
# Generate configuration files for NexaOS
set -e

ROOTFS_DIR="${1:-.}"
MNT_DIR="${2:-.}"

# Check if running for rootfs or mounted disk
IS_ROOTFS=true
[[ -d "$MNT_DIR/etc" && "$MNT_DIR" != "." ]] && IS_ROOTFS=false

echo "[*] Generating init script..."
cat > "$ROOTFS_DIR/init" << 'INIT_EOF'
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

if [ -x /sbin/mdev ]; then
    /sbin/mdev -s 2>/dev/null || true
fi

ensure_block_node() {
    DEV="$1"
    [ -b "/dev/$DEV" ] && return 0

    # /sys/block/$DEV only has a "dev" file for a *whole disk* (e.g.
    # /sys/block/sda/dev). A partition's is under its parent instead
    # (/sys/block/sda/sda3/dev, not /sys/block/sda3/dev) -- /sys/class/block
    # is the flat namespace that has every disk AND every partition as a
    # direct entry, so it resolves both uniformly. Found by hand: an
    # installed system failed to boot on a non-virtio disk because this
    # fallback silently did nothing for the root partition specifically.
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
            exec switch_root /mnt/root /sbin/init
        fi

        echo "[INIT] ERROR: /sbin/init not found in /mnt/root"
        umount /mnt/root 2>/dev/null || true
    fi

    return 1
}

# Wait for block device to initialize (IDE, VirtIO, SATA, or NVMe)
echo "[INIT] Waiting for block device..."
TIMEOUT=20
COUNTER=0
while [ $COUNTER -lt $TIMEOUT ]; do
    if grep -qE " (sd|vd|hd|xvd)[a-z]$| nvme[0-9]+n[0-9]+$" /proc/partitions 2>/dev/null; then
        echo "[INIT] Found block device in /proc/partitions"
        break
    fi
    if ls /sys/block/vd* /sys/block/sd* /sys/block/hd* /sys/block/xvd* /sys/block/nvme*n* >/dev/null 2>&1; then
        echo "[INIT] Found block device in /sys/block"
        break
    fi
    sleep 1
    COUNTER=$((COUNTER + 1))
done

echo "[INIT] Block devices in /proc/partitions:"
cat /proc/partitions 2>/dev/null | grep -v "major" || true

echo "[INIT] Block devices in /sys/block:"
ls /sys/block 2>/dev/null || true

ROOT_FROM_CMDLINE=$(sed -n 's/.*root=\([^ ]*\).*/\1/p' /proc/cmdline 2>/dev/null | sed 's#^/dev/##')
if [ -n "$ROOT_FROM_CMDLINE" ]; then
    echo "[INIT] Trying root= from cmdline: /dev/$ROOT_FROM_CMDLINE"
    try_mount_root "$ROOT_FROM_CMDLINE"
fi

for DEV in vda sda hda xvda nvme0n1; do
    try_mount_root "$DEV"
done

for SYSDEV in /sys/block/vd* /sys/block/sd* /sys/block/hd* /sys/block/xvd* /sys/block/nvme*n*; do
    [ -e "$SYSDEV" ] || continue
    DEV=$(basename "$SYSDEV")
    case "$DEV" in
        loop*|ram*|sr*|fd*) continue ;;
    esac
    try_mount_root "$DEV"

    # The disk itself can be visible here before the kernel has finished
    # registering its partitions (seen in practice: virtio disks enumerate
    # fast enough that this never showed up, but a plain IDE/AHCI-attached
    # disk under emulation left this loop with zero partition entries for a
    # moment). Give it a few short retries rather than scanning once and
    # moving on.
    PART_TRIES=0
    while [ "$PART_TRIES" -lt 10 ]; do
        FOUND_PART=
        for PART in "$SYSDEV"/"$DEV"*; do
            [ -e "$PART/dev" ] || continue
            FOUND_PART=1
            PARTDEV=$(basename "$PART")
            try_mount_root "$PARTDEV"
        done
        [ -n "$FOUND_PART" ] && break
        PART_TRIES=$((PART_TRIES + 1))
        sleep 0.5
    done
done

for DEVPATH in /dev/vd* /dev/sd* /dev/hd* /dev/xvd* /dev/nvme*n*; do
    [ -b "$DEVPATH" ] || continue
    DEV=$(basename "$DEVPATH")
    case "$DEV" in
        loop*|ram*|sr*|fd*) continue ;;
    esac
    try_mount_root "$DEV"
done

if ls /dev/[0-9]*p0 >/dev/null 2>&1; then
    echo "[INIT] Found unusual block aliases:"
    ls -l /dev/[0-9]*p0 2>/dev/null || true
    for DEVPATH in /dev/[0-9]*p0; do
        [ -b "$DEVPATH" ] || continue
        try_mount_root "$(basename "$DEVPATH")"
    done
fi

# Live-ISO fallback: no direct block-device root was found, which is normal
# when booting from an optical drive (VirtualBox et al present the ISO as a
# CD-ROM, not a disk with an ext4 filesystem on it). The ISO carries the same
# nexa.img this script mounts directly on real disk boots, just embedded as a
# plain file at its root -- loop-mount that file read-only and layer a tmpfs
# on top via overlayfs so the session is normally writable but discards
# changes on reboot, like any other live CD.
echo "[INIT] No direct root device found; trying live-ISO (CD) boot..."
mkdir -p /mnt/cdrom
for CDDEV in sr0 sr1 scd0 hdc hdd; do
    ensure_block_node "$CDDEV"
    [ -b "/dev/$CDDEV" ] || continue
    echo "[INIT] Trying CD-ROM /dev/$CDDEV..."
    if mount -t iso9660 -o ro "/dev/$CDDEV" /mnt/cdrom 2>/dev/null; then
        echo "[INIT] Mounted /dev/$CDDEV"
        break
    fi
done

if [ -f /mnt/cdrom/nexa.img ]; then
    echo "[INIT] Found nexa.img on CD, setting up loop + overlay..."
    mkdir -p /mnt/lower /mnt/live
    # noload: nexa.img's ext4 journal may be "dirty" (not cleanly unmounted --
    # a previous disk boot that was powered off rather than shut down leaves
    # it this way) and a read-only mount can't replay a journal to clean it,
    # so without this a dirty image would refuse to mount at all here. Safe
    # to skip replay: this filesystem is only ever the read-only lower layer
    # of the live overlay below, never written to directly.
    if losetup /dev/loop0 /mnt/cdrom/nexa.img 2>/dev/null \
        && mount -t ext4 -o ro,noload /dev/loop0 /mnt/lower 2>/dev/null; then
        mount -t tmpfs -o size=1G tmpfs /mnt/live
        mkdir -p /mnt/live/upper /mnt/live/work
        if mount -t overlay overlay \
            -o lowerdir=/mnt/lower,upperdir=/mnt/live/upper,workdir=/mnt/live/work \
            /mnt/root 2>/dev/null; then
            echo "[INIT] Live overlay mounted"
            if [ -x /mnt/root/sbin/init ]; then
                echo "[INIT] Found /sbin/init, executing switch_root (live CD)..."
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

echo "[INIT] ERROR: Could not mount any block device"
echo "[INIT] Available /dev entries:"
ls -la /dev/ | grep -E '^b' || true
echo "[INIT] Dropping to emergency shell..."
exec /bin/sh
INIT_EOF
chmod +x "$ROOTFS_DIR/init"

if [ "$IS_ROOTFS" = false ]; then
    echo "[*] Generating Nexa Wayland session tools..."
    mkdir -p "$MNT_DIR/usr/local/bin" "$MNT_DIR/var/log" "$MNT_DIR/run"
    cat > "$MNT_DIR/usr/local/bin/nexa-wayland-check" << 'CHECK_EOF'
#!/bin/sh
# Report the graphics/session pieces needed by the Nexa Wayland desktop.

line() {
    printf '%-18s %s\n' "$1" "$2"
}

has_cmd() {
    if command -v "$1" >/dev/null 2>&1; then
        line "$1" "OK ($(command -v "$1"))"
    else
        line "$1" "missing"
    fi
}

echo "NexaOS Wayland check"
echo "===================="
line "kernel drm" "$(ls /sys/class/drm 2>/dev/null | tr '\n' ' ')"
if [ -e /dev/dri/card0 ]; then
    line "/dev/dri/card0" "OK"
else
    line "/dev/dri/card0" "missing"
fi

if [ -d /dev/input ]; then
    line "/dev/input" "OK ($(ls /dev/input 2>/dev/null | tr '\n' ' '))"
else
    line "/dev/input" "missing"
fi

if [ -n "${XDG_RUNTIME_DIR:-}" ] && [ -d "$XDG_RUNTIME_DIR" ]; then
    line "XDG_RUNTIME_DIR" "OK ($XDG_RUNTIME_DIR)"
else
    line "XDG_RUNTIME_DIR" "missing"
fi

line "WAYLAND_DISPLAY" "${WAYLAND_DISPLAY:-unset}"
has_cmd sway
has_cmd waybar
has_cmd foot
has_cmd wofi
has_cmd seatd
has_cmd dbus-daemon

echo
echo "Start the desktop with: nexa-session"
CHECK_EOF
    chmod +x "$MNT_DIR/usr/local/bin/nexa-wayland-check"

    cat > "$MNT_DIR/usr/local/bin/nexa-session" << 'SESSION_EOF'
#!/bin/sh
# Start the Nexa Wayland desktop, with diagnostics and framebuffer fallback.

MODE="${1:-}"
# Whose desktop: nexa-sessiond says (Switch person starts other people's);
# started by hand, the first account's (uid 1000, whatever the installer
# named it).
NEXA_USER="${NEXA_SESSION_USER:-$(awk -F: '$3 == 1000 { print $1; exit }' /etc/passwd)}"
NEXA_UID=$(id -u "$NEXA_USER" 2>/dev/null || echo 1000)
NEXA_GID=$(id -g "$NEXA_USER" 2>/dev/null || echo 1000)
export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$NEXA_UID}"
export NEXA_WAYLAND_DISPLAY="${WAYLAND_DISPLAY:-wayland-0}"
NEXA_SESSION_PRIMARY="${NEXA_SESSION_PRIMARY:-1}"

mkdir -p "$XDG_RUNTIME_DIR" /run/dbus /var/log
chmod 700 "$XDG_RUNTIME_DIR" 2>/dev/null || true
chown "$NEXA_UID:$NEXA_GID" "$XDG_RUNTIME_DIR" 2>/dev/null || true

if [ "$MODE" = "--check" ]; then
    exec /usr/local/bin/nexa-wayland-check
fi

/usr/local/bin/nexa-wayland-check || true

# D-Bus and seatd come from OpenRC, which may still be starting them (the
# boot starts services side by side). Wait for their sockets first; only if
# they never appear start a copy here. Starting one at once raced OpenRC's
# own and left two seatds (or two buses) fighting over one socket.
wait_for_socket() {
    i=0
    while [ ! -S "$1" ] && [ $i -lt 50 ]; do
        sleep 0.1
        i=$((i + 1))
    done
    [ -S "$1" ]
}

if command -v dbus-daemon >/dev/null 2>&1 && ! wait_for_socket /run/dbus/system_bus_socket \
        && ! pidof dbus-daemon >/dev/null 2>&1; then
    dbus-daemon --system --fork >/var/log/dbus.log 2>&1 || true
fi

if command -v seatd >/dev/null 2>&1; then
    if ! wait_for_socket /run/seatd.sock && ! pidof seatd >/dev/null 2>&1; then
        seatd -g seat >/var/log/seatd.log 2>&1 &
        wait_for_socket /run/seatd.sock || true
    fi
    export LIBSEAT_BACKEND=seatd
fi

# Boot timing (nexa-boottime): services are up as far as the desktop needs.
# Root's marks go to the kernel log, which users can't read: collected again
# into /run/nexa-boot.json (inittab collected the earlier ones).
[ "$NEXA_SESSION_PRIMARY" = 1 ] && { nexa-boottime mark desktop-starting; nexa-boottime collect; } >/dev/null 2>&1

if command -v sway >/dev/null 2>&1; then
    # The boot animation stays up until Sway itself ends it (its config's
    # first exec, nexa-boot-finish --handover).
    SWAY_CMD="sway"
    if [ -f /etc/sway/config ]; then
        SWAY_CMD="sway -c /etc/sway/config"
    fi

    export WLR_BACKENDS="${WLR_BACKENDS:-drm,libinput}"
    export XDG_SESSION_TYPE=wayland
    # The renderer: a user's desktop gets it from nexa-desktop, which uses
    # the GPU (gles2) on a real GPU driver and the CPU (pixman) otherwise,
    # falling back to pixman when the GPU fails. Hardware EGL depends on the
    # GPU actually exposing 3D acceleration (VirtualBox's VMSVGA reports "No
    # 3D enabled" unless the VM has it switched on), and without it sway
    # doesn't fall back on its own: it fails to create a renderer and exits.
    # A WLR_RENDERER set here (kernel command line, /etc/profile) is kept.
    if [ -n "$NEXA_USER" ]; then
        # waybar (and other apps) expect a session bus; without one, glib's
        # dbus autolaunch tries to use X11 and fails ("Cannot autolaunch
        # D-Bus without X11 $DISPLAY"), so give them a real one instead of
        # only the --system bus started above. dbus-run-session starts a
        # private session bus, exports DBUS_SESSION_BUS_ADDRESS, and execs
        # its argument.
        DBUS_RUN="dbus-run-session --"
        command -v dbus-run-session >/dev/null 2>&1 || DBUS_RUN=""
        exec su "$NEXA_USER" -c "unset WAYLAND_DISPLAY; export XDG_RUNTIME_DIR='$XDG_RUNTIME_DIR'; export LIBSEAT_BACKEND='${LIBSEAT_BACKEND:-}'; export WLR_BACKENDS='$WLR_BACKENDS'; ${WLR_RENDERER:+export WLR_RENDERER='$WLR_RENDERER';} export XDG_SESSION_TYPE=wayland; export GSETTINGS_BACKEND=keyfile; export NEXA_SESSION_PRIMARY='$NEXA_SESSION_PRIMARY'; exec $DBUS_RUN /usr/local/bin/nexa-desktop"
    fi

    # No user (the root fallback): the CPU renderer, which always works.
    export WLR_RENDERER="${WLR_RENDERER:-pixman}"
    unset WAYLAND_DISPLAY
    exec $SWAY_CMD
fi

echo "Sway is not installed in this image yet."
echo "Rebuild with: make disk"

if [ "$MODE" = "--wayland-only" ]; then
    exit 1
fi

if [ -x /apps/desktop-gui/run ]; then
    echo "Falling back to the Nexa framebuffer desktop."
    exec /apps/desktop-gui/run
fi

echo "No graphical fallback found; opening a shell."
exec /bin/sh -l
SESSION_EOF
    chmod +x "$MNT_DIR/usr/local/bin/nexa-session"

    # No console on tty1: it used to open a root shell there with no login
    # (anyone pressing Ctrl+Alt+F1 got root), and its text flashed up during
    # boot before the desktop. tty1 belongs to the desktop; a normal login
    # prompt for recovery is on tty2 (Ctrl+Alt+F2, password required).
    rm -f "$MNT_DIR/usr/local/bin/nexa-console"

    echo "[*] Generating Sway init service..."
    mkdir -p "$MNT_DIR/etc/init.d"
    cat > "$MNT_DIR/etc/init.d/sway" << 'SWAY_EOF'
#!/sbin/openrc-run
description="Start the Nexa desktop sessions"

depend() {
    need localmount
    use dbus seatd
    # nexa-gpu: the real graphics driver owns the screen before the desktop opens it.
    after devfs nexa-gpu
}

# nexa-sessiond (Rust) runs everyone's desktop: the first person's at
# boot, others' when someone picks "Switch person", each on its own VT. It
# restarts the first desktop after "Log out" (the new one opens locked, see
# nexa-login-lock) and goes back after someone else signs out.
# Without nexa-sessiond (an image built without it), the old loop below
# keeps the first person's desktop running, as before.
start() {
    ebegin "Starting the Nexa desktop sessions"
    mkdir -p /var/log
    rm -f /run/nexa-session.stop
    if [ -x /usr/local/bin/nexa-sessiond ]; then
        /usr/local/bin/nexa-sessiond serve </dev/null >>/var/log/nexa-session.log 2>&1 &
        echo $! > /run/nexa-session.pid
        eend 0
        return
    fi
    (
        quick=0
        while [ ! -f /run/nexa-session.stop ]; do
            began=$(date +%s)
            /usr/local/bin/nexa-session --wayland-only >>/var/log/nexa-session.log 2>&1
            [ -f /run/nexa-session.stop ] && break
            echo "$(date '+%F %T') session ended after $(( $(date +%s) - began )) s; starting a new one" >>/var/log/nexa-session.log
            # Logging out ends everything the old session started: its
            # background services otherwise kept running, pointed at the
            # old desktop, and failed in a loop next to the new copies.
            pkill -TERM -U 1000 2>/dev/null || true
            sleep 1
            pkill -KILL -U 1000 2>/dev/null || true
            if [ $(( $(date +%s) - began )) -lt 10 ]; then quick=$((quick + 1)); else quick=0; fi
            if [ $quick -ge 5 ]; then
                echo "nexa-session: ended 5 times in a row within 10 s; not starting it again" >>/var/log/nexa-session.log
                break
            fi
            sleep 1
        done
    ) &
    echo $! > /run/nexa-session.pid
    eend 0
}

stop() {
    ebegin "Stopping Nexa Wayland session"
    touch /run/nexa-session.stop
    if [ -f /run/nexa-session.pid ]; then
        kill "$(cat /run/nexa-session.pid)" 2>/dev/null || true
        rm -f /run/nexa-session.pid
    fi
    pkill -x sway 2>/dev/null || true
    pkill -x Hyprland 2>/dev/null || true
    eend 0
}
SWAY_EOF
    chmod +x "$MNT_DIR/etc/init.d/sway"

    mkdir -p "$MNT_DIR/etc/runlevels/default"
    ln -sf /etc/init.d/sway "$MNT_DIR/etc/runlevels/default/sway"
    [ -x "$MNT_DIR/etc/init.d/dbus" ] && ln -sf /etc/init.d/dbus "$MNT_DIR/etc/runlevels/default/dbus"
    [ -x "$MNT_DIR/etc/init.d/seatd" ] && ln -sf /etc/init.d/seatd "$MNT_DIR/etc/runlevels/default/seatd"
    # Without a running udev, DRM/input device nodes are created by devtmpfs
    # with default root:root ownership, so sway (running as "user") can't open
    # /dev/dri/card0 (EGL_NOT_INITIALIZED / "DRI2: failed to load driver").
    # eudev's rules (lib/udev/rules.d/50-udev-default.rules) chgrp those to
    # "video", which "user" is a member of.
    [ -x "$MNT_DIR/etc/init.d/udev" ] && ln -sf /etc/init.d/udev "$MNT_DIR/etc/runlevels/default/udev"
    [ -x "$MNT_DIR/etc/init.d/udev-trigger" ] && ln -sf /etc/init.d/udev-trigger "$MNT_DIR/etc/runlevels/default/udev-trigger"

    # The GPU drivers (i915, xe, amdgpu, nouveau) are loadable modules, so
    # their firmware comes from the system disk and a machine only loads its
    # own. udev's coldplug would load them too, but in the background: the
    # desktop could start on the firmware framebuffer (simpledrm) and lose it
    # a moment later when the real driver takes the screen over. This loads
    # the driver of each display adapter first, then lets udev finish making
    # its device nodes, and the desktop waits for it. With "nomodeset" (the
    # safe graphics boot entry) the drivers decline and simpledrm stays.
    cat > "$MNT_DIR/etc/init.d/nexa-gpu" << 'GPU_EOF'
#!/sbin/openrc-run
description="Load the graphics driver before the desktop starts"

depend() {
    need udev
    after udev-trigger
    before sway
}

start() {
    ebegin "Loading the graphics driver"
    local d
    for d in /sys/bus/pci/devices/*; do
        case "$(cat "$d/class" 2>/dev/null)" in 0x03*) ;; *) continue ;; esac
        # Already driven (a built-in driver, or udev was quicker).
        [ -e "$d/driver" ] && continue
        modprobe -b -q "$(cat "$d/modalias")" 2>/dev/null || true
    done
    udevadm settle -t 10 2>/dev/null || true
    eend 0
}
GPU_EOF
    chmod +x "$MNT_DIR/etc/init.d/nexa-gpu"
    ln -sf /etc/init.d/nexa-gpu "$MNT_DIR/etc/runlevels/default/nexa-gpu"
    chown -R user:user "$MNT_DIR/home/user" 2>/dev/null || true

    echo "[*] Generating network (DHCP) service..."
    # No /etc/network/interfaces + ifupdown-ng setup here on purpose: that
    # requires knowing the NIC's name ahead of time (eth0 under QEMU, but
    # enp0s3/ens18/... elsewhere), which this OS can't predict. This instead
    # DHCPs every non-loopback interface it finds at boot, so it works the
    # same whether the underlying NIC is virtio-net, e1000, or a VirtualBox
    # adapter, without hardcoding a name.
    cat > "$MNT_DIR/etc/init.d/netdhcp" << 'NETDHCP_EOF'
#!/sbin/openrc-run
description="DHCP every detected network interface (udhcpc)"

depend() {
    need localmount
    after modules
    before sshd
    provide net
}

start() {
    ebegin "Starting network interfaces (DHCP)"
    local path
    # Adapters that appear later (USB Ethernet, a driver reloaded) get the
    # same through udev (70-nexa-net.rules).
    for path in /sys/class/net/*; do
        /usr/local/bin/nexa-net-up "$(basename "$path")"
    done
    eend 0
}

stop() {
    ebegin "Stopping network interfaces"
    local pf
    for pf in /run/udhcpc.*.pid; do
        [ -f "$pf" ] || continue
        kill "$(cat "$pf")" 2>/dev/null
        rm -f "$pf"
    done
    eend 0
}
NETDHCP_EOF
    chmod +x "$MNT_DIR/etc/init.d/netdhcp"

    mkdir -p "$MNT_DIR/usr/local/bin" "$MNT_DIR/etc/udev/rules.d"
    cat > "$MNT_DIR/usr/local/bin/nexa-net-up" << 'NETUP_EOF'
#!/bin/sh
# Bring up one wired interface and ask for an address (DHCP), once.
# Called for every interface at boot (netdhcp) and by udev when one appears.
iface=${1:-}
path=/sys/class/net/$iface
[ -n "$iface" ] && [ -d "$path" ] || exit 0
case "$iface" in lo|sit*) exit 0 ;; esac
# Wireless interfaces belong to iwd (it runs its own DHCP once associated,
# see /etc/iwd/main.conf); udhcpc on an unassociated radio would just spin
# and fight iwd for the interface.
[ -d "$path/wireless" ] || [ -d "$path/phy80211" ] && exit 0
# Ethernet-type links only (type 1): not the Wi-Fi simulator's monitor
# interface (hwsim0, built into the kernel for tests), WireGuard or other
# virtual links, where udhcpc only spins.
[ "$(cat "$path/type" 2>/dev/null)" = 1 ] || exit 0
ip link set "$iface" up 2>/dev/null
pid=/run/udhcpc.$iface.pid
[ -f "$pid" ] && kill -0 "$(cat "$pid")" 2>/dev/null && exit 0
# In the background from the first moment: waiting for a lease (or for a
# cable that isn't plugged in) held up the whole boot by ~16 s.
setsid udhcpc -i "$iface" -b -p "$pid" -x "hostname:$(cat /etc/hostname 2>/dev/null || echo nexa)" </dev/null >/dev/null 2>&1 &
exit 0
NETUP_EOF
    chmod +x "$MNT_DIR/usr/local/bin/nexa-net-up"
    cat > "$MNT_DIR/etc/udev/rules.d/70-nexa-net.rules" << 'NETRULES_EOF'
# A wired adapter that appears after boot (USB Ethernet, a reloaded driver)
# is brought up and asks for an address, as at boot (netdhcp).
ACTION=="add", SUBSYSTEM=="net", RUN+="/usr/local/bin/nexa-net-up %k"
NETRULES_EOF
    [ -x "$MNT_DIR/etc/init.d/netdhcp" ] && ln -sf /etc/init.d/netdhcp "$MNT_DIR/etc/runlevels/default/netdhcp"

    echo "[*] Generating WiFi (iwd) configuration..."
    mkdir -p "$MNT_DIR/etc/iwd"
    # iwd does DHCP itself for WiFi links. NameResolvingService=none leaves
    # /etc/resolv.conf (provisioned statically) alone instead of expecting
    # systemd-resolved/resolvconf, neither of which this OS ships.
    cat > "$MNT_DIR/etc/iwd/main.conf" << 'IWD_CONF_EOF'
[General]
EnableNetworkConfiguration=true

[Network]
NameResolvingService=none
IWD_CONF_EOF

    # This kernel has no module support, so a built-in WiFi driver probes at
    # boot before the root filesystem (and its firmware) is mounted and gives
    # up. Re-offer every still-unbound PCI device to the driver core now that
    # /lib/firmware is reachable; harmless for devices nothing can drive.
    cat > "$MNT_DIR/etc/init.d/wifi-probe" << 'WIFIPROBE_EOF'
#!/sbin/openrc-run
description="Attach network adapters whose firmware is on the system disk"

# Wi-Fi drivers are built into the kernel but their firmware lives on the
# system disk, which isn't there yet when the kernel first looks. iwlwifi
# then gives up and lets go of the card - but only after a moment, so with
# a fast, parallel boot this service may run while the card still has its
# (firmware-less) driver. So: watch network adapters in the background for
# up to 20 s; one without a network interface is probed again - at once if
# it has no driver, after 3 s if its driver is stuck - each at most once.

depend() {
    need localmount
    after udev udev-trigger
    before iwd
}

attach_loop() {
    local i=0 dev id bus done_ids=" " missing
    while [ $i -lt 20 ]; do
        missing=0
        for dev in /sys/bus/pci/devices/*; do
            case "$(cat "$dev/class" 2>/dev/null)" in 0x02*) ;; *) continue ;; esac
            # The interface may sit one level down (virtio-net:
            # <pci>/virtio0/net): resetting that driver took a working
            # wired adapter down for good.
            [ -n "$(ls -d "$dev"/net "$dev"/*/net "$dev"/ieee80211 2>/dev/null)" ] && continue
            missing=1
            id=${dev##*/}
            case "$done_ids" in *" $id "*) continue ;; esac
            if [ ! -e "$dev/driver" ]; then
                echo "$id" > /sys/bus/pci/drivers_probe 2>/dev/null
                done_ids="$done_ids$id "
            elif [ $i -ge 3 ]; then
                echo "$id" > "$dev/driver/unbind" 2>/dev/null
                echo "$id" > /sys/bus/pci/drivers_probe 2>/dev/null
                done_ids="$done_ids$id "
            fi
        done
        # Wi-Fi on the SD bus (Celeron/Atom laptops) and USB Wi-Fi: a built-in
        # driver that found no firmware lets go, so offer an unbound one again.
        for dev in /sys/bus/sdio/devices/* /sys/bus/usb/devices/*:*; do
            [ -e "$dev" ] && [ ! -e "$dev/driver" ] || continue
            case "$dev" in
                */usb/*) case "$(cat "$dev/bInterfaceClass" 2>/dev/null)" in ff|e0) ;; *) continue ;; esac ;;
            esac
            id=${dev##*/}
            case "$done_ids" in *" $id "*) continue ;; esac
            bus=${dev#/sys/bus/}; bus=${bus%%/*}
            echo "$id" > "/sys/bus/$bus/drivers_probe" 2>/dev/null
            done_ids="$done_ids$id "
            missing=1
        done
        [ $missing = 0 ] && break
        sleep 1
        i=$((i + 1))
    done
}

start() {
    ebegin "Attaching network adapters"
    attach_loop >/dev/null 2>&1 &
    eend 0
}
WIFIPROBE_EOF
    chmod +x "$MNT_DIR/etc/init.d/wifi-probe"
    ln -sf /etc/init.d/wifi-probe "$MNT_DIR/etc/runlevels/default/wifi-probe"
    [ -x "$MNT_DIR/etc/init.d/iwd" ] && ln -sf /etc/init.d/iwd "$MNT_DIR/etc/runlevels/default/iwd"

    # Bluetooth: same story as WiFi. btusb binds at boot, but the chip's
    # firmware (Intel ibt-*, Realtek rtl_bt/, ...) lives on the root
    # filesystem, so its setup fails. Unbind and re-bind each adapter once
    # /lib/firmware is there, before bluetoothd starts.
    cat > "$MNT_DIR/etc/init.d/bt-probe" << 'BTPROBE_EOF'
#!/sbin/openrc-run
description="Re-probe USB Bluetooth adapters now that firmware is available"

# After wifi-probe: on Intel cards Wi-Fi and Bluetooth are one chip; their
# firmware loads go one after the other, as they did before services were
# started in parallel.
depend() {
    need localmount
    after udev udev-trigger wifi-probe
    before bluetooth
}

start() {
    ebegin "Re-probing Bluetooth adapters"
    local drv=/sys/bus/usb/drivers/btusb intf ids=""
    for intf in "$drv"/*:*.0; do
        [ -e "$intf" ] && ids="$ids ${intf##*/}"
    done
    for intf in $ids; do
        echo "$intf" > "$drv/unbind" 2>/dev/null
    done
    for intf in $ids; do
        echo "$intf" > "$drv/bind" 2>/dev/null
    done
    eend 0
}
BTPROBE_EOF
    chmod +x "$MNT_DIR/etc/init.d/bt-probe"
    ln -sf /etc/init.d/bt-probe "$MNT_DIR/etc/runlevels/default/bt-probe"
    [ -x "$MNT_DIR/etc/init.d/bluetooth" ] && ln -sf /etc/init.d/bluetooth "$MNT_DIR/etc/runlevels/default/bluetooth"

    echo "[*] Generating zram swap service..."
    # Compressed swap in RAM: the kernel has ZRAM built in (creating zram0 at
    # boot); this sizes it to half of RAM and turns it on. Doubles as a
    # cushion for small VMs without needing a swap partition on the disk.
    echo "[*] Generating Nexa Mind (on-device AI) service..."
    # nexa-mindd (Rust, tools/nexa-mindd) runs as its own unprivileged user,
    # confines itself with Landlock and starts llama-server only when asked.
    # The desktop user reaches it through /run/nexa-mind/mind.sock (group
    # nexa-mind). Models live in /var/lib/nexa-mind/models.
    cat > "$MNT_DIR/etc/init.d/nexa-mind" << 'MIND_EOF'
#!/sbin/openrc-run
description="Nexa Mind: on-device AI service"
command=/usr/local/bin/nexa-mindd
command_args="serve"
command_user="nexa-mind:nexa-mind"
command_background=true
pidfile=/run/nexa-mind.pid
output_log=/var/log/nexa-mind.log
error_log=/var/log/nexa-mind.log

depend() {
    need localmount
    after net
}

start_pre() {
    checkpath -d -m 0750 -o nexa-mind:nexa-mind /run/nexa-mind
    checkpath -d -m 0700 -o nexa-mind:nexa-mind /var/lib/nexa-mind /var/lib/nexa-mind/models
    checkpath -f -m 0640 -o nexa-mind:nexa-mind /var/log/nexa-mind.log
}

# The model servers (llama-server, the voice) are children of nexa-mindd and
# outlive it when only nexa-mindd is stopped; nothing else runs as this user.
stop_post() {
    pkill -TERM -u nexa-mind 2>/dev/null
    sleep 1
    pkill -KILL -u nexa-mind 2>/dev/null
    return 0
}
MIND_EOF
    chmod +x "$MNT_DIR/etc/init.d/nexa-mind"
    mkdir -p "$MNT_DIR/etc/conf.d"
    cat > "$MNT_DIR/etc/conf.d/nexa-mind" << 'MINDCONF_EOF'
# Settings for the Nexa Mind service (rc-service nexa-mind restart to apply).

# Run the AI models on the processor only, never on the graphics card:
#export NEXA_MIND_GPU=off
MINDCONF_EOF
    ln -sf /etc/init.d/nexa-mind "$MNT_DIR/etc/runlevels/default/nexa-mind"

    echo "[*] Generating the system broker service (nexa-brokerd)..."
    cat > "$MNT_DIR/etc/init.d/nexa-broker" << 'BROKER_EOF'
#!/sbin/openrc-run
# nexa-brokerd: the one checked, sandboxed, audited way apps change the
# system as root (tools/nexa-brokerd). Socket: /run/nexa-broker.sock.
description="NexaOS system broker"
command=/usr/local/bin/nexa-brokerd
command_args="serve"
command_background=true
pidfile=/run/nexa-broker.pid
output_log=/var/log/nexa-broker.service.log
error_log=/var/log/nexa-broker.service.log

depend() {
    need localmount
    before sway
}

start_pre() {
    checkpath -f -m 0600 -o root:root /var/log/nexa-broker.log
}
BROKER_EOF
    chmod +x "$MNT_DIR/etc/init.d/nexa-broker"
    ln -sf /etc/init.d/nexa-broker "$MNT_DIR/etc/runlevels/default/nexa-broker"

    echo "[*] Generating the volume/brightness key handler (nexa-media-key)..."
    cat > "$MNT_DIR/usr/local/bin/nexa-media-key" << 'MEDIAKEY_EOF'
#!/bin/sh
# Volume and brightness keys: never past 100% volume, never below 5%
# brightness (so the screen can't go black), and show the new level as a
# notification with a bar that replaces the previous one.
case "$1" in
    volume-up)       wpctl set-volume -l 1.0 @DEFAULT_AUDIO_SINK@ 5%+ ;;
    volume-down)     wpctl set-volume @DEFAULT_AUDIO_SINK@ 5%- ;;
    mute)            wpctl set-mute @DEFAULT_AUDIO_SINK@ toggle ;;
    brightness-up)   brightnessctl -q set 5%+ ;;
    brightness-down) brightnessctl -q --min-value=5% set 5%- ;;
    *) echo "usage: nexa-media-key volume-up|volume-down|mute|brightness-up|brightness-down" >&2; exit 2 ;;
esac
case "$1" in
    volume*|mute)
        out=$(wpctl get-volume @DEFAULT_AUDIO_SINK@ 2>/dev/null)
        pct=$(echo "$out" | awk '{ printf "%d", $2 * 100 + 0.5 }')
        case "$out" in
            *MUTED*) label="Muted"; icon=audio-volume-muted ;;
            *) label="Volume $pct%"; icon=audio-volume-high ;;
        esac
        tag=volume ;;
    *)
        pct=$(brightnessctl -m 2>/dev/null | cut -d, -f4 | tr -d %)
        label="Brightness $pct%"; icon=display-brightness; tag=brightness ;;
esac
idf="${XDG_RUNTIME_DIR:-/tmp}/nexa-osd-$tag"
id=$(cat "$idf" 2>/dev/null || echo 0)
notify-send -a NexaOS -i "$icon" -t 1500 -p -r "$id" -h "int:value:${pct:-0}" "$label" > "$idf.new" 2>/dev/null \
    && mv "$idf.new" "$idf"
exit 0
MEDIAKEY_EOF
    chmod +x "$MNT_DIR/usr/local/bin/nexa-media-key"

    echo "[*] Generating the boot readahead recorder (nexa-preload)..."
    # On a live boot without a readahead map for this image (or with
    # nexa.preload_record on the kernel command line) this records which parts of nexa.img the boot
    # reads, for `make preload-map` to put on the ISO. Costs one mincore()
    # call every half second for 75 s; does nothing on installed systems.
    cat > "$MNT_DIR/etc/init.d/nexa-preload" << 'PRELOAD_EOF'
#!/sbin/openrc-run
description="Record what the live boot reads (boot readahead map)"

depend() {
    need localmount
}

start() {
    img=/mnt/nexa-live/nexa.img
    [ -f "$img" ] || return 0
    # A map made for this very image: nothing to record. One from an older
    # build (or none) means this is the reference boot of make preload-map.
    if /usr/local/bin/nexa-preload matches "$img" /mnt/nexa-live/boot/nexa-preload.map 2>/dev/null \
            && ! grep -qw nexa.preload_record /proc/cmdline; then
        return 0
    fi
    mkdir -p /run/nexa-preload
    start-stop-daemon --start --background --exec /usr/local/bin/nexa-preload -- record "$img" /run/nexa-preload/boot.map 75
}
PRELOAD_EOF
    chmod +x "$MNT_DIR/etc/init.d/nexa-preload"
    ln -sf /etc/init.d/nexa-preload "$MNT_DIR/etc/runlevels/default/nexa-preload"

    echo "[*] Generating the kernel link for Nexa Mind (nexa-kerneld)..."
    # nexa-kerneld (Rust, tools/nexa-kerneld): pressure (PSI triggers),
    # crashes (netlink process connector), OOM kills (/dev/kmsg) and power
    # (RAPL) for the assistant; a CPU floor (uclamp) for the app in front and
    # a cgroup that keeps the AI out of your way. Socket /run/nexa-kerneld.sock.
    cat > "$MNT_DIR/etc/init.d/nexa-kerneld" << 'KERNELD_EOF'
#!/sbin/openrc-run
description="Nexa Mind's kernel link (pressure, crashes, power, app boost)"
command=/usr/local/bin/nexa-kerneld
command_args="serve"
command_background=true
pidfile=/run/nexa-kerneld.pid
output_log=/var/log/nexa-kerneld.log
error_log=/var/log/nexa-kerneld.log

depend() {
    need localmount
    after cgroups
    before sway
}
KERNELD_EOF
    chmod +x "$MNT_DIR/etc/init.d/nexa-kerneld"
    ln -sf /etc/init.d/nexa-kerneld "$MNT_DIR/etc/runlevels/default/nexa-kerneld"

    cat > "$MNT_DIR/etc/init.d/zram" << 'ZRAM_EOF'
#!/sbin/openrc-run
description="Compressed RAM swap (zram)"

depend() {
    need localmount
    after udev
}

start() {
    ebegin "Enabling zram swap"
    # A module in packaged kernels (phones), built into NexaOS's own
    [ -e /sys/block/zram0 ] || modprobe -q zram num_devices=1 2>/dev/null
    if [ ! -e /sys/block/zram0 ]; then
        eend 1 "no zram device"
        return 1
    fi
    local mem_kb size_kb
    mem_kb=$(awk '/^MemTotal:/ {print $2}' /proc/meminfo)
    size_kb=$((mem_kb / 2))
    echo zstd > /sys/block/zram0/comp_algorithm 2>/dev/null
    echo "${size_kb}K" > /sys/block/zram0/disksize \
        && mkswap /dev/zram0 >/dev/null \
        && swapon -p 100 /dev/zram0
    local rc=$?
    # Swapping into compressed RAM is cheap, so prefer it over evicting page
    # cache (the kernel default of 60 assumes slow disk swap).
    echo 100 > /proc/sys/vm/swappiness 2>/dev/null
    eend $rc
}

stop() {
    ebegin "Disabling zram swap"
    swapoff /dev/zram0 2>/dev/null
    echo 1 > /sys/block/zram0/reset 2>/dev/null
    eend 0
}
ZRAM_EOF
    chmod +x "$MNT_DIR/etc/init.d/zram"
    ln -sf /etc/init.d/zram "$MNT_DIR/etc/runlevels/default/zram"

    echo "[*] System-wide GTK defaults..."
    mkdir -p "$MNT_DIR/etc/gtk-3.0" "$MNT_DIR/etc/gtk-4.0"
    cat > "$MNT_DIR/etc/gtk-3.0/settings.ini" << 'GTK_EOF'
[Settings]
gtk-application-prefer-dark-theme=true
gtk-theme-name=Adwaita
gtk-icon-theme-name=Adwaita
gtk-cursor-theme-name=Adwaita
gtk-cursor-theme-size=24
gtk-font-name=Noto Sans 10
GTK_EOF
    cp "$MNT_DIR/etc/gtk-3.0/settings.ini" "$MNT_DIR/etc/gtk-4.0/settings.ini"  # apps on GTK 4

    echo "[*] Firewall and kernel hardening..."
    # Firewall: nothing gets in unless it answers a connection this machine
    # started. Outgoing traffic is unrestricted.
    cat > "$MNT_DIR/etc/nftables.nft" << 'NFT_EOF'
#!/usr/sbin/nft -f
flush ruleset

table inet filter {
    chain input {
        type filter hook input priority 0; policy drop;
        ct state established,related accept
        ct state invalid drop
        iif lo accept
        # IPv6 needs neighbour discovery to work at all.
        ip6 nexthdr icmpv6 icmpv6 type { nd-neighbor-solicit, nd-neighbor-advert, nd-router-advert, packet-too-big, destination-unreachable, time-exceeded } accept
        ip protocol icmp icmp type { destination-unreachable, time-exceeded } accept
        # DHCP replies to this machine's own requests.
        udp sport 67 udp dport 68 accept
        udp sport 547 udp dport 546 accept
        # Android (Waydroid) gets its address and names from this device, and
        # nothing else of it.
        iifname "waydroid0" udp dport { 53, 67 } accept
        iifname "waydroid0" tcp dport 53 accept
        iifname "waydroid0" drop
        # Nexa Link (nexa-linkd): its signals and connections (47420) and
        # pairing (47421), from the local network only. The daemon drops a
        # device it isn't paired with before reading a single message.
        ip saddr { 10.0.0.0/8, 172.16.0.0/12, 192.168.0.0/16, 169.254.0.0/16 } meta l4proto { tcp, udp } th dport { 47420, 47421 } accept
        ip6 saddr fe80::/10 meta l4proto { tcp, udp } th dport { 47420, 47421 } accept
    }
    chain forward {
        type filter hook forward priority 0; policy drop;
        # Android's way to the internet; nobody out there can start a connection in.
        iifname "waydroid0" oifname != "waydroid0" accept
        oifname "waydroid0" ct state established,related accept
    }
    chain output {
        type filter hook output priority 0; policy accept;
    }
}
NFT_EOF
    chmod 600 "$MNT_DIR/etc/nftables.nft"
    if [ -x "$MNT_DIR/etc/init.d/nftables" ]; then
        mkdir -p "$MNT_DIR/etc/conf.d"
        echo 'rules_file="/etc/nftables.nft"' > "$MNT_DIR/etc/conf.d/nftables"
        ln -sf /etc/init.d/nftables "$MNT_DIR/etc/runlevels/default/nftables"
    fi

    # Kernel hardening, applied at boot by the sysctl service.
    mkdir -p "$MNT_DIR/etc/sysctl.d"
    cat > "$MNT_DIR/etc/sysctl.d/90-nexa-hardening.conf" << 'SYSCTL_EOF'
# Hide kernel addresses and the kernel log from unprivileged users.
kernel.kptr_restrict = 2
kernel.dmesg_restrict = 1
kernel.yama.ptrace_scope = 1
kernel.unprivileged_bpf_disabled = 1
kernel.kexec_load_disabled = 1
# Safer handling of links and files in shared directories like /tmp.
fs.protected_symlinks = 1
fs.protected_hardlinks = 1
fs.protected_fifos = 2
fs.protected_regular = 2
fs.suid_dumpable = 0
# Network: drop spoofed and redirected traffic, resist SYN floods.
net.ipv4.conf.all.rp_filter = 1
net.ipv4.conf.default.rp_filter = 1
net.ipv4.conf.all.accept_redirects = 0
net.ipv4.conf.default.accept_redirects = 0
net.ipv4.conf.all.send_redirects = 0
net.ipv4.conf.all.accept_source_route = 0
net.ipv6.conf.all.accept_redirects = 0
net.ipv6.conf.default.accept_redirects = 0
net.ipv4.tcp_syncookies = 1
net.ipv4.icmp_echo_ignore_broadcasts = 1
SYSCTL_EOF
    mkdir -p "$MNT_DIR/etc/runlevels/boot"
    [ -x "$MNT_DIR/etc/init.d/sysctl" ] && ln -sf /etc/init.d/sysctl "$MNT_DIR/etc/runlevels/boot/sysctl"
    # 127.0.0.1: without it no program reaches another on this computer (the
    # browser's Tor windows, a web server someone is writing).
    [ -x "$MNT_DIR/etc/init.d/loopback" ] && ln -sf /etc/init.d/loopback "$MNT_DIR/etc/runlevels/boot/loopback"
    # /sys first: cgroups doesn't ask for it, and without it starts, does
    # nothing and says it is fine.
    mkdir -p "$MNT_DIR/etc/runlevels/sysinit"
    [ -x "$MNT_DIR/etc/init.d/sysfs" ] && ln -sf /etc/init.d/sysfs "$MNT_DIR/etc/runlevels/sysinit/sysfs"
    # cgroup v2 at /sys/fs/cgroup: nexa-kerneld gives the AI its own CPU share,
    # and Android's container needs it.
    [ -x "$MNT_DIR/etc/init.d/cgroups" ] && ln -sf /etc/init.d/cgroups "$MNT_DIR/etc/runlevels/boot/cgroups"
    [ -f "$MNT_DIR/etc/rc.conf" ] && sed -i 's/^#\?rc_cgroup_mode=.*/rc_cgroup_mode="unified"/' "$MNT_DIR/etc/rc.conf"
    # Start services side by side (each still waits for what it needs): the
    # desktop no longer waits behind Wi-Fi, Bluetooth, the firewall or the AI.
    [ -f "$MNT_DIR/etc/rc.conf" ] && sed -i 's/^#\?rc_parallel=.*/rc_parallel="YES"/' "$MNT_DIR/etc/rc.conf"
    # ...but D-Bus runs in the foreground under OpenRC (--nofork plus
    # command_background), so it counted as "started" the moment it was
    # launched, before its socket existed. Started side by side, iwd came
    # up in that gap, failed with "Failed to initialize D-Bus" and quit:
    # no Wi-Fi on any PC, and the desktop's requests to it were refused
    # ("Permission denied"). D-Bus is now started only once its socket is
    # there, and iwd is kept running by supervise-daemon (restarted if it
    # ever stops). conf.d is read before the service scripts, which stay
    # Alpine's own.
    mkdir -p "$MNT_DIR/etc/conf.d"
    cat > "$MNT_DIR/etc/conf.d/dbus" << 'DBUSCONF_EOF'
# NexaOS: dependants (iwd, bluetoothd, nexa-brokerd...) start only once the
# system bus accepts connections.
start_post() {
	i=0
	while [ ! -S /run/dbus/system_bus_socket ] && [ $i -lt 100 ]; do
		sleep 0.05
		i=$((i + 1))
	done
	[ -S /run/dbus/system_bus_socket ] || ewarn "the system bus socket didn't appear"
	return 0
}
DBUSCONF_EOF
    cat > "$MNT_DIR/etc/conf.d/seatd" << 'SEATDCONF_EOF'
# NexaOS: the desktop starts only once seatd accepts connections (the same
# race as D-Bus, see conf.d/dbus).
start_post() {
	i=0
	while [ ! -S /run/seatd.sock ] && [ $i -lt 100 ]; do
		sleep 0.05
		i=$((i + 1))
	done
	[ -S /run/seatd.sock ] || ewarn "seatd's socket didn't appear"
	return 0
}
SEATDCONF_EOF
    cat > "$MNT_DIR/etc/conf.d/iwd" << 'IWDCONF_EOF'
# NexaOS: keep Wi-Fi's daemon running; if it stops (it once quit at boot
# when D-Bus wasn't ready), it is started again 2 s later.
supervisor=supervise-daemon
respawn_delay=2
respawn_max=0
IWDCONF_EOF

    echo "[*] Enabling syslog and crond (sshd stays off)..."
    # All three are already installed (openssh/busybox-extras from
    # ALPINE_PACKAGES_CORE/UTILS) but --no-scripts skips the apk triggers
    # that would normally enable them, so without this they sit unused.
    # sshd generates its own host keys on first start (see its init script's
    # generate_host_keys()), uniquely per machine -- never baked in at build
    # time, which would make every NexaOS image share the same keys.
    [ -x "$MNT_DIR/etc/init.d/syslog" ] && ln -sf /etc/init.d/syslog "$MNT_DIR/etc/runlevels/default/syslog"
    # sshd is installed but NOT started by default: a desktop shouldn't accept
    # remote password logins out of the box. Enable with: rc-update add sshd
    rm -f "$MNT_DIR/etc/runlevels/default/sshd"
    [ -x "$MNT_DIR/etc/init.d/crond" ] && ln -sf /etc/init.d/crond "$MNT_DIR/etc/runlevels/default/crond"
    # /etc/acpi/PWRF/00000080 (from the acpid package defaults) already runs
    # `poweroff` on a power-button event -- this just starts the daemon that
    # listens for it, so VirtualBox/QEMU/host "power off" acts as a clean
    # shutdown instead of a hard kill.
    [ -x "$MNT_DIR/etc/init.d/acpid" ] && ln -sf /etc/init.d/acpid "$MNT_DIR/etc/runlevels/default/acpid"

    echo "[*] Generating boot splash service..."
    cat > "$MNT_DIR/usr/local/bin/nexa-boot-progress" << 'PROGRESS_EOF'
#!/bin/sh
# Time-estimated progress for the boot animation (bootsplash --daemon, started
# by the initramfs): there's no clean "% of boot done" signal in OpenRC's
# dependency graph, so this climbs from where the initramfs left off to 90%
# with stage names, and holds; nexa-boot-finish jumps it to 100%.
PCT=40
while [ $PCT -lt 90 ]; do
    if [ $PCT -lt 55 ]; then MSG="Starting services..."
    elif [ $PCT -lt 72 ]; then MSG="Bringing up the network..."
    else MSG="Preparing your desktop..."
    fi
    bootsplash $PCT "$MSG"
    sleep 0.4
    PCT=$((PCT + 3))
done
bootsplash 90 "Preparing your desktop..."
PROGRESS_EOF
    chmod +x "$MNT_DIR/usr/local/bin/nexa-boot-progress"

    cat > "$MNT_DIR/usr/local/bin/nexa-boot-finish" << 'FINISH_EOF'
#!/bin/sh
# Ends the boot animation.
#   --handover       the desktop's first startup command (Sway/Hyprland). The
#                    compositor owns the screen by then, so the animation
#                    stops at once and leaves the console to it: no old
#                    boot text shows in between.
#   --if-no-desktop  inittab, once OpenRC is done: ends it only when no
#                    desktop is starting (the sway service runs Sway or
#                    Hyprland); else the desktop hands over. If a desktop
#                    never comes, the animation gives up by itself (120 s).
#   (nothing)        close the ring, fade out, give the text console back.
case "$1" in
    --handover)
        # Boot timing (nexa-boottime): the desktop's first frame is up.
        [ "${NEXA_SESSION_PRIMARY:-1}" = 1 ] && nexa-boottime mark desktop-drawn 2>/dev/null
        # Started from a NexaOS update: once the desktop has stayed up, keep
        # it (otherwise the boot menu goes back to the one before).
        if [ "${NEXA_SESSION_PRIMARY:-1}" = 1 ] && grep -q 'nexa\.update=' /proc/cmdline 2>/dev/null; then
            (sleep 30; nexa-update confirm) >/dev/null 2>&1 &
        fi
        exec bootsplash --handover ;;
    --if-no-desktop) [ -e /run/openrc/started/sway ] && exit 0 ;;
esac
[ -f /run/bootsplash.pid ] && kill "$(cat /run/bootsplash.pid)" 2>/dev/null
rm -f /run/bootsplash.pid
bootsplash 100 "Welcome"
bootsplash --quit
FINISH_EOF
    chmod +x "$MNT_DIR/usr/local/bin/nexa-boot-finish"

    cat > "$MNT_DIR/etc/init.d/bootsplash" << 'BOOTSPLASH_EOF'
#!/sbin/openrc-run
description="NexaOS boot animation progress"

depend() {
    before *
}

start() {
    ebegin "Starting boot animation progress"
    if [ -x /usr/local/bin/bootsplash ] && grep -qw splash /proc/cmdline; then
        # Normally already running since the initramfs; start one if not.
        bootsplash --ping || { bootsplash --daemon </dev/null >/dev/null 2>&1 & }
        /usr/local/bin/nexa-boot-progress </dev/null >/dev/null 2>&1 &
        echo $! > /run/bootsplash.pid
    fi
    eend 0
}

stop() {
    [ -f /run/bootsplash.pid ] && kill "$(cat /run/bootsplash.pid)" 2>/dev/null
    rm -f /run/bootsplash.pid
    eend 0
}
BOOTSPLASH_EOF
    chmod +x "$MNT_DIR/etc/init.d/bootsplash"
    [ -x "$MNT_DIR/etc/init.d/bootsplash" ] && ln -sf /etc/init.d/bootsplash "$MNT_DIR/etc/runlevels/default/bootsplash"

    echo "[*] Generating inittab..."
    cat > "$MNT_DIR/etc/inittab" << 'INITTAB_EOF'
::sysinit:/sbin/openrc sysinit
::sysinit:/sbin/openrc boot
::wait:/sbin/openrc default
::wait:/bin/sh -c '/usr/local/bin/nexa-boottime mark services-done; /usr/local/bin/nexa-boottime collect' >/dev/null 2>&1
::wait:/usr/local/bin/nexa-boot-finish --if-no-desktop
::ctrlaltdel:/sbin/openrc reboot
::shutdown:/sbin/openrc shutdown
tty2::respawn:/sbin/getty 38400 tty2
ttyS0::respawn:/sbin/getty -L ttyS0 115200 vt100
INITTAB_EOF
    # ARM's first serial port has another name.
    if [ "${NEXA_ARCH:-x86_64}" = aarch64 ]; then sed -i "s/ttyS0/ttyAMA0/g" "$MNT_DIR/etc/inittab"; fi

    echo "[*] Generating Sway configuration..."
    mkdir -p "$MNT_DIR/etc/sway" "$MNT_DIR/home/user/.config/sway/config.d"
    printf '# Per-user sway settings (managed by the Settings app) go in this directory.\n' \
        > "$MNT_DIR/home/user/.config/sway/config.d/00-nexa.conf"
    # Numeric ids: the Settings app (uid 1000) must be able to write here.
    chown -R 1000:1000 "$MNT_DIR/home/user/.config"
    cat > "$MNT_DIR/etc/sway/config" << 'SWAY_CONFIG_EOF'
# NexaOS Sway Configuration
set $mod Mod4
set $term foot
set $menu nexa-start
set $assistant nexa-ai-gui
set $files nexa-files
set $browser nexa-browser

# Fonts
font pango:monospace 10

# Gaps & Borders
smart_gaps on
gaps inner 5
gaps outer 5
default_border pixel 2
# Apps that leave the title bar to the compositor get sway's (themed) bar,
# so every window has something to drag; apps that draw their own (all Nexa
# apps, foot) are unaffected.
default_floating_border normal 2

# Drag any window (not just its titlebar) by holding mod and clicking.
floating_modifier $mod

# Windows open floating/overlapping by default (a normal desktop feel)
# instead of auto-tiling into side-by-side regions. mod+shift+space still
# toggles a window into the tiled layer for anyone who wants that instead.
# On a phone's screen nexa-desktop's screen.conf changes this: windows fill
# the space beside Orbit, with a tab for each when several are open; dialogs
# still float (Sway does that by itself).
set $floating_apps .*
set $behind /usr/share/backgrounds/nexaos/wallpaper.png fill
include ~/.config/sway/screen.conf
for_window [app_id="$floating_apps"] floating enable

# Output configuration
output * bg $behind

# Cursor: without a theme, GTK and sway disagree and the pointer changes
# size and style between the desktop and apps.
seat * xcursor_theme Adwaita 24

# Click to focus (same as the Hyprland session): the pointer leaving a
# window doesn't take the keyboard away from it.
focus_follows_mouse no

# Laptop touchpads: tap to click, natural scrolling, ignore while typing.
# Tap-and-drag (tap, then touch again and slide) moves windows and files;
# drag lock keeps the drag going when the finger lifts at the touchpad's
# edge, so a window crosses the screen on a small laptop touchpad.
input type:touchpad {
    tap enabled
    drag enabled
    drag_lock enabled
    natural_scroll enabled
    dwt enabled
    middle_emulation enabled
}

# Closing the lid locks the screen and suspends (see nexa-lid).
bindswitch --reload --locked lid:on exec nexa-lid

# Startup applications. First the boot animation stops: Sway has the screen
# now (it ran until here, so no old boot text shows). Then the lock, so an
# installed system shows the lock screen before anything else (see
# nexa-login-lock).
exec nexa-boot-finish --handover
# The screens as set in Settings > Display, and the night light.
exec nexa-display apply-saved
exec nexa-nightlight
exec nexa-login-lock
exec nexa-session-guard watch
exec pipewire
exec pipewire-pulse
exec wireplumber
# The saved theme (bar, notifications, terminal, borders) is rendered before
# Sway starts (nexa-desktop), so these read it straight away. Applying it
# again here with a `swaymsg reload` only restarted the wallpaper (decoded
# twice; it flashed before the lock screen).
# Hexa 2 glass on Sway: Sway can't blur, so nexa-frost (C) makes a blurred
# copy of the wallpaper for each screen size (~/.cache/nexa; a few ms, then
# kept until the wallpaper changes), and the bar, Orbit, Deck and Signals
# paint it behind their tint. Hyprland blurs for real and doesn't need it.
# The bar starts once the frost is there (its style uses it).
exec nexa-on pc sh -c 'nexa-frost --quiet; exec nexa-bar'
# Signals: notifications. nexa-signald (Rust) owns the notification service
# and nexa-signals (C) draws them as tabs under the bar. (mako stays
# installed but no longer runs.)
exec nexa-signald
exec nexa-on pc nexa-signals
# The For you card, drives on the desktop and Nexa Link's pop-ups, in one
# process (nexa_shell parts): about 65 MB less than three.
exec nexa-on pc nexa-parts
# Orbit (C): the app rail on the left edge; Super+O gives it the keyboard.
exec nexa-on pc nexa-orbit
# Living backgrounds (C): the wallpaper, and each Nexa app's style behind its glass.
exec nexa-on pc nexa-living
# On a phone: nexa-hive (C) instead, the whole of its own interface (home,
# status line, quick settings, open apps, notifications). It starts the
# on-screen keyboard (wvkbd) too.
exec nexa-on phone nexa-hive
# A new phone: city, Wi-Fi, name and PIN, until that is done or put off.
exec nexa-on phone nexa-hello
exec nexa-idle
# Background services, once the lock screen, bar and Dock have drawn:
# nexa-boottime save adds this boot's timings to the history Nexa Pulse shows.
# nexa-later (C) waits until the kernel's pressure counters show the system
# has settled (at most 20 s), then starts them. Started with everything
# else they slowed down what's on screen. In order: battery warnings; alarms,
# reminders, calls and texts (phone-apps); which
# app is in front (nexa-kerneld gives it a CPU floor); Nexa Patterns (off
# until switched on in Settings > Privacy); MicroBrain (pressure forecasts,
# resource modes, background-work budget); Nexa Link (silent until a device
# is paired; its pop-ups are part of nexa-parts); Nexa Doctor (restarts
# desktop parts that stop, fixes common problems).
exec nexa-later 'nexa-battery-watch' 'nexa-remind' 'nexa-kerneld focus-watch' 'nexa-patternd serve' 'nexa-microbrain serve' 'nexa-linkd serve' 'nexa-doctor watch' 'nexa-boottime save'

# Keybindings
bindsym $mod+Return exec $term
bindsym $mod+d exec $menu
bindsym $mod+space exec nexa-nexus
bindsym $mod+n exec nexa-deck
bindsym $mod+o exec pkill -USR1 -u "$(id -u)" -x nexa-orbit
bindsym $mod+a exec $assistant
# Talk to Nexa: the assistant opens already listening (the voice helix).
bindsym $mod+Shift+a exec $assistant --listen
# Take the screen back: Nexa AI stops clicking and typing (nexa-screen).
bindsym $mod+Escape exec nexa-screen stop
bindsym $mod+e exec $files
bindsym $mod+w exec $browser
bindsym $mod+Shift+c kill
bindsym $mod+Shift+e exec nexa-power
# Emergency exit in case the power menu itself is broken
bindsym $mod+Ctrl+Shift+e exit
bindsym $mod+Shift+r reload

# Screenshot (grim/slurp, see /usr/local/bin/nexa-screenshot)
bindsym Print exec nexa-screenshot
bindsym Shift+Print exec nexa-screenshot --select
bindsym Ctrl+Shift+Escape exec nexa-pulse
bindsym --locked XF86AudioRaiseVolume exec nexa-media-key volume-up
bindsym --locked XF86AudioLowerVolume exec nexa-media-key volume-down
bindsym --locked XF86AudioMute exec nexa-media-key mute
bindsym --locked XF86MonBrightnessUp exec nexa-media-key brightness-up
bindsym --locked XF86MonBrightnessDown exec nexa-media-key brightness-down
# Play/pause, next, previous: whatever is playing (Music, the browser) through MPRIS.
bindsym --locked XF86AudioPlay exec playerctl play-pause
bindsym --locked XF86AudioPause exec playerctl pause
bindsym --locked XF86AudioNext exec playerctl next
bindsym --locked XF86AudioPrev exec playerctl previous
bindsym --locked XF86AudioStop exec playerctl stop

# Lock screen (see /usr/local/bin/nexa-lock)
bindsym $mod+Shift+l exec nexa-lock

# Workspace names
set $ws1 "1"
set $ws2 "2"
set $ws3 "3"
set $ws4 "4"
set $ws5 "5"

# Switch to workspace
bindsym $mod+1 workspace $ws1
bindsym $mod+2 workspace $ws2
bindsym $mod+3 workspace $ws3
bindsym $mod+4 workspace $ws4
bindsym $mod+5 workspace $ws5

# Move window to workspace
bindsym $mod+Shift+1 move container to workspace $ws1
bindsym $mod+Shift+2 move container to workspace $ws2
bindsym $mod+Shift+3 move container to workspace $ws3
bindsym $mod+Shift+4 move container to workspace $ws4
bindsym $mod+Shift+5 move container to workspace $ws5

# Strata: the workspaces are five layers. Super+scroll or Super+Page
# Down/Up dives one layer deeper or comes back; with Shift the window in
# front comes along (nexa-strata; Orbit shows the stack, Living the tint).
bindsym --whole-window $mod+button5 exec nexa-strata dive +1
bindsym --whole-window $mod+button4 exec nexa-strata dive -1
bindsym --whole-window $mod+Shift+button5 exec nexa-strata carry +1
bindsym --whole-window $mod+Shift+button4 exec nexa-strata carry -1
bindsym $mod+Next exec nexa-strata dive +1
bindsym $mod+Prior exec nexa-strata dive -1
bindsym $mod+Shift+Next exec nexa-strata carry +1
bindsym $mod+Shift+Prior exec nexa-strata carry -1

# Navigation
bindsym $mod+Left focus left
bindsym $mod+Down focus down
bindsym $mod+Up focus up
bindsym $mod+Right focus right

# Resize
bindsym $mod+Shift+Left resize shrink width 10px
bindsym $mod+Shift+Down resize grow height 10px
bindsym $mod+Shift+Up resize shrink height 10px
bindsym $mod+Shift+Right resize grow width 10px

# Floating
bindsym $mod+shift+space floating toggle
# Super+Space is Nexus, so the tiled/floating focus toggle moves here.
bindsym $mod+Ctrl+space focus mode_toggle

# Constellation, the window overview (in Orbit; nexa-constellation opens and
# closes it). Alt+Tab cycles focus between open windows.
bindsym $mod+Tab exec nexa-constellation
bindsym Mod1+Tab focus next
bindsym Mod1+Shift+Tab focus prev

# Scratchpad (restores windows minimized via each app's titlebar button --
# sway ignores Wayland's own minimize request since there's no taskbar to
# restore from, so minimize moves windows here instead; the waybar
# sway/scratchpad module below also restores on click)
bindsym $mod+minus move scratchpad
bindsym $mod+Shift+minus scratchpad show

# Per-user settings written by the Settings app (e.g. keyboard layout). A stub
# file is always shipped so the wildcard is guaranteed to match something.
include ~/.config/sway/config.d/*.conf

# Taskbar
# Waybar is a standalone layer-shell bar (launched via `exec waybar` above,
# configured in /etc/xdg/waybar/config) — it is not an i3bar status_command,
# so no `bar { status_command ... }` block here (that pairing doesn't speak
# the same protocol and just prints "error reading from status command").
SWAY_CONFIG_EOF

    echo "[*] Generating Hyprland session (GPU machines)..."
    mkdir -p "$MNT_DIR/etc/hypr"
    cat > "$MNT_DIR/etc/hypr/hyprland.conf" << 'HYPR_EOF'
# NexaOS Hyprland session: animations, blur, rounded corners and shadows.
# Colours come from the active theme (nexa-theme writes the sourced file).
monitor = , preferred, auto, 1
source = ~/.config/hypr/nexa-theme.conf

env = XCURSOR_THEME,Adwaita
env = XCURSOR_SIZE,24

# The boot animation ran until here; Hyprland has the screen now.
exec-once = nexa-boot-finish --handover
# The screens as set in Settings > Display, and the night light.
exec-once = nexa-display apply-saved
exec-once = nexa-nightlight
exec-once = nexa-login-lock
exec-once = pipewire
exec-once = pipewire-pulse
exec-once = wireplumber
exec-once = swaybg -i /usr/share/backgrounds/nexaos/wallpaper.png -m fill
exec-once = nexa-bar
# This start counts as good once the lock screen has been passed.
exec-once = nexa-session-guard watch
# NexaOS's plugins (C++), when turned on (see nexa-hypr-plugin).
exec-once = nexa-hypr-plugin
exec-once = nexa-signald
exec-once = nexa-signals
exec-once = nexa-parts
exec-once = nexa-orbit
exec-once = nexa-living
exec-once = nexa-idle
# Background services once the screen has drawn (see the Sway config).
exec-once = nexa-later 'nexa-battery-watch' 'nexa-remind' 'nexa-kerneld focus-watch' 'nexa-patternd serve' 'nexa-microbrain serve' 'nexa-linkd serve' 'nexa-doctor watch' 'nexa-boottime save'
exec-once = nexa-keyboard-layout

general {
    gaps_in = 6
    gaps_out = 12
    border_size = 2
    layout = dwindle
    resize_on_border = true
}

decoration {
    # Hexa 2: soft, continuous corners (a little squarer than a circle arc).
    rounding = 14
    rounding_power = 2.6
    active_opacity = 1.0
    inactive_opacity = 0.97
    blur {
        enabled = true
        size = 10
        passes = 3
        noise = 0.02
        vibrancy = 0.2
        vibrancy_darkness = 0.2
        new_optimizations = true
        # Menus and pop-ups get glass too (thin glass, design.MATERIALS).
        popups = true
        popups_ignorealpha = 0.2
    }
    # Depth: a wide soft shadow, lighter on windows in the background.
    shadow {
        enabled = true
        range = 30
        render_power = 3
        offset = 0 6
        color = rgba(0000004d)
        color_inactive = rgba(0000002e)
    }
}

# Hexa 2 motion: curves fitted to the springs in design.py (spring_bezier;
# common/tests/test_hexa2_motion.py keeps them in step). Speeds are in
# tenths of a second: each spring's settle time. Closing is quicker.
animations {
    enabled = true
    bezier = nexaSnappy, 0.359, 0.7, 0.134, 1.072
    bezier = nexaSmooth, 0.334, 0.409, 0.206, 0.997
    bezier = nexaGentle, 0.347, 0.691, 0.163, 0.994
    bezier = nexaOut, 0.55, 0, 1, 0.45
    animation = windowsIn, 1, 3.2, nexaSnappy, popin 87%
    animation = windowsOut, 1, 2.4, nexaOut, popin 90%
    animation = windowsMove, 1, 3.8, nexaSmooth
    animation = fadeIn, 1, 3.2, nexaSnappy
    animation = fadeOut, 1, 2.4, nexaOut
    animation = fadeSwitch, 1, 3.8, nexaSmooth
    animation = fadeShadow, 1, 3.8, nexaSmooth
    animation = fadeDim, 1, 3.8, nexaSmooth
    animation = border, 1, 8, nexaSmooth
    # Strata: layers lie one behind the other, so a workspace change slides
    # up or down with a fade, not sideways.
    animation = workspaces, 1, 6.8, nexaGentle, slidefadevert 20%
    animation = specialWorkspace, 1, 3.8, nexaSmooth, slidevert
    animation = layersIn, 1, 3.2, nexaSnappy, fade
    animation = layersOut, 1, 2.4, nexaOut, fade
}

input {
    kb_layout = us
    # Click to focus, like every desktop people know: the window you clicked
    # keeps the keyboard until you click another, wherever the pointer goes.
    # (1, focus follows the mouse, took the keyboard away from a window the
    # moment the pointer left it; every window floats, so that happened
    # all the time.) Scrolling still goes to the window under the pointer.
    follow_mouse = 2
    # and passing from one floating window to another doesn't move it either
    float_switch_override_focus = 0
    touchpad {
        natural_scroll = true
        tap-to-click = true
        tap-and-drag = true
        drag_lock = 1
        disable_while_typing = true
    }
}

# Three fingers up or down move through Strata's layers (workspaces). A
# quick flick is enough: its speed carries the swipe on (min_speed_to_force).
gesture = 3, vertical, workspace
gestures {
    workspace_swipe_distance = 300
    workspace_swipe_cancel_ratio = 0.2
    workspace_swipe_min_speed_to_force = 15
    workspace_swipe_create_new = false
}

# The pointer stays where you put it: focusing a window (the Dock bringing
# one back) used to jump it there, onto whatever window was on top.
cursor {
    no_warps = true
}

misc {
    disable_hyprland_logo = true
    disable_splash_rendering = true
    # No warning banners across the top of the screen at every login:
    # nexa-desktop starts Hyprland itself, with its own answer to a crash
    # (nexa-session-guard), and sets the desktop environment; hyprland-guiutils (optional dialogs)
    # isn't packaged by Alpine 3.24.
    disable_watchdog_warning = true
    disable_xdg_env_checks = true
    disable_hyprland_guiutils_check = true
    # If the lock screen ever dies, the session stays locked and nexa-locker's
    # watchdog starts swaylock to take the lock over; Hyprland refuses that
    # second lock unless this is on.
    allow_session_lock_restore = true
    force_default_wallpaper = 0
    focus_on_activate = true
}

# Normal-desktop feel: windows float and open centred (same as the sway session).
windowrule = float on, match:class .*
windowrule = center on, match:class .*

# Frosted glass behind the bar, Orbit and the panels, and behind their pop-up
# menus; the panels animate themselves, so Hyprland's own layer animation is
# off for them. Nexus opens from the middle, like a sheet coming forward.
layerrule = blur on, match:namespace ^(waybar|nexa-.*|assistant-presence)$
layerrule = blur_popups on, match:namespace ^(waybar|nexa-.*)$
layerrule = ignore_alpha 0.1, match:namespace ^(waybar|nexa-.*|assistant-presence)$
layerrule = animation popin 92%, match:namespace ^(nexa-nexus)$
layerrule = no_anim on, match:namespace ^(nexa-panel|nexa-deck|nexa-signals|nexa-strata|nexa-constellation|waybar|barhide-ghost)$

bind = SUPER, Return, exec, foot
bind = SUPER, D, exec, nexa-start
bind = SUPER, Space, exec, nexa-nexus
bind = SUPER, N, exec, nexa-deck
bind = SUPER, O, exec, pkill -USR1 -u "$(id -u)" -x nexa-orbit
bind = SUPER, A, exec, nexa-ai-gui
bind = SUPER SHIFT, A, exec, nexa-ai-gui --listen
bind = SUPER, Escape, exec, nexa-screen stop
bind = SUPER, E, exec, nexa-files
bind = SUPER, W, exec, nexa-browser
bind = SUPER SHIFT, C, killactive
bind = SUPER SHIFT, E, exec, nexa-power
bind = SUPER CTRL SHIFT, E, exit
bind = SUPER SHIFT, R, exec, hyprctl reload
bind = SUPER SHIFT, L, exec, nexa-lock
bind = SUPER, M, fullscreen, 1
bind = SUPER, F, fullscreen, 0
bind = SUPER SHIFT, Space, togglefloating
bind = , Print, exec, nexa-screenshot
bind = SHIFT, Print, exec, nexa-screenshot --select
bind = CTRL SHIFT, Escape, exec, nexa-pulse
bind = SUPER, Left, movefocus, l
bind = SUPER, Right, movefocus, r
bind = SUPER, Up, movefocus, u
bind = SUPER, Down, movefocus, d
bind = SUPER, Tab, exec, nexa-constellation
bind = ALT, Tab, cyclenext
bind = ALT, Tab, bringactivetotop
bind = SUPER, 1, workspace, 1
bind = SUPER, 2, workspace, 2
bind = SUPER, 3, workspace, 3
bind = SUPER, 4, workspace, 4
bind = SUPER, 5, workspace, 5
bind = SUPER SHIFT, 1, movetoworkspace, 1
bind = SUPER SHIFT, 2, movetoworkspace, 2
bind = SUPER SHIFT, 3, movetoworkspace, 3
bind = SUPER SHIFT, 4, movetoworkspace, 4
bind = SUPER SHIFT, 5, movetoworkspace, 5
# Strata: Super+scroll or Super+Page Down/Up through the five layers, with
# Shift taking the window along (nexa-strata).
bind = SUPER, mouse_down, exec, nexa-strata dive +1
bind = SUPER, mouse_up, exec, nexa-strata dive -1
bind = SUPER SHIFT, mouse_down, exec, nexa-strata carry +1
bind = SUPER SHIFT, mouse_up, exec, nexa-strata carry -1
bind = SUPER, Next, exec, nexa-strata dive +1
bind = SUPER, Prior, exec, nexa-strata dive -1
bind = SUPER SHIFT, Next, exec, nexa-strata carry +1
bind = SUPER SHIFT, Prior, exec, nexa-strata carry -1
bindm = SUPER, mouse:272, movewindow
# Alt + drag anywhere in a window moves it too (needs no title bar).
bindm = ALT, mouse:272, movewindow
bindm = SUPER, mouse:273, resizewindow
bindel = , XF86AudioRaiseVolume, exec, nexa-media-key volume-up
bindel = , XF86AudioLowerVolume, exec, nexa-media-key volume-down
bindl = , XF86AudioMute, exec, nexa-media-key mute
bindel = , XF86MonBrightnessUp, exec, nexa-media-key brightness-up
bindel = , XF86MonBrightnessDown, exec, nexa-media-key brightness-down
# Play/pause, next, previous: whatever is playing (Music, the browser) through MPRIS.
bindl = , XF86AudioPlay, exec, playerctl play-pause
bindl = , XF86AudioPause, exec, playerctl pause
bindl = , XF86AudioNext, exec, playerctl next
bindl = , XF86AudioPrev, exec, playerctl previous
bindl = , XF86AudioStop, exec, playerctl stop
bindl = , switch:on:Lid Switch, exec, nexa-lid

# Glass (clear or tinted) and the edge-lit borders, from nexa-theme: last, so
# it has the final word over the blur settings above.
# Settings > Mouse & Touchpad and > Accessibility (nexa-desktop makes sure they exist).
source = ~/.config/hypr/nexa-input.conf
source = ~/.config/hypr/nexa-access.conf
source = ~/.config/hypr/nexa-glass.conf
# What this graphics card takes (nexa-desktop, at each start): the last word.
source = ~/.config/hypr/nexa-gpu.conf
HYPR_EOF

    # Starts the user's desktop: Hyprland where a real GPU driver is loaded
    # (animations, blur), Sway otherwise, or if Hyprland fails to come up.
    cat > "$MNT_DIR/usr/local/bin/nexa-desktop" << 'DESKTOP_SESSION_EOF'
#!/bin/sh
# Override with one word, "sway" or "hyprland", in ~/.config/nexa/session
# or /etc/nexa/session.
choice=$(cat "$HOME/.config/nexa/session" /etc/nexa/session 2>/dev/null | head -n 1)

# Never a desktop inside a desktop: started from within a running session
# (anything that runs "nexa-desktop" by mistake), this would open a second
# full session in a window, with its own lock screen.
if [ -n "${WAYLAND_DISPLAY:-}" ] || [ -n "${HYPRLAND_INSTANCE_SIGNATURE:-}" ] || [ -n "${SWAYSOCK:-}" ]; then
    echo "nexa-desktop: already inside a desktop session; not starting another" >&2
    exit 1
fi

# NexaOS's own programs first, such as its "waydroid" before Alpine's.
export PATH=/usr/local/bin:$PATH

gpu_ok() {
    for drv in /sys/class/drm/card[0-9]*/device/driver; do
        case "$(basename "$(readlink "$drv" 2>/dev/null)")" in
            i915|xe|amdgpu|radeon|nouveau) return 0 ;;
        esac
    done
    return 1
}

# Sway draws with the GPU (gles2) when a real GPU driver is loaded, else with
# the CPU (pixman). If it can't start on the GPU, this machine is remembered
# (until its GPU driver or kernel changes) and Sway starts on the CPU, now and
# at later logins. WLR_RENDERER set by the user wins.
gpu_failed="$HOME/.cache/nexa/sway-gpu-failed"
gpu_id() {
    for drv in /sys/class/drm/card[0-9]*/device/driver; do
        basename "$(readlink "$drv" 2>/dev/null)"
    done | sort -u | tr '\n' ' '
    uname -r
}
# A phone's screen: upright and at least 1.7 times as tall as wide (tablet
# panels, often upright too, are 1.33 to 1.6). Every connected screen must be.
# The phone image (/etc/nexa/phone, scripts/build-mobile.sh) is always a phone.
# In a virtual machine its screen follows the shape of the window on the PC,
# so there it gets a phone's screen of its own, and the window shows it.
phone_screen() {
    phone_mode=
    if [ -e /etc/nexa/phone ]; then
        case "$(gpu_id)" in *virtio*) phone_mode=720x1440 phone_scale=2; return 0 ;; esac
    fi
    found=1
    for c in /sys/class/drm/card*-*; do
        [ "$(cat "$c/status" 2>/dev/null)" = connected ] || continue
        mode=$(head -n 1 "$c/modes" 2>/dev/null)
        w=${mode%%x*} h=${mode#*x}
        h=${h%%[!0-9]*}
        [ "${w:-0}" -gt 0 ] 2>/dev/null || return 1
        [ $((h * 10)) -ge $((w * 17)) ] || [ -e /etc/nexa/phone ] || return 1
        [ "$h" -ge "$w" ] || w=$h
        phone_scale=$(((w + 180) / 360))  # 720 wide: 2, 1080: 3
        [ "$phone_scale" -ge 1 ] || phone_scale=1
        found=0
    done
    return $found
}
screen_conf() {
    mkdir -p "$HOME/.config/sway"
    {
        echo "# Written by nexa-desktop at each start, for the screen it found."
        if phone_screen; then
            echo '# Apps are laid out for a screen 360 wide (docs/WRITING_NEXA_APPS.md).'
            [ -z "$phone_mode" ] || echo "output * mode --custom $phone_mode"
            echo "output * scale $phone_scale"
            echo 'set $floating_apps ^$'
            echo 'workspace_layout tabbed'
            echo '# No tab bar for a single window.'
            echo 'hide_edge_borders --i3 none'
            echo 'default_border none'
            echo '# ...and none to see for more: a second window covers the first.'
            echo 'font pango:monospace 1px'
            echo 'titlebar_padding 1 1'
            echo 'titlebar_border_thickness 0'
            for c in focused focused_inactive unfocused urgent; do echo "client.$c #170c29 #170c29 #170c29 #170c29 #170c29"; done
            echo '# nexa-hive covers the screen; behind it is what the boot animation'
            echo '# ended with, until the lock screen carries on from there.'
            echo 'swaybg_command -'
            echo 'exec nexa-bootframe'
        fi
    } > "$HOME/.config/sway/screen.conf"
}
start_sway() {
    screen_conf
    # Read by the lock screen, the apps' title bars and Nexa Doctor.
    # GTK_IM_MODULE: text fields tell Sway when they have the cursor, and
    # nexa-hive shows the on-screen keyboard.
    if phone_screen; then export NEXA_PHONE=1 GTK_IM_MODULE=wayland; else unset NEXA_PHONE; fi
    if [ -z "${WLR_RENDERER:-}" ] && gpu_ok && [ "$(cat "$gpu_failed" 2>/dev/null)" != "$(gpu_id)" ]; then
        started=$(date +%s)
        WLR_RENDERER=gles2 sway -c /etc/sway/config && exit 0
        status=$?
        # It ran, and ended later: a crash after the desktop was up, not this GPU.
        [ $(( $(date +%s) - started )) -lt 20 ] || exit "$status"
        mkdir -p "${gpu_failed%/*}"
        gpu_id > "$gpu_failed"
        echo "nexa-desktop: Sway couldn't start on the GPU; using the CPU renderer" >&2
    fi
    export WLR_RENDERER="${WLR_RENDERER:-pixman}"
    # GTK 4 apps on the CPU: its plain renderer (Hexa 2 phase 3,
    # scripts/bench-gtk4.sh): its GL one runs in software here, at twice the
    # CPU per frame and three times the memory.
    [ "$WLR_RENDERER" = pixman ] && export GSK_RENDERER="${GSK_RENDERER:-cairo}"
    exec sway -c /etc/sway/config
}

phone_screen && export NEXA_PHONE=1  # the phone has its own colours
nexa-theme apply --saved --no-reload >/dev/null 2>&1
# Hyprland refuses to start with a missing sourced file: Settings writes
# these when something is changed; until then they are empty.
mkdir -p "$HOME/.config/hypr"
for f in nexa-input.conf nexa-access.conf; do
    [ -f "$HOME/.config/hypr/$f" ] || : > "$HOME/.config/hypr/$f"
done
# The phone interface (nexa-hive) is made for Sway.
phone_screen && start_sway
case "$choice" in
    sway) start_sway ;;
    hyprland) ;;
    *) { gpu_ok && command -v Hyprland >/dev/null 2>&1; } || start_sway ;;
esac

mkdir -p "$HOME/.cache"
# How much of the graphics to use, from how the last starts went.
level=$(nexa-session-guard begin "$(gpu_id) $(Hyprland --version 2>/dev/null | head -n 1) $(cat /etc/nexaos-build 2>/dev/null)")
[ "$level" = 2 ] && start_sway
gpu_conf="$HOME/.config/hypr/nexa-gpu.conf"
if [ "$level" = 1 ]; then
    cat > "$gpu_conf" << 'SIMPLE_EOF'
# Written by nexa-desktop at each start: the full effects failed here.
decoration {
    rounding_power = 2
    blur {
        enabled = false
    }
    shadow {
        enabled = false
    }
}
animations {
    enabled = false
}
SIMPLE_EOF
elif gpu_id | grep -qwE 'nouveau|radeon'; then
    cat > "$gpu_conf" << 'NOUVEAU_EOF'
# Written by nexa-desktop at each start: NVIDIA (nouveau runs the card at its
# starting clocks) and old AMD cards get the lighter glass of NexaOS before
# Hexa 2, which is known to run on them (GTX 970).
decoration {
    rounding = 12
    rounding_power = 2
    blur {
        size = 8
        passes = 3
        noise = 0.0117
        vibrancy = 0.17
        vibrancy_darkness = 0
        popups = false
    }
    shadow {
        range = 24
    }
}
layerrule = blur_popups off, match:namespace ^(waybar|nexa-.*)$
NOUVEAU_EOF
else
    : > "$gpu_conf"
fi
started=$(date +%s)
# Not start-hyprland: after a crash it starts Hyprland's safe mode, which
# loads no config (a black screen). Ending here has nexa-sessiond clear up
# and start the desktop again, a level down if need be.
Hyprland -c /etc/hypr/hyprland.conf >"$HOME/.cache/nexa-hyprland.log" 2>&1
status=$?
nexa-session-guard ended "$status" $(( $(date +%s) - started ))
exit "$status"
DESKTOP_SESSION_EOF
    chmod +x "$MNT_DIR/usr/local/bin/nexa-desktop"

    echo "[*] Generating Waybar configuration..."
    mkdir -p "$MNT_DIR/etc/xdg/waybar"
    cat > "$MNT_DIR/etc/xdg/waybar/config" << 'WAYBAR_CONFIG_EOF'
{
    "layer": "top",
    "position": "top",
    "height": 38,
    "modules-left": ["custom/start", "sway/workspaces", "sway/mode", "sway/scratchpad"],
    "modules-center": ["clock"],
    "modules-right": ["network", "backlight", "pulseaudio", "battery", "custom/notify", "custom/control"],

    "custom/start": {
        "format": "",
        "tooltip-format": "Start (Super+D)",
        "on-click": "nexa-start"
    },

    "sway/workspaces": {
        "disable-scroll": true,
        "all-outputs": true
    },

    "sway/scratchpad": {
        "format": "minimized ({count})",
        "format-empty": "",
        "tooltip": true,
        "tooltip-format": "{app}: {title}"
    },

    "clock": {
        "format": "{:%a %d %b   %H:%M}",
        "tooltip-format": "{:%A %d %B %Y}",
        "interval": 30,
        "on-click": "nexa-deck now"
    },

    "network": {
        "format-wifi": "  {essid}",
        "format-ethernet": "  Wired",
        "format-disconnected": "  Offline",
        "tooltip-format-wifi": "{essid} · {signalStrength}%",
        "on-click": "nexa-deck wifi",
        "on-click-right": "nexa-network"
    },

    "backlight": {
        "format": "  {percent}%",
        "on-scroll-up": "brightnessctl set 5%+",
        "on-scroll-down": "brightnessctl set 5%-",
        "on-click": "nexa-deck brightness"
    },

    "pulseaudio": {
        "format": "{icon}  {volume}%",
        "format-muted": "  Muted",
        "format-icons": {"default": ["", ""]},
        "on-click": "nexa-deck sound",
        "on-click-right": "nexa-volume"
    },

    "battery": {
        "states": {"warning": 25, "critical": 10},
        "format": "{icon}  {capacity}%",
        "format-charging": "  {capacity}%",
        "format-plugged": "  {capacity}%",
        "format-icons": ["", "", "", "", ""],
        "tooltip-format": "{timeTo}",
        "on-click": "nexa-deck now"
    },

    "custom/notify": {
        "exec": "nexa-bar-notify",
        "return-type": "json",
        "interval": 3,
        "on-click": "nexa-deck signals"
    },

    "custom/control": {
        "format": "",
        "tooltip-format": "Deck (Super+N)",
        "on-click": "nexa-deck"
    }
}
WAYBAR_CONFIG_EOF

    sed -e 's#"sway/workspaces", "sway/mode", "sway/scratchpad"#"hyprland/workspaces"#' \
        -e 's#"sway/workspaces": {#"hyprland/workspaces": {#' \
        "$MNT_DIR/etc/xdg/waybar/config" > "$MNT_DIR/etc/xdg/waybar/config-hyprland"

    # The top bar, as Settings > Personalization > Top bar says: always
    # shown (it keeps its space), or hidden until the pointer rests on the
    # top edge of the screen (nexa-barhide, C), drawn over the windows then.
    # NexaOS's Hyprland plugins (tools-cpp/nexa-hypr, C++): nexa-hypr.so
    # (windows open from and go back to Orbit) and nexa-lens.so (glass that
    # bends at its edges). Loaded once Hyprland is up (exec-once).
    cat > "$MNT_DIR/usr/local/bin/nexa-hypr-plugin" << 'HYPRPLUGIN_EOF'
#!/bin/sh
# Loads NexaOS's Hyprland plugins, when asked for: ~/.config/nexa/hypr-plugin
# holds "on" (both) or "nolens" (no lens). Off without it, until they have
# been seen working on real graphics cards. If a start with them crashes,
# nexa-session-guard notes it and they stay off for that Hyprland.
lib=/usr/local/lib/nexa
[ -n "${HYPRLAND_INSTANCE_SIGNATURE:-}" ] || exit 0
choice=$(cat "$HOME/.config/nexa/hypr-plugin" 2>/dev/null)
case "$choice" in on|nolens) ;; *) exit 0 ;; esac
state=$HOME/.cache/nexa
ver=$(Hyprland --version 2>/dev/null | head -n 1)
[ "$(cat "$state/desktop-plugins-failed" 2>/dev/null)" = "$ver" ] && exit 0
[ "$(sed -n 1p "$state/desktop-level" 2>/dev/null)" = 1 ] && exit 0
mkdir -p "$state"
printf '%s\n' "$ver" > "$state/desktop-plugins"
hyprctl plugin load "$lib/nexa-hypr.so"
[ "$choice" = nolens ] || hyprctl plugin load "$lib/nexa-lens.so"
HYPRPLUGIN_EOF
    chmod +x "$MNT_DIR/usr/local/bin/nexa-hypr-plugin"

    cat > "$MNT_DIR/usr/local/bin/nexa-on" << 'NEXAON_EOF'
#!/bin/sh
# Start a part of the desktop only where it belongs (Sway's config):
#   nexa-on pc COMMAND... | nexa-on phone COMMAND...
# nexa-desktop sets NEXA_PHONE=1 when the screen is a phone's.
[ "${NEXA_PHONE:-0}" = 1 ] && here=phone || here=pc
[ "$1" = "$here" ] || exit 0
shift
exec "$@"
NEXAON_EOF
    chmod +x "$MNT_DIR/usr/local/bin/nexa-on"
    cat > "$MNT_DIR/usr/local/bin/nexa-bar" << 'NEXABAR_EOF'
#!/bin/sh
mode=$(cat "${XDG_CONFIG_HOME:-$HOME/.config}/nexa/topbar" 2>/dev/null)
if [ -n "${HYPRLAND_INSTANCE_SIGNATURE:-}" ]; then
    base=/etc/xdg/waybar/config-hyprland
else
    base=/etc/xdg/waybar/config
fi
pkill -u "$(id -u)" -x nexa-barhide 2>/dev/null
# Hexa 2 glass on Sway: the bar's style with a blurred copy of the wallpaper
# under its tint (nexa-frost writes it), once there is one.
frost_css=${XDG_CACHE_HOME:-$HOME/.cache}/nexa/waybar-frost.css
if [ -z "${HYPRLAND_INSTANCE_SIGNATURE:-}" ] && [ -s "$frost_css" ]; then
    set -- -s "$frost_css"
else
    set --
fi
# Settings > Date & Time: a 12-hour clock ("2:05 PM") instead of 14:05.
clock=$(cat "${XDG_CONFIG_HOME:-$HOME/.config}/nexa/clock" 2>/dev/null)
autohide=
[ "$mode" = autohide ] && command -v nexa-barhide >/dev/null 2>&1 && autohide=1
if [ -n "$autohide" ] || [ "$clock" = 12h ]; then
    dir=${XDG_RUNTIME_DIR:-/tmp}/nexa-bar
    mkdir -p "$dir"
    cp "$base" "$dir/config"
    [ "$clock" = 12h ] && sed -i 's/%H:%M/%-I:%M %p/g' "$dir/config"
    if [ -n "$autohide" ]; then
        sed -i 's/"layer": "top",/"layer": "top", "exclusive": false, "start_hidden": true,/' "$dir/config"
        height=$(sed -n 's/.*"height": *\([0-9]*\).*/\1/p' "$base" | head -n 1)
        nexa-barhide "${height:-38}" &
    fi
    exec waybar -c "$dir/config" "$@"
fi
exec waybar -c "$base" "$@"
NEXABAR_EOF
    chmod +x "$MNT_DIR/usr/local/bin/nexa-bar"


fi

echo "[✓] Configuration files generated"
