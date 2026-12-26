#!/bin/sh
# Settings on a phone's screen: only its pages, and each switch changes
# something (common/tests/headless_phone_settings.py); and a new phone's first
# setup (headless_phone_hello.py). Screenshots: OUT_DIR.
# Usage: sh scripts/test-phone-settings.sh [OUT_DIR]
set -eu
repo=$(cd "$(dirname "$0")/.." && pwd)
version=$(sed -n 's/^ALPINE_VERSION=//p' "$repo/build.conf")
out=${1:-$repo/dist/phone-settings}
mkdir -p "$out"
part() {
docker run --rm -e TEST=$1 --cap-add SYS_NICE -v "$repo:/src:ro" -v "$(cd "$out" && pwd):/out" -e OUT=/out "nexa-apptest:${version%.*}" sh -c '
export XDG_RUNTIME_DIR=/tmp/xdg WLR_BACKENDS=headless WLR_RENDERER=pixman WLR_LIBINPUT_NO_DEVICES=1 HOME=/root GSK_RENDERER=cairo \
    NEXA_PHONE=1 PYTHONDONTWRITEBYTECODE=1
mkdir -p $XDG_RUNTIME_DIR /usr/share/icons
chmod 700 $XDG_RUNTIME_DIR
cp -r /src/assets/iconset/NexaHexa /usr/share/icons/
[ -d /usr/share/zoneinfo/Africa ] || apk add -q --no-cache tzdata >/dev/null
PYTHONPATH=/src/common python3 -m nexa_common.themes apply --saved --no-reload >/dev/null
printf "output * resolution 720x1440 scale 2 bg #1b1030 solid_color\ndefault_border none\ndefault_floating_border none\nhide_edge_borders --i3 none\nworkspace_layout tabbed\ngaps top 26\ngaps bottom 28\n" > /tmp/sway.conf
exec dbus-run-session -- sh -c "
sway -c /tmp/sway.conf >/tmp/sway.log 2>&1 &
for i in \$(seq 50); do ls \$XDG_RUNTIME_DIR/wayland-* >/dev/null 2>&1 && break; sleep 0.2; done
export SWAYSOCK=\$(ls \$XDG_RUNTIME_DIR/sway-ipc.* | head -1) WAYLAND_DISPLAY=\$(basename \$(ls \$XDG_RUNTIME_DIR/wayland-* | grep -v lock | head -1))
timeout 150 python3 /src/common/tests/\$TEST 2>/tmp/err.log; rc=\$?
grep -E \"Traceback|Error|CRITICAL\" -A8 /tmp/err.log | head -40
exit \$rc
"
'
}
(part headless_phone_hello.py > "$out/hello.txt" 2>&1) & hello=$!
rc=0
part headless_phone_settings.py || rc=1
wait $hello || rc=1
cat "$out/hello.txt"
exit $rc
