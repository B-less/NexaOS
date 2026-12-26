#!/bin/sh
# nexa-hive, the phone's home (tools-c/nexa-hive): unit tests, then a
# 720x1440 headless Sway with a pointer as the finger. Screenshots: OUT_DIR.
# Usage: sh scripts/test-hive.sh [OUT_DIR]   (default dist/hive-test)
# PARTS="headless_opening.py" runs one part, SLOW=0.4 gives it 0.4 processors.
set -eu
repo=$(cd "$(dirname "$0")/.." && pwd)
version=$(sed -n 's/^ALPINE_VERSION=//p' "$repo/build.conf")
out=${1:-$repo/dist/hive-test}
mkdir -p "$out" "$repo/build/test"
[ -n "${KEEP_BUILD:-}" ] || docker run --rm -v "$repo:/src" -e OWNER="$(id -u):$(id -g)" "nexa-rust-apps:${version%.*}" sh -c '
set -e
cd /src/tools-c/nexa-hive
make -s test
make -s nexa-hive
install -m 0755 nexa-hive /src/build/test/nexa-hive
rm -f nexa-hive hive-test
chown "$OWNER" /src/build/test/nexa-hive
'
for t in nexa-signald nexa-signalctl; do
    [ -x "$repo/build/native/$t" ] || { echo "build/native/$t is missing: sh scripts/build-native.sh"; exit 1; }
done
# The phone's app list: the image's, with the phone's own apps.
root=$(mktemp -d)
trap 'rm -rf "$root"' EXIT
mkdir -p "$root/usr/share/applications"
cp "$repo"/rootfs/usr/share/applications/*.desktop "$root/usr/share/applications/"
NEXAOS_BASE="$repo" NEXA_ARCH=aarch64 sh "$repo/scripts/stage-phone-apps.sh" "$root" >/dev/null
part() {
docker run --rm --cap-add SYS_NICE -v "$repo:/src:ro" -v "$root/usr/share/applications:/desktop:ro" -v "$(cd "$out" && pwd):/out" -e OUT=/out -e T="$1" -e ONLY ${SLOW:+--cpus "$SLOW"} "nexa-apptest:${version%.*}" sh -c '
apk info -e wtype wvkbd libnotify | grep -q wvkbd || apk add --no-cache -q wtype wvkbd libnotify >/dev/null
export XDG_RUNTIME_DIR=/tmp/xdg WLR_BACKENDS=headless WLR_RENDERER=pixman WLR_LIBINPUT_NO_DEVICES=1 HOME=/root
mkdir -p $XDG_RUNTIME_DIR /tmp/bin && chmod 700 $XDG_RUNTIME_DIR
cp /src/build/test/nexa-hive /src/build/native/nexa-signald /src/build/native/nexa-signalctl /src/screenshot/nexa-screenshot /tmp/bin/
export PATH=/tmp/bin:$PATH
mkdir -p /usr/share/icons && cp -r /src/assets/iconset/NexaHexa /usr/share/icons/
printf "output * resolution 720x1440 scale 2 bg #000000 solid_color\nseat * xcursor_theme Adwaita 24\ndefault_border none\ndefault_floating_border none\nworkspace_layout tabbed\nhide_edge_borders --i3 none\n" > /tmp/sway.conf
exec dbus-run-session -- sh -c "
sway -c /tmp/sway.conf >/tmp/sway.log 2>&1 &
for i in \$(seq 50); do ls \$XDG_RUNTIME_DIR/wayland-* >/dev/null 2>&1 && break; sleep 0.2; done
export SWAYSOCK=\$(ls \$XDG_RUNTIME_DIR/sway-ipc.* | head -1) WAYLAND_DISPLAY=\$(basename \$(ls \$XDG_RUNTIME_DIR/wayland-* | grep -v lock | head -1))
nexa-signald &
python3 /src/tools-c/nexa-hive/tests/$T
"
'
}
# Each part in a container of its own, at the same time.
pids=
for t in ${PARTS:-headless_hive.py headless_typing.py headless_opening.py headless_back.py headless_android.py}; do
    part "$t" > "$out/$t.log" 2>&1 & pids="$pids $!"
done
bad=0
for p in $pids; do wait "$p" || bad=1; done
for t in ${PARTS:-headless_hive.py headless_typing.py headless_opening.py headless_back.py headless_android.py}; do echo "== $t"; grep -vE "dbus-|SpiRegistry" "$out/$t.log"; done
exit $bad
