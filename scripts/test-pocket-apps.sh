#!/bin/sh
# The everyday apps (phone-apps/) on a phone's screen: Contacts, Phone and
# Messages with a pretend modem, Clock, Calendar, Camera, Recorder, Weather,
# Android Apps (a pretend Android), Maps (a pretend OpenStreetMap; NET="docker options" and the group "live_maps"
# for the real one) and nexa-remind ringing while they are closed. Pictures in OUT_DIR.
# Usage: sh scripts/test-pocket-apps.sh [OUT_DIR] ["APP APP" ...]
# (each group runs in a container of its own, side by side)
set -eu
repo=$(cd "$(dirname "$0")/.." && pwd)
version=$(sed -n 's/^ALPINE_VERSION=//p' "$repo/build.conf")
out=${1:-$repo/dist/pocket-apps}
[ $# -eq 0 ] || shift
mkdir -p "$out"
out=$(cd "$out" && pwd)
rm -f "$out"/log*.txt
image="nexa-pockettest:${version%.*}"
docker image inspect "$image" >/dev/null 2>&1 ||
    printf 'FROM nexa-apptest:%s\nRUN apk add -q gst-plugins-good alsa-utils py3-gst gstreamer-tools gst-plugins-base-utils || apk add -q gst-plugins-good alsa-utils py3-gst gstreamer-tools\n' "${version%.*}" | docker build -q -t "$image" - >/dev/null
docker run --rm -v "$repo:/src:ro" -e PYTHONDONTWRITEBYTECODE=1 "$image" sh -c "python3 /src/phone-apps/tests/test_maps.py && python3 /src/phone-apps/tests/test_pocket.py" > "$out/log0.txt" 2>&1 &
[ $# -gt 0 ] || set -- "contacts phone messages" "clock" "calendar" "camera recorder weather programs" "maps" "androidapps"
n=1
for group; do
# shellcheck disable=SC2086
docker run --rm --cap-add SYS_NICE ${NET:-} -v "$repo:/src:ro" -v "$out:/out" "$image" sh -c '
export XDG_RUNTIME_DIR=/tmp/xdg WLR_BACKENDS=headless WLR_RENDERER=pixman WLR_LIBINPUT_NO_DEVICES=1 HOME=/root \
    NEXA_PHONE=1 PYTHONDONTWRITEBYTECODE=1 OUT=/out MOCK_DIR=/tmp/mock NEXA_MODEM_BUS=session NEXA_CAMERA=test \
    PYTHONPATH=/src/phone-apps:/src/common LANG=C.UTF-8
mkdir -p $XDG_RUNTIME_DIR /usr/share/icons $HOME/Pictures $HOME/Music $HOME/Videos $HOME/Documents $MOCK_DIR
chmod 700 $XDG_RUNTIME_DIR
cp -r /src/assets/iconset/NexaHexa /usr/share/icons/
for a in ring phone messages calendar; do printf "#!/bin/sh\nexec python3 -m nexa_$a \"\$@\"\n" > /usr/local/bin/nexa-$a; done
printf "#!/bin/sh\nexit 0\n" > /usr/local/bin/nexa-phone   # the test has the window itself
chmod +x /usr/local/bin/nexa-*
python3 -m nexa_common.themes apply --saved --no-reload >/dev/null
printf "output * resolution 720x1440 scale 2 bg #1b1030 solid_color\ndefault_border none\ndefault_floating_border none\nhide_edge_borders --i3 none\nworkspace_layout tabbed\ngaps top 26\ngaps bottom 28\n" > /tmp/sway.conf
exec dbus-run-session -- sh -c "
sway -c /tmp/sway.conf >/tmp/sway.log 2>&1 &
for i in \$(seq 50); do ls \$XDG_RUNTIME_DIR/wayland-* >/dev/null 2>&1 && break; sleep 0.2; done
export SWAYSOCK=\$(ls \$XDG_RUNTIME_DIR/sway-ipc.* | head -1) WAYLAND_DISPLAY=\$(basename \$(ls \$XDG_RUNTIME_DIR/wayland-* | grep -v lock | head -1))
python3 /src/phone-apps/tests/headless.py no_modem 2>&1 | grep -v \"ALL PASS\"
python3 /src/phone-apps/tests/mock_modem.py >/tmp/mock.log 2>&1 &
sleep 1
python3 -m nexa_pocket.remind >/tmp/remind.log 2>&1 &
sleep 1
python3 /src/phone-apps/tests/headless.py $* 2>&1
code=\$?
echo --- mock; cat /tmp/mock.log; echo --- remind; cat /tmp/remind.log
exit \$code
"
' sh "$group" > "$out/log$n.txt" 2>&1 &
    n=$((n + 1))
done
wait
cat "$out"/log[0-9]*.txt > "$out/log.txt"
grep -E "^FAIL|Error|File|Traceback|^nexa-remind" "$out/log.txt" | grep -v dbus-daemon || true
[ "$(grep -c "^ALL PASS" "$out/log.txt")" -eq "$n" ] && ! grep -q "^FAIL" "$out/log.txt" && echo "all passed ($(grep -c ^PASS "$out/log.txt") checks)" || { echo FAILED; exit 1; }
