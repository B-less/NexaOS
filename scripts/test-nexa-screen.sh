#!/bin/sh
# nexa-screen: unit tests, then the real tool in a headless Sway with real
# NexaOS apps (tools/nexa-screen/tests/headless_screen.py). With the UGround
# model (2.3 GB) in MODELS, also clicks by sight through the real Nexa Mind.
# Screenshots: OUT_DIR.
# Usage: sh scripts/test-nexa-screen.sh [OUT_DIR]   (default dist/screen-test)
#   MODELS=/var/tmp/nexa-models   folder with UGround-V1-2B.Q4_K_M.gguf and
#                                 UGround-V1-2B.mmproj-fp16.gguf (optional)
set -eu
repo=$(cd "$(dirname "$0")/.." && pwd)
version=$(sed -n 's/^ALPINE_VERSION=//p' "$repo/build.conf")
out=${1:-$repo/dist/screen-test}
models=${MODELS:-/var/tmp/nexa-models}
mkdir -p "$out" "$repo/build/test" /var/tmp/nexa-cargo
docker run --rm -v "$repo:/src" -v /var/tmp/nexa-cargo:/root/.cargo/registry -e OWNER="$(id -u):$(id -g)" -w /src/tools "nexa-rust:${version%.*}" sh -c '
set -e
for p in nexa-screen nexa-mindd; do
    cargo test -q -p $p 2>&1 | grep -E "^test result: ok. [1-9]|FAILED|panicked" || { cargo test -q -p $p 2>&1 | tail -30; exit 1; }
done
target=$(rustc -vV | sed -n "s/^host: //p")
RUSTFLAGS="-C target-feature=+crt-static" cargo build --release -q -p nexa-screen -p nexa-mindd --target $target
install -m 0755 target/$target/release/nexa-screen target/$target/release/nexa-mindd /src/build/test/
chown -R "$OWNER" /src/tools/target /src/tools/Cargo.lock /src/build/test
'
# A pretend mouse (headless Sway has none), as in test-signals.sh.
if [ ! -x "$repo/build/test/nexa-vpointer" ] || [ "$repo/common/tests/c/vpointer.c" -nt "$repo/build/test/nexa-vpointer" ]; then
    docker run --rm -v "$repo:/src" -e OWNER="$(id -u):$(id -g)" "nexa-rust-apps:${version%.*}" sh -c '
set -e; mkdir -p /tmp/vp
wayland-scanner client-header /usr/share/wlr-protocols/unstable/wlr-virtual-pointer-unstable-v1.xml /tmp/vp/virtual-pointer.h
wayland-scanner private-code /usr/share/wlr-protocols/unstable/wlr-virtual-pointer-unstable-v1.xml /tmp/vp/virtual-pointer.c
cc -O2 -Wall -Wextra -Wno-unused-parameter -I/tmp/vp -o /src/build/test/nexa-vpointer /src/common/tests/c/vpointer.c /tmp/vp/virtual-pointer.c $(pkg-config --cflags --libs wayland-client)
chown "$OWNER" /src/build/test/nexa-vpointer'
fi
# nexa-presence (the border, label and Nexa's pointer): its unit tests, then built.
docker run --rm -v "$repo:/src" -e OWNER="$(id -u):$(id -g)" "nexa-rust-apps:${version%.*}" sh -c '
set -e
cd /src/tools-c/nexa-presence
make -s test | tail -1
make -s nexa-presence
install -m 0755 nexa-presence /src/build/test/nexa-presence
rm -f nexa-presence presence-test
chown "$OWNER" /src/build/test/nexa-presence'
# The app test image, plus what nexa-screen and Nexa Mind use at run time.
image=nexa-screentest:${version%.*}
# Rebuilt when it lacks GTK 4 (Settings is on it: gtk4compat).
if ! docker run --rm "$image" apk info -e gtk4.0 >/dev/null 2>&1; then
    printf 'FROM nexa-apptest:%s\nRUN apk add -q llama-server llama.cpp-cpu wtype gtk4.0\n' "${version%.*}" | docker build -q -t "$image" - >/dev/null
fi
# Nexa Mind accepts a model only with its .verified marker (the SHA-256 a
# finished download writes); the test checks the files and writes them.
state=$(mktemp -d)
if [ -s "$models/UGround-V1-2B.Q4_K_M.gguf" ] && [ -s "$models/UGround-V1-2B.mmproj-fp16.gguf" ]; then
    mkdir -p "$state/models"
    for f in UGround-V1-2B.Q4_K_M.gguf:7494030b5cc8456eb084b3568291a5b9f26c0aab352b95af162c1af0f840548f \
             UGround-V1-2B.mmproj-fp16.gguf:cfdd5c931514aaa19c155dd9c5c1f8355a313266dd57092e99a05670557b20e3; do
        name=${f%%:*}; want=${f#*:}
        [ "$(sha256sum "$models/$name" | cut -d' ' -f1)" = "$want" ] || { echo "FAIL: $models/$name has the wrong checksum"; exit 1; }
        ln "$models/$name" "$state/models/$name" 2>/dev/null || cp "$models/$name" "$state/models/$name"
        echo "$want" > "$state/models/$name.verified"
    done
fi
trap 'rm -rf "$state"' EXIT
docker run --rm --cap-add SYS_NICE -v "$repo:/src:ro" -v "$(cd "$out" && pwd):/out" -v "$state:/var/lib/nexa-mind" -e OUT=/out \
    "$image" sh -c '
export XDG_RUNTIME_DIR=/tmp/xdg WLR_BACKENDS=headless WLR_RENDERER=pixman WLR_LIBINPUT_NO_DEVICES=1 HOME=/root
mkdir -p $XDG_RUNTIME_DIR && chmod 700 $XDG_RUNTIME_DIR
DBUS_SESSION_BUS_ADDRESS=$(dbus-daemon --session --fork --print-address | head -1); export DBUS_SESSION_BUS_ADDRESS
printf "output * resolution 1280x800 bg #1a1f2e solid_color\n" > /tmp/sway.conf
sway -c /tmp/sway.conf >/tmp/sway.log 2>&1 &
for i in $(seq 50); do ls $XDG_RUNTIME_DIR/wayland-* >/dev/null 2>&1 && break; sleep 0.2; done
export SWAYSOCK=$(ls $XDG_RUNTIME_DIR/sway-ipc.* | head -1) WAYLAND_DISPLAY=$(basename $(ls $XDG_RUNTIME_DIR/wayland-* | grep -v lock | head -1))
until swaymsg -t get_outputs 2>/dev/null | grep -q "\"active\": true"; do sleep 0.2; done
# A keyboard for the seat, as every laptop has (wtype brings its own only
# while it types, and apps only take keyboard focus from a seat with one).
wtype -s 1800000 >/dev/null 2>&1 &
# nexa-screen starts nexa-presence from the PATH, as on NexaOS.
export PATH=/src/build/test:$PATH
export NEXA_MIND_STATE=/var/lib/nexa-mind NEXA_MIND_RUN=/run/nexa-mind NEXA_MIND_SOCKET=/run/nexa-mind/mind.sock
/src/build/test/nexa-mindd serve >/tmp/mindd.log 2>&1 &
for i in $(seq 50); do [ -S $NEXA_MIND_SOCKET ] && break; sleep 0.2; done
python3 /src/tools/nexa-screen/tests/headless_screen.py || { echo "--- Nexa Mind said:"; tail -5 /tmp/mindd.log; exit 1; }
'
