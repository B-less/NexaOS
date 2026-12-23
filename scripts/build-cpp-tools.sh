#!/bin/sh
# NexaOS's C++ parts: the Hyprland plugin (tools-cpp/nexa-hypr). Built in
# Alpine with hyprland-dev, the same Hyprland and compiler as the image
# (a plugin built against another Hyprland refuses to load). Unit tests
# first, then a link check: every symbol the plugin needs must be one the
# real Hyprland (or a library it loads) exports.
#   sh scripts/build-cpp-tools.sh     -> build/native-lib/nexa-hypr.so
set -eu
repo=$(cd "$(dirname "$0")/.." && pwd)
version=$(sed -n 's/^ALPINE_VERSION=//p' "$repo/build.conf")
image="nexa-cpp:${version%.*}"
if ! docker image inspect "$image" >/dev/null 2>&1; then
    printf 'FROM alpine:%s\nRUN apk add --no-cache hyprland hyprland-dev g++ make pkgconf\n' "${version%.*}" \
        | docker build -q -t "$image" - >/dev/null
fi
mkdir -p "$repo/build/native-lib"
docker run --rm -v "$repo:/src" -e OWNER="$(id -u):$(id -g)" "$image" sh -c '
set -e
cd /src/tools-cpp/nexa-hypr
make -s test | tail -1
make -s nexa-hypr.so
nm -D --undefined-only nexa-hypr.so | awk "\$1 == \"U\" {print \$2}" | sed "s/@.*//" | sort -u > /tmp/need
{ nm -D --defined-only /usr/bin/Hyprland
  for l in $(ldd /usr/bin/Hyprland 2>/dev/null | awk "/=>/{print \$3}"); do nm -D --defined-only "$l" 2>/dev/null; done
} | awk "{print \$3}" | sed "s/@.*//" | sort -u > /tmp/have
missing=$(comm -23 /tmp/need /tmp/have)
if [ -n "$missing" ]; then
    echo "nexa-hypr.so needs symbols this Hyprland does not export:" >&2
    echo "$missing" >&2
    exit 1
fi
nm -D --defined-only /usr/bin/Hyprland | grep -q CDesktopAnimationManager14animationPopin || { echo "Hyprland has no animationPopin to hook" >&2; exit 1; }
install -m 0644 nexa-hypr.so /src/build/native-lib/nexa-hypr.so
echo "built nexa-hypr.so: $(stat -c %s /src/build/native-lib/nexa-hypr.so) bytes, for Hyprland $(pkg-config --modversion hyprland)"
make -s clean
chown -R "$OWNER" /src/build/native-lib
'
