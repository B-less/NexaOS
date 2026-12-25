#!/bin/sh
# Stage the native (Rust) tools from build/native into the rootfs, plus the
# package trust store: /etc/nexa/keys holds the public keys of publishers
# whose .nexa packages install without a warning (assets/keys/*.pub; the
# matching secret keys never leave the publisher's machine).
set -eu
rootfs=${1:-rootfs}
base=${NEXAOS_BASE:-/home/nexa/NexaOS}
out=${NEXA_OUT:-build}  # scripts/arch.sh
for bin in "$base/$out"/native/*; do
    [ -f "$bin" ] || continue
    install -D -m 0755 "$bin" "$rootfs/usr/local/bin/$(basename "$bin")"
    echo "staged $(basename "$bin")"
done
# Shared libraries: the Hyprland plugin (tools-cpp/nexa-hypr), loaded by
# nexa-hypr-plugin once Hyprland is up.
for lib in "$base/$out"/native-lib/*.so; do
    [ -f "$lib" ] || continue
    install -D -m 0644 "$lib" "$rootfs/usr/local/lib/nexa/$(basename "$lib")"
    echo "staged $(basename "$lib")"
done
mkdir -p "$rootfs/etc/nexa/keys"
for key in "$base"/assets/keys/*.pub; do
    [ -f "$key" ] && install -m 0644 "$key" "$rootfs/etc/nexa/keys/$(basename "$key")"
done
chmod 0755 "$rootfs/etc/nexa/keys"
# NexaOS updates (tools/nexa-update, docs/UPDATES.md): which build this is,
# and the one key whose releases it will install. The release workflow writes
# both into build/update/; a key committed as assets/update-key.pub wins.
version=$(sed -n 's/^PROJECT_VERSION=//p' "$base/build.conf" | tr -d '"')
if [ -f "$base/build/update/build.json" ]; then
    install -D -m 0644 "$base/build/update/build.json" "$rootfs/etc/nexaos-build"
else
    mkdir -p "$rootfs/etc"
    printf '{"version": "%s", "build": 0}\n' "${version:-?}" > "$rootfs/etc/nexaos-build"
fi
pub=$base/assets/update-key.pub
[ -f "$pub" ] || pub=$base/build/update/update-key.pub
rm -f "$rootfs/usr/share/nexaos/update-keys/allowed_signers"
if [ -f "$pub" ]; then
    mkdir -p "$rootfs/usr/share/nexaos/update-keys"
    printf 'nexaos-update namespaces="nexaos-update" %s\n' "$(sed -n 1p "$pub" | cut -d' ' -f1,2)" \
        > "$rootfs/usr/share/nexaos/update-keys/allowed_signers"
    echo "staged the update key"
fi
