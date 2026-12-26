#!/bin/sh
# Nexa Browser on a phone's screen: common/tests/headless_phone_browser.py.
# Screenshots: OUT_DIR. LIVE=https://... opens that page as well (with the
# computer's own network, proxy and CA_BUNDLE).
# Usage: sh scripts/test-phone-browser.sh [OUT_DIR]
set -eu
repo=$(cd "$(dirname "$0")/.." && pwd)
version=$(sed -n 's/^ALPINE_VERSION=//p' "$repo/build.conf")
out=${1:-$repo/dist/phone-browser}
mkdir -p "$out"
out=$(cd "$out" && pwd)
net=
if [ -n "${LIVE:-}" ]; then
    net="--network host -e LIVE=$LIVE -e https_proxy=${HTTPS_PROXY:-} -e http_proxy=${HTTPS_PROXY:-} -e no_proxy=127.0.0.1,localhost"
    [ -z "${CA_BUNDLE:-}" ] || net="$net -v $CA_BUNDLE:/etc/ssl/certs/ca-certificates.crt:ro"
fi
# shellcheck disable=SC2086
docker run --rm --cap-add SYS_NICE $net -v "$repo:/src:ro" -v "$out:/out" -e OUT=/out "nexa-apptest:${version%.*}" sh -c '
export XDG_RUNTIME_DIR=/tmp/xdg WLR_BACKENDS=headless WLR_RENDERER=pixman WLR_LIBINPUT_NO_DEVICES=1 HOME=/root \
    WEBKIT_DISABLE_DMABUF_RENDERER=1 WEBKIT_DISABLE_COMPOSITING_MODE=1 WEBKIT_DISABLE_SANDBOX_THIS_IS_DANGEROUS=1 \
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
PYTHONPATH=/src/browser:/src/common timeout 100 python3 /src/common/tests/headless_phone_browser.py 2>/tmp/err.log; rc=\$?
grep -E \"Traceback|Error|CRITICAL\" -A8 /tmp/err.log | grep -v dbus | head -40
exit \$rc
"
'
