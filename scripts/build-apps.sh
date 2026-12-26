#!/bin/sh
# Build the NexaOS apps under apps/ into .nexa packages and the Nexa Store's
# built-in catalogue (build/store-repo, scripts/stage-store.sh).
#   sh scripts/build-apps.sh                    every app, for PCs (packages
#                                               also in apps/<id>/dist/)
#   NEXA_ARCH=aarch64 sh scripts/build-apps.sh  the ones that have a phone
#                                               layout (MOBILE_STORE_APPS in
#                                               build.conf), for phones
#
# Signed with the NexaOS release key when this machine has it
# (~/.config/nexaos-keys/nexaos-release.key, never in the repository). A
# machine without it, such as GitHub's, signs with a key made for this one
# build and thrown away with the container; its public half goes into the
# image (build/store-keys), so that the image trusts the apps that came with
# it, and only those.
set -eu
repo=$(cd "$(dirname "$0")/.." && pwd)
. "$repo/scripts/arch.sh"  # NEXA_ARCH: images, out
keys="$HOME/.config/nexaos-keys"
native=$repo/$out/native
# nexa-pack, and nexac for apps written in NexaLang (apps/*/src/main.nx)
{ [ -x "$native/nexa-pack" ] && [ -x "$native/nexac" ]; } || sh "$repo/scripts/build-native.sh" >/dev/null
# The Rust builder plus the headers apps commonly need beyond GTK, saved
# once (nexa-rust-apps) instead of downloaded on every build.
# (scripts/build-c-tools.sh makes the full one: with curl-dev and openssl-dev
# for Mail, gtksourceview4-dev for Code Studio, webkit for Card Studio)
apps_image=nexa-rust-apps:$images
apps=
needs="curl-dev openssl-dev"
if [ "$NEXA_ARCH" = x86_64 ]; then
    needs="$needs gtksourceview4-dev webkit2gtk-4.1-dev"
else
    apps=$(sed -n 's/^MOBILE_STORE_APPS=//p' "$repo/build.conf" | tr , ' ')
fi
if ! docker run --rm "$apps_image" sh -c "for p in $needs; do apk info -e \$p || exit 1; done" >/dev/null 2>&1; then
    sh "$repo/scripts/build-c-tools.sh" >/dev/null
fi
[ -d "$keys" ] || keys=$(mktemp -d)  # empty: no release key here
docker run --rm -v "$repo:/src" -v "$keys:/keys:ro" -e OWNER="$(id -u):$(id -g)" -e OUT="/src/$out" -e APPS="$apps" "$apps_image" sh -c '
set -e
export PATH=$OUT/native:$PATH  # nexac, for apps written in NexaLang
rm -rf "$OUT/store-repo" "$OUT/store-keys"
mkdir -p "$OUT/store-repo/packages" "$OUT/store-keys" /tmp/key
cp /src/assets/keys/*.pub "$OUT/store-keys/"
if [ -f /keys/nexaos-release.key ]; then
    key=/keys/nexaos-release.key
else
    kid=$(cd /tmp/key && nexa-pack keygen NexaOS | sed -n "s/^key id //p")
    key=/tmp/key/NexaOS.key
    cp /tmp/key/NexaOS.pub "$OUT/store-keys/$kid.pub"
    echo "no release key here: signed with a key for this build only ($kid)"
fi
root=/src
if [ -n "$APPS" ]; then  # away from the PC ones
    mkdir -p /tmp/r/nexalang && cp -r /src/apps /src/common /tmp/r/ && cp -r /src/nexalang/src /tmp/r/nexalang/
    root=/tmp/r
else
    for f in /src/apps/*/nexa.toml; do f=${f%/nexa.toml}; APPS="$APPS ${f##*/}"; done
fi
for app in $APPS; do
    dir=$root/apps/$app
    (cd "$dir" && rm -rf build dist && nexa-pack build --key "$key") > /tmp/log 2>&1 || { cat /tmp/log; echo "$app could not be built"; exit 1; }
    tail -1 /tmp/log
    [ $root != /src ] || chown -R "$OWNER" "$dir/build" "$dir/dist"
    cp "$dir"/dist/*.nexa "$OUT/store-repo/packages/"
done
# The Nexa Store'"'"'s built-in catalogue: these apps, signed like them
# (nexa-pack repo build); shipped in the image as /usr/share/nexa-store/repo.
nexa-pack repo build "$OUT/store-repo" --key "$key" --keys "$OUT/store-keys"
chown -R "$OWNER" "$OUT/store-repo" "$OUT/store-keys"
'
