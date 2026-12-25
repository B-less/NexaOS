#!/bin/sh
# Choosing a file on a phone (common/nexa_common/phone_files.py), with GTK 3
# as in most apps and GTK 4 as in Settings. Screenshots: OUT_DIR.
# Usage: sh scripts/test-phone-files.sh [OUT_DIR]
set -eu
repo=$(cd "$(dirname "$0")/.." && pwd)
version=$(sed -n 's/^ALPINE_VERSION=//p' "$repo/build.conf")
out=${1:-$repo/dist/phone-files}
mkdir -p "$out"
out=$(cd "$out" && pwd)
for gtk in 3 4; do
    docker run --rm --cap-add SYS_NICE -v "$repo:/src:ro" -v "$out:/out" -e OUT=/out -e GTK="$gtk" "nexa-apptest:${version%.*}" sh -c '
export XDG_RUNTIME_DIR=/tmp/xdg WLR_BACKENDS=headless WLR_RENDERER=pixman WLR_LIBINPUT_NO_DEVICES=1 HOME=/root GSK_RENDERER=cairo \
    NEXA_PHONE=1 PYTHONDONTWRITEBYTECODE=1
mkdir -p $XDG_RUNTIME_DIR /usr/share/icons
chmod 700 $XDG_RUNTIME_DIR
cp -r /src/assets/iconset/NexaHexa /usr/share/icons/
PYTHONPATH=/src/common python3 -m nexa_common.themes apply --saved --no-reload >/dev/null
printf "output * resolution 720x1440 scale 2 bg #1b1030 solid_color\ndefault_border none\ndefault_floating_border none\nhide_edge_borders --i3 none\nworkspace_layout tabbed\ngaps top 26\ngaps bottom 28\n" > /tmp/sway.conf
exec dbus-run-session -- sh -c "
sway -c /tmp/sway.conf >/tmp/sway.log 2>&1 &
for i in \$(seq 50); do ls \$XDG_RUNTIME_DIR/wayland-* >/dev/null 2>&1 && break; sleep 0.2; done
export WAYLAND_DISPLAY=\$(basename \$(ls \$XDG_RUNTIME_DIR/wayland-* | grep -v lock | head -1))
timeout 100 python3 /src/common/tests/headless_phone_files.py \$GTK 2>/tmp/err.log; rc=\$?
grep -E \"Traceback|Error|CRITICAL|WARNING\" -A8 /tmp/err.log | grep -v dbus | head -40
exit \$rc
"
' > "$out/log$gtk.txt" 2>&1 &
done
wait
cat "$out/log3.txt" "$out/log4.txt"
[ "$(cat "$out/log3.txt" "$out/log4.txt" | grep -c '^all passed$')" = 2 ] || { echo FAILED; exit 1; }
