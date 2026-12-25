#!/bin/sh
# Every NexaOS app on a phone's screen (720x1440 at scale 2, the look of
# common/nexa_common/phone.py): each window, each page of Settings and each
# tab has to fit 360 units. Screenshots: OUT_DIR.
# Usage: sh scripts/test-phone-apps.sh [OUT_DIR] [MODULE...]
# (default dist/phone-apps, all apps; JOBS containers at a time, default 3)
set -eu
repo=$(cd "$(dirname "$0")/.." && pwd)
version=$(sed -n 's/^ALPINE_VERSION=//p' "$repo/build.conf")
out=${1:-$repo/dist/phone-apps}
[ $# -eq 0 ] || shift
mkdir -p "$out"
out=$(cd "$out" && pwd)
all="nexa_settings:settings-app nexa_files:file-manager nexa_browser:browser nexa_ai.gui:nexa-ai nexa_pulse:pulse
nexa_music:music-player nexa_notes:notes nexa_store:store nexa_software:software-center nexa_viewer:image-viewer
nexa_pdf:pdf-viewer nexa_edit:text-editor nexa_calc:calculator nexa_archive:archive nexa_chars:chars
nexa_clipboard:clipboard nexa_colorpicker:colorpicker nexa_network:network-settings nexa_power:power
nexa_volume:volume-mixer"
jobs=${JOBS:-3}
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
i=0
for app in $all; do
    if [ $# -gt 0 ]; then
        case " $* " in *" ${app%%:*} "*) ;; *) continue ;; esac
    fi
    echo "${app%%:*} ${app#*:}" >> "$work/list.$((i % jobs))"
    i=$((i + 1))
done
for list in "$work"/list.*; do
    docker run --rm --cap-add SYS_NICE -v "$repo:/src:ro" -v "$list:/apps:ro" -v "$out:/out" "nexa-apptest:${version%.*}" sh -c '
export XDG_RUNTIME_DIR=/tmp/xdg WLR_BACKENDS=headless WLR_RENDERER=pixman WLR_LIBINPUT_NO_DEVICES=1 HOME=/root GSK_RENDERER=cairo \
    WEBKIT_DISABLE_DMABUF_RENDERER=1 WEBKIT_DISABLE_COMPOSITING_MODE=1 NEXA_PHONE=1 PYTHONDONTWRITEBYTECODE=1
mkdir -p $XDG_RUNTIME_DIR /usr/share/icons $HOME/Documents $HOME/Downloads $HOME/Pictures $HOME/Music $HOME/.local/share/nexa-notes
chmod 700 $XDG_RUNTIME_DIR
cp -r /src/assets/iconset/NexaHexa /usr/share/icons/
echo "Shopping list" > $HOME/.local/share/nexa-notes/a.txt
echo "Ideas for the weekend" > $HOME/.local/share/nexa-notes/b.txt
echo hello > $HOME/note.txt
cp /src/assets/wallpapers/nexa-horizon.png /src/assets/iconset/preview.png $HOME/Pictures/
for n in Morning Evening "A song with quite a long name that goes on"; do head -c 3200000 /dev/zero > "$HOME/Music/$n.mp3"; done
mkdir -p $HOME/Music/Albums
PYTHONPATH=/src/common python3 -m nexa_common.themes apply --saved --no-reload >/dev/null
printf "output * resolution 720x1440 scale 2 bg #1b1030 solid_color\ndefault_border none\ndefault_floating_border none\nhide_edge_borders --i3 none\nworkspace_layout tabbed\ngaps top 26\ngaps bottom 28\n" > /tmp/sway.conf
exec dbus-run-session -- sh -c "
sway -c /tmp/sway.conf >/tmp/sway.log 2>&1 &
for i in \$(seq 50); do ls \$XDG_RUNTIME_DIR/wayland-* >/dev/null 2>&1 && break; sleep 0.2; done
export SWAYSOCK=\$(ls \$XDG_RUNTIME_DIR/sway-ipc.* | head -1) WAYLAND_DISPLAY=\$(basename \$(ls \$XDG_RUNTIME_DIR/wayland-* | grep -v lock | head -1))
while read -r mod dir; do
    PYTHONPATH=/src/\$dir:/src/common timeout 100 python3 /src/scripts/phone-probe.py \$mod /out </dev/null >/tmp/log 2>&1
    code=\$?
    grep -E \"^(PASS|FAIL|phone:|[A-Za-z.]*(Error|Exception))\" /tmp/log
    [ \$code -eq 0 ] || { echo \"FAIL \$mod ended with \$code\"; grep -q ^FAIL /tmp/log || tail -5 /tmp/log; }
done < /apps
"
' > "$list.log" 2>&1 &
done
wait
grep -hE "^(PASS|FAIL|phone:| |[A-Za-z.]*(Error|Exception))" "$work"/*.log | awk '!seen[$0]++'  | tee "$out/log.txt"
if grep -q "^FAIL" "$out/log.txt" || ! grep -q "^PASS" "$out/log.txt"; then echo "FAILED"; exit 1; fi
echo "all passed"
