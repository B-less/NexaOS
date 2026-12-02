#!/bin/sh
# nexa-desktop's choice of renderer for Sway: the GPU (gles2) on a real GPU
# driver, the CPU (pixman) otherwise, and pixman, remembered for this machine,
# when Sway can't start on the GPU. First with the real Sway (the container
# has no GPU render node, so gles2 fails as on a machine whose GPU stack is
# broken), then the other cases with a stand-in sway that records the
# renderer it was given. Screenshot of the fallback: OUT_DIR.
# Usage: sh scripts/test-sway-renderer.sh [OUT_DIR]   (default dist/sway-test)
set -eu
repo=$(cd "$(dirname "$0")/.." && pwd)
version=$(sed -n 's/^ALPINE_VERSION=//p' "$repo/build.conf")
out=${1:-$repo/dist/sway-test}
mkdir -p "$out" "$repo/build/test"
# nexa-desktop as the image gets it (scripts/generate-configs.sh)
awk '/cat > "\$MNT_DIR\/usr\/local\/bin\/nexa-desktop" << .DESKTOP_SESSION_EOF./{f=1;next} /^DESKTOP_SESSION_EOF/{f=0} f' \
    "$repo/scripts/generate-configs.sh" > "$repo/build/test/nexa-desktop"
image=nexa-apptest:${version%.*}
docker image inspect "$image" >/dev/null 2>&1 || { echo "needs $image: run scripts/test-app-headless.sh once" >&2; exit 1; }
docker run --rm --cap-add SYS_NICE -v "$repo:/src:ro" -v "$(cd "$out" && pwd):/out" "$image" sh -c '
set -u
fail=0
check() { if [ "$1" = 0 ]; then echo "PASS $2"; else echo "FAIL $2"; fail=1; fi; }
is() { [ "$1" = "$2" ] && echo 0 || echo 1; }
export XDG_RUNTIME_DIR=/tmp/xdg WLR_BACKENDS=headless WLR_LIBINPUT_NO_DEVICES=1 HOME=/tmp/home
mkdir -p $XDG_RUNTIME_DIR /tmp/home/.config/nexa /etc/sway /tmp/fake/card0/device /tmp/drv/i915 /tmp/drv/virtio_gpu && chmod 700 $XDG_RUNTIME_DIR
ln -sf /tmp/drv/i915 /tmp/fake/card0/device/driver
echo sway > /tmp/home/.config/nexa/session
printf '"'"'output * bg #3070c0 solid_color\nexec sh -c "echo \\$WLR_RENDERER >> /tmp/renderers; sleep 1; grim /tmp/shot-\\$WLR_RENDERER.png; swaymsg exit"\n'"'"' > /etc/sway/config
sed -e '"'"'s#/sys/class/drm/#/tmp/fake/#g'"'"' -e '"'"'s#^nexa-theme apply.*#:#'"'"' /src/build/test/nexa-desktop > /tmp/nexa-desktop
run() { rm -f /tmp/renderers /tmp/tries; timeout 60 sh /tmp/nexa-desktop 2>/tmp/err; echo $? > /tmp/status; }

# Real Sway. No render node here, so the GPU (gles2) can'"'"'t work: like a
# machine whose GPU stack is broken.
run
grep -i "renderer\|EGL\|GPU" /tmp/err | head -4 | sed '"'"'s/^/  sway: /'"'"'
check "$(is "$(cat /tmp/renderers 2>/dev/null)" pixman)" "real Sway, GPU unusable: falls back to the CPU (pixman)"
check "$( [ -s /tmp/shot-pixman.png ] && echo 0 || echo 1)" "and draws the desktop"
check "$( [ -s /tmp/home/.cache/nexa/sway-gpu-failed ] && echo 0 || echo 1)" "this machine is remembered [$(tr '"'"'\n'"'"' '"'"' '"'"' < /tmp/home/.cache/nexa/sway-gpu-failed)]"
check "$(is "$(cat /tmp/status)" 0)" "the session ends normally"
cp /tmp/shot-pixman.png /out/sway-fallback.png 2>/dev/null
start=$(date +%s); run
check "$(is "$(cat /tmp/renderers)" pixman)" "next login: pixman straight away"
check "$( ! grep -q GPU /tmp/err && echo 0 || echo 1)" "without trying the GPU again"

# A stand-in sway for the rest: records the renderer, then ends as $SWAY_ENDS says.
mkdir -p /tmp/bin
printf '"'"'#!/bin/sh\necho "${WLR_RENDERER:-unset}" >> /tmp/tries\n[ "${WLR_RENDERER:-}" = gles2 ] && [ -n "${GL_BROKEN:-}" ] && exit 1\n[ -n "${RUN_S:-}" ] && sleep "$RUN_S"\nexit ${SWAY_ENDS:-0}\n'"'"' > /tmp/bin/sway
chmod +x /tmp/bin/sway
export PATH=/tmp/bin:$PATH
rm -rf /tmp/home/.cache/nexa
run
check "$(is "$(tr '"'"'\n'"'"' '"'"' '"'"' < /tmp/tries)" "gles2 ")" "a GPU driver and working GL: Sway runs on the GPU (gles2)"
check "$( [ ! -e /tmp/home/.cache/nexa/sway-gpu-failed ] && echo 0 || echo 1)" "nothing remembered"
GL_BROKEN=1 run
check "$(is "$(tr '"'"'\n'"'"' '"'"' '"'"' < /tmp/tries)" "gles2 pixman ")" "GL broken: gles2, then pixman"
run
check "$(is "$(tr '"'"'\n'"'"' '"'"' '"'"' < /tmp/tries)" "pixman ")" "remembered at the next login"
echo "i915 6.0.0-old" > /tmp/home/.cache/nexa/sway-gpu-failed
run
check "$(is "$(tr '"'"'\n'"'"' '"'"' '"'"' < /tmp/tries)" "gles2 ")" "after a kernel or driver change it tries the GPU again"
rm -rf /tmp/home/.cache/nexa
SWAY_ENDS=3 RUN_S=21 run
check "$(is "$(tr '"'"'\n'"'"' '"'"' '"'"' < /tmp/tries) $(cat /tmp/status)" "gles2  3")" "a crash after the desktop was up isn'"'"'t blamed on the GPU (no second Sway)"
check "$( [ ! -e /tmp/home/.cache/nexa/sway-gpu-failed ] && echo 0 || echo 1)" "and nothing is remembered" 
WLR_RENDERER=vulkan run
check "$(is "$(tr '"'"'\n'"'"' '"'"' '"'"' < /tmp/tries)" "vulkan ")" "WLR_RENDERER set by the user wins"
ln -sfn /tmp/drv/virtio_gpu /tmp/fake/card0/device/driver
run
check "$(is "$(tr '"'"'\n'"'"' '"'"' '"'"' < /tmp/tries)" "pixman ")" "a virtual GPU (virtio_gpu): pixman, as before"
exit $fail
'
