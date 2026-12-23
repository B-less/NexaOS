#!/bin/sh
# NexaOS's C++ parts: the Hyprland plugins (tools-cpp/nexa-hypr):
# nexa-hypr.so (windows open from and go back to Orbit) and nexa-lens.so
# (glass that bends at its edges). Built in Alpine with hyprland-dev, the
# same Hyprland and compiler as the image (a plugin built against another
# Hyprland refuses to load). Unit tests first; the lens's shader is run in
# Mesa's software OpenGL ES and its pixels checked; then a link check:
# every symbol a plugin needs must be one the real Hyprland (or a library
# it loads) exports.
#   sh scripts/build-cpp-tools.sh     -> build/native-lib/nexa-{hypr,lens}.so
set -eu
repo=$(cd "$(dirname "$0")/.." && pwd)
version=$(sed -n 's/^ALPINE_VERSION=//p' "$repo/build.conf")
image="nexa-cpp:${version%.*}"
if ! docker run --rm "$image" sh -c 'pkg-config --exists egl glesv2 hyprland' >/dev/null 2>&1; then
    printf 'FROM alpine:%s\nRUN apk add --no-cache hyprland hyprland-dev g++ make pkgconf mesa-dev mesa-egl mesa-gles mesa-dri-gallium\n' "${version%.*}" \
        | docker build -q -t "$image" - >/dev/null
fi
mkdir -p "$repo/build/native-lib"
docker run --rm -v "$repo:/src" -e OWNER="$(id -u):$(id -g)" "$image" sh -c '
set -e
cd /src/tools-cpp/nexa-hypr
make -s test | tail -1
g++ -std=c++2b -O1 -Wall -Wextra -o /tmp/lens-render-test lens-render-test.cpp $(pkg-config --cflags --libs egl glesv2)
/tmp/lens-render-test > /tmp/lens.out || { cat /tmp/lens.out >&2; exit 1; }
grep -E "^INFO|failure" /tmp/lens.out
make -s nexa-hypr.so nexa-lens.so
{ nm -D --defined-only /usr/bin/Hyprland
  for l in $(ldd /usr/bin/Hyprland 2>/dev/null | awk "/=>/{print \$3}"); do nm -D --defined-only "$l" 2>/dev/null; done
} | awk "{print \$3}" | sed "s/@.*//" | sort -u > /tmp/have
for so in nexa-hypr.so nexa-lens.so; do
    nm -D --undefined-only $so | awk "\$1 == \"U\" {print \$2}" | sed "s/@.*//" | sort -u > /tmp/need
    missing=$(comm -23 /tmp/need /tmp/have)
    if [ -n "$missing" ]; then
        echo "$so needs symbols this Hyprland does not export:" >&2
        echo "$missing" >&2
        exit 1
    fi
done
for f in CDesktopAnimationManager14animationPopin CKeybindManager27moveActiveToWorkspaceSilent \
         CHyprOpenGLImpl29renderTextureWithBlurInternal CHyprOpenGLImpl21renderTextureInternal; do
    nm -D --defined-only /usr/bin/Hyprland | grep -q "$f" || { echo "Hyprland has no $f to hook" >&2; exit 1; }
done
for so in nexa-hypr.so nexa-lens.so; do
    install -m 0644 $so /src/build/native-lib/$so
    echo "built $so: $(stat -c %s /src/build/native-lib/$so) bytes, for Hyprland $(pkg-config --modversion hyprland)"
done
make -s clean
chown -R "$OWNER" /src/build/native-lib
'
