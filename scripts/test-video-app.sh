#!/bin/sh
# Video Player (apps/video-player, C) on a phone: headless Sway, nexa-hive and
# a test video, moved with a finger. (Its window on a PC: test-titlebar.sh,
# test-theme-live.sh.) Screenshots: OUT_DIR.
# Usage: sh scripts/test-video-app.sh [OUT_DIR]   (default dist/video-test)
set -eu
repo=$(cd "$(dirname "$0")/.." && pwd)
version=$(sed -n 's/^ALPINE_VERSION=//p' "$repo/build.conf")
out=${1:-$repo/dist/video-test}
mkdir -p "$out" "$repo/build/test"
out=$(cd "$out" && pwd)
[ -x "$repo/build/test/nexa-hive" ] || { echo "build/test/nexa-hive is missing: sh scripts/test-hive.sh"; exit 1; }
image=nexa-videotest:${version%.*}
docker image inspect "$image" >/dev/null 2>&1 || printf 'FROM nexa-apptest:%s\nRUN apk add --no-cache gstreamer gstreamer-tools gst-plugins-base gst-plugins-good gst-libav wtype wvkbd\n' "${version%.*}" |
    docker build -q -t "$image" - >/dev/null
docker run --rm -v "$repo:/src:ro" -v "$repo/build/test:/o" -e OWNER="$(id -u):$(id -g)" "nexa-rust-apps:${version%.*}" sh -c '
cp -r /src/apps /tmp/a && mkdir -p /tmp/nexalang && cp -r /src/nexalang/src /tmp/nexalang/ && cp -r /src/common /src/tools-c /tmp/ 2>/dev/null
cd /tmp && mv a apps && cd apps/video-player && rm -rf build && make -s build/video-player && install -m 755 build/video-player /o/video-player && chown "$OWNER" /o/video-player'
docker run --rm --cap-add SYS_NICE -v "$repo:/src:ro" -v "$out:/out" -e OUT=/out "$image" sh -c '
set -e
export XDG_RUNTIME_DIR=/tmp/xdg WLR_BACKENDS=headless WLR_RENDERER=pixman WLR_LIBINPUT_NO_DEVICES=1 HOME=/root PATH=/tmp/bin:$PATH
mkdir -p $XDG_RUNTIME_DIR /tmp/bin /tmp/reg $HOME/Videos && chmod 700 $XDG_RUNTIME_DIR
cp /src/build/test/video-player /tmp/bin/
export NEXA_RUN_REGISTRY=/tmp/reg  # nexa-hive: it is an app from the Store
echo "{\"id\": \"video-player\"}" > /tmp/reg/video-player.json
for n in "Beach in the morning" "Kofi and the kite" "A very long name for a video that somebody filmed on the way home"; do
    gst-launch-1.0 -q videotestsrc pattern=ball num-buffers=600 ! video/x-raw,width=320,height=180,framerate=20/1 ! jpegenc ! avimux ! filesink location="$HOME/Videos/$n.avi" &
done; wait
. /src/scripts/phone-screen.sh
sway -c /tmp/sway.conf >/tmp/sway.log 2>&1 &
for i in $(seq 50); do ls $XDG_RUNTIME_DIR/wayland-* >/dev/null 2>&1 && break; sleep 0.2; done
export WAYLAND_DISPLAY=$(basename $(ls $XDG_RUNTIME_DIR/wayland-* | grep -v lock | head -1)) SWAYSOCK=$(ls $XDG_RUNTIME_DIR/sway-ipc.* | head -1)
exec dbus-run-session -- python3 /src/apps/video-player/tests/phone.py'
