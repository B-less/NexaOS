#!/bin/sh
# Stage the everyday apps (phone-apps/): Contacts, Clock, Calendar, Camera,
# Recorder, Weather and Maps everywhere; Phone and Messages only on the phone
# (a PC has no modem). nexa-remind rings and reminds while they are closed.
set -eu

rootfs=${1:-rootfs}
base=${NEXAOS_BASE:-/home/nexa/NexaOS}
lib="$rootfs/usr/local/lib/nexa-pocket"
bin="$rootfs/usr/local/bin"
share="$rootfs/usr/share/applications"

rm -rf "$lib"
mkdir -p "$lib" "$bin" "$share"
for d in "$base"/phone-apps/nexa_*; do
    cp -a "$d" "$lib/"
done
find "$lib" -name __pycache__ -type d -prune -exec rm -rf {} +

launcher() {  # program module
    printf '%s\n' '#!/bin/sh' '. /usr/local/lib/nexa-wayland-env.sh' \
        "exec env PYTHONPATH=\"/usr/local/lib/nexa-pocket:/usr/local/lib/nexa-common:\${PYTHONPATH:-}\" python3 -m $2 \"\$@\"" > "$bin/$1"
    chmod +x "$bin/$1"
}

app() {  # id name comment categories [more lines]
    launcher "nexa-$1" "nexa_$1"
    {
        printf '%s\n' '[Desktop Entry]' 'Type=Application' "Name=$2" "Comment=$3" "Exec=/usr/local/bin/nexa-$1${6:-}" "Icon=nexa-$1" 'Terminal=false' "Categories=$4"
        [ -z "${5:-}" ] || printf '%s\n' "$5"
    } > "$share/nexa-$1.desktop"
}

app contacts Contacts "The people you call and write to" "Office;ContactManagement;" "MimeType=text/vcard;text/x-vcard;" " %f"
app clock Clock "Alarms, world time, stopwatch and timer" "Utility;Clock;"
app calendar Calendar "Your days, with reminders" "Office;Calendar;"
app camera Camera "Photos and videos" "AudioVideo;Photography;"
app recorder Recorder "Record a voice or a sound" "AudioVideo;Audio;Recorder;"
app weather Weather "Now and the next days" "Utility;"
app maps Maps "Look around, find a place and the way there" "Utility;Maps;" "MimeType=x-scheme-handler/geo;" " %u"
if [ "${NEXA_ARCH:-x86_64}" = aarch64 ]; then
    app phone Phone "Call someone" "Network;Telephony;" "MimeType=x-scheme-handler/tel;" " %u"
    app androidapps "Android Apps" "Apps made for Android" "Utility;"
    # Android's service runs as root and mounts what it is told to, so it is
    # only started by the broker, and only the owner may talk to it. Waydroid's
    # own way lets any program wake it.
    rm -f "$rootfs/usr/share/dbus-1/system-services/id.waydro.Container.service"
    if [ -f "$rootfs/usr/share/dbus-1/system.d/id.waydro.Container.conf" ]; then
        cat > "$rootfs/usr/share/dbus-1/system.d/id.waydro.Container.conf" << 'BUS_EOF'
<!DOCTYPE busconfig PUBLIC "-//freedesktop//DTD D-BUS Bus Configuration 1.0//EN" "http://www.freedesktop.org/standards/dbus/1.0/busconfig.dtd">
<busconfig>
    <policy context="default">
        <deny send_destination="id.waydro.Container"/>
    </policy>
    <policy group="wheel">
        <allow send_destination="id.waydro.Container"/>
    </policy>
    <policy user="root">
        <allow own="id.waydro.Container"/>
        <allow send_destination="id.waydro.Container"/>
    </policy>
</busconfig>
BUS_EOF
    fi
    # Before Waydroid's own in the owner's PATH: an Android app's icon runs
    # "waydroid app launch NAME", which needs that service.
    cat > "$bin/waydroid" << 'RUN_EOF'
#!/bin/sh
case "$1" in app|show-full-ui) [ "$(id -u)" = 0 ] || nexa-brokerd call android_start >/dev/null ;; esac
# How big things are in Android: 20 times this many dots an inch. 16 is right
# for a screen shown at twice its size, as a phone's is.
export GRID_UNIT_PX="${GRID_UNIT_PX:-16}"
exec /usr/bin/waydroid "$@"
RUN_EOF
    chmod +x "$bin/waydroid"
    # Waydroid's own entry: the same as ours.
    rm -f "$share/Waydroid.desktop" "$share"/waydroid.*.desktop
    app messages Messages "Write a text" "Network;Telephony;" "MimeType=x-scheme-handler/sms;" " %u"
else
    rm -rf "$lib/nexa_messages"  # Messages uses Phone; neither is for a PC
    rm -rf "$lib/nexa_phone"
    rm -rf "$lib/nexa_androidapps"  # until the PC's kernel can run it
fi
launcher nexa-ring nexa_ring
launcher nexa-remind nexa_pocket.remind
echo "phone apps staged into $rootfs"
