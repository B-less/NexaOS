#!/bin/sh
# Build NexaOS's native C tools (tools-c/*) -> build/native/, in the
# nexa-rust-apps image (Alpine, same libraries as the system image: GTK,
# gdk-pixbuf, GStreamer). Staged into the image with the Rust tools.
#   sh scripts/build-c-tools.sh
set -eu
repo=$(cd "$(dirname "$0")/.." && pwd)
. "$repo/scripts/arch.sh"  # NEXA_ARCH: images, out
image=nexa-rust-apps:$images
# Rebuilt when a needed package is missing (linux-pam-dev: nexa-locker;
# wlr-protocols: nexa-barhide's layer-shell surface; poppler-dev: nexa-pdfdoc;
# gtk-layer-shell-dev: nexa-orbit; curl-dev, openssl-dev: the Mail app;
# onnxruntime-dev: nexa-speak, Nexa's voice; gtksourceview4-dev: Code Studio,
# a NexaLang app that uses `editor`; webkit2gtk-4.1-dev, for PCs only: Card
# Studio, a NexaLang app that uses `web`).
web=
[ "$NEXA_ARCH" != x86_64 ] || web=webkit2gtk-4.1-dev
if ! docker run --rm -e WEB="$web" "$image" sh -c 'apk info -e linux-pam-dev && apk info -e wlr-protocols && apk info -e poppler-dev && apk info -e gtk-layer-shell-dev && apk info -e curl-dev && apk info -e openssl-dev && apk info -e onnxruntime-dev && apk info -e gtksourceview4-dev && { [ -z "$WEB" ] || apk info -e "$WEB"; }' >/dev/null 2>&1; then
    docker image inspect "nexa-rust:$images" >/dev/null 2>&1 || sh "$repo/scripts/build-native.sh" >/dev/null
    printf 'FROM nexa-rust:%s\nRUN apk add --no-cache gstreamer-dev gst-plugins-base-dev linux-pam-dev wlr-protocols poppler-dev gtk-layer-shell-dev curl-dev openssl-dev onnxruntime-dev gtksourceview4-dev %s\n' "$images" "$web" \
        | docker build -q -t "$image" - >/dev/null
fi
mkdir -p "$repo/$out/native"
docker run --rm -v "$repo:/src" -e OUT="/src/$out" -e OWNER="$(id -u):$(id -g)" "$image" sh -c '
set -e
for dir in /src/tools-c/*/; do
    name=$(basename "$dir")
    make -s -C "$dir" "$name"
    install -m 0755 "$dir/$name" "$OUT/native/$name"
    rm -f "$dir/$name"
    echo "built $name: $(stat -c %s $OUT/native/$name) bytes"
done
# Settings draws its style previews with the renderer'"'"'s own code.
make -s -C /src/tools-c/nexa-living nexa-living-preview
install -m 0755 /src/tools-c/nexa-living/nexa-living-preview $OUT/native/nexa-living-preview
rm -f /src/tools-c/nexa-living/nexa-living-preview
echo "built nexa-living-preview: $(stat -c %s $OUT/native/nexa-living-preview) bytes"
# Test helpers: build/test, never staged into the image.
mkdir -p $OUT/test /tmp/vp
wayland-scanner client-header /usr/share/wlr-protocols/unstable/wlr-virtual-pointer-unstable-v1.xml /tmp/vp/virtual-pointer.h
wayland-scanner private-code /usr/share/wlr-protocols/unstable/wlr-virtual-pointer-unstable-v1.xml /tmp/vp/virtual-pointer.c
cc -O2 -Wall -Wextra -Wno-unused-parameter -I/tmp/vp -o $OUT/test/nexa-vpointer /src/common/tests/c/vpointer.c /tmp/vp/virtual-pointer.c $(pkg-config --cflags --libs wayland-client)
echo "built nexa-vpointer (tests only): $(stat -c %s $OUT/test/nexa-vpointer) bytes"
chown -R "$OWNER" $OUT/native $OUT/test
'
