#!/bin/sh
# Check the Hyprland session config with the real Hyprland (Alpine's, the
# version NexaOS ships): /etc/hypr/hyprland.conf as generate-configs.sh
# writes it, plus every file it sources as nexa-theme, Settings >
# Accessibility and Settings > Mouse & Touchpad write them, in each
# combination of glass, Reduce transparency and Reduce motion; and
# nexa-gpu.conf as nexa-desktop writes it for each kind of graphics card.
#
# Usage: sh scripts/test-hypr-config.sh        (needs Docker)
set -eu
repo=$(cd "$(dirname "$0")/.." && pwd)
version=$(sed -n 's/^ALPINE_VERSION=//p' "$repo/build.conf")
image=nexa-hypr:${version%.*}
if ! docker image inspect "$image" >/dev/null 2>&1; then
    printf 'FROM alpine:%s\nRUN apk add -q hyprland python3\n' "${version%.*}" | docker build -q -t "$image" - >/dev/null
fi
docker run --rm --user 1000:1000 -v "$repo:/src:ro" -e XDG_RUNTIME_DIR=/tmp "$image" sh -c '
set -eu
sed -n "/<< .HYPR_EOF./,/^HYPR_EOF/p" /src/scripts/generate-configs.sh | sed "1d;\$d" > /tmp/hyprland.conf
[ -s /tmp/hyprland.conf ] || { echo "FAIL: could not extract hyprland.conf"; exit 1; }
: > /tmp/gpu-full
for kind in simple nouveau; do
    mark=$(echo $kind | tr a-z A-Z)_EOF
    sed -n "/<< .$mark./,/^$mark/p" /src/scripts/generate-configs.sh | sed "1d;\$d" > /tmp/gpu-$kind
    [ -s /tmp/gpu-$kind ] || { echo "FAIL: could not extract nexa-gpu.conf ($kind)"; exit 1; }
done
fail=0
for glass in True False; do for solid in false true; do for still in false true; do
    export HOME=/tmp/home-$glass-$solid-$still
    mkdir -p $HOME/.config/nexa
    printf "{\"reduce_transparency\": %s, \"reduce_motion\": %s}\n" $solid $still > $HOME/.config/nexa/accessibility.json
    cd /src/common
    python3 -c "
from nexa_common import accessconf, inputconf, themes
themes.apply(\"horizon\", glass=$glass, reload=False)
p = accessconf.load()
import os
open(os.path.expanduser(\"~/.config/hypr/nexa-access.conf\"), \"w\").write(accessconf.hypr_conf(p))
open(os.path.expanduser(\"~/.config/hypr/nexa-input.conf\"), \"w\").write(inputconf.hypr_conf(inputconf.load()))
"
    for gpu in full simple nouveau; do
    cp /tmp/gpu-$gpu $HOME/.config/hypr/nexa-gpu.conf
    out=$(Hyprland --verify-config -c /tmp/hyprland.conf 2>&1 || true)
    if echo "$out" | grep -qi "config ok"; then
        echo "PASS glass=$glass reduce_transparency=$solid reduce_motion=$still graphics=$gpu"
    else
        echo "FAIL glass=$glass reduce_transparency=$solid reduce_motion=$still graphics=$gpu"
        echo "$out" | grep -iv "^\s*$" | tail -15
        fail=1
    fi
    done
done; done; done
exit $fail
'
