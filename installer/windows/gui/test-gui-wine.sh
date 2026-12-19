#!/bin/sh
# Test NexaOS-Installer.exe under Wine against a file-backed test disk:
# the good path must write an exact copy and verify it; bad inputs (wrong
# checksum, target too small, compressed .xz, not an ISO) must be refused
# without writing anything. Also saves a screenshot of the window.
#
# Needs: wine (64-bit), Xvfb, imagemagick (import), python3, xz.
# Usage: sh test-gui-wine.sh path/to/NexaOS-Installer.exe [screenshot.png]
set -eu

exe=$(cd "$(dirname "$1")" && pwd)/$(basename "$1")
shot=${2:-}
work=$(mktemp -d)
trap 'kill $xvfb 2>/dev/null || true; WINEPREFIX=$work/prefix wineserver -k 2>/dev/null || true; rm -rf "$work"' EXIT

wine=$(command -v wine64 || echo /usr/lib/wine/wine64)
[ -x "$wine" ] || wine=wine
export WINEPREFIX="$work/prefix" WINEDEBUG=-all WINEARCH=win64
# Wine needs a private runtime dir; without one some builds abort at start.
mkdir -m 700 "$work/run"; export XDG_RUNTIME_DIR="$work/run"
Xvfb :91 -screen 0 1024x768x24 >/dev/null 2>&1 & xvfb=$!
export DISPLAY=:91
sleep 2
timeout 300 "$wine" wineboot -i >/dev/null 2>&1 || true
wineserver -w 2>/dev/null || true   # let first-run setup finish

cd "$work"
python3 - <<'PY'
import os
os.makedirs('good'); os.makedirs('bad'); os.makedirs('xz'); os.makedirs('notiso')
data = os.urandom(32768) + b'\x01CD001\x01\x00' + os.urandom(120*1024*1024 + 12345 - 32776)
for d in ('good', 'bad'):
    open(d + '/NexaOS-test.iso', 'wb').write(data)
open('notiso/NexaOS-test.iso', 'wb').write(os.urandom(130*1024*1024))
PY
(cd good && sha256sum NexaOS-test.iso > SHA256SUMS)
printf '%064d  NexaOS-test.iso\n' 0 > bad/SHA256SUMS
head -c 150M /dev/urandom | xz -0 > xz/NexaOS-test.iso

wp() { printf 'Z:%s' "$(printf '%s' "$1" | tr / '\\')"; }   # printf: sh's echo eats \t
run() {   # iso target -> exit code
    rm -f "$work/log.txt"
    NEXA_TEST_ISO="$(wp "$work/$1")" NEXA_TEST_TARGET="$(wp "$work/$2")" NEXA_TEST_AUTOWRITE=1 \
        NEXA_TEST_LOG="$(wp "$work/log.txt")" timeout 300 "$wine" "$exe" >>"$work/wine.err" 2>&1 && echo 0 || echo $?
}
untouched() { [ -z "$(tr -d '\0' < "$1" | head -c1)" ]; }
fail=0
check() {
    if [ "$2" = ok ]; then echo "ok   - $1"; else echo "FAIL - $1"; fail=1
        if [ -f "$work/log.txt" ]; then sed "s/^/    | /" "$work/log.txt"; fi; fi; }
fresh() { rm -f "$1"; truncate -s "$2" "$1"; }

fresh t.img 200M; r=$(run good/NexaOS-test.iso t.img)
[ "$r" = 0 ] && cmp -s -n "$(stat -c%s good/NexaOS-test.iso)" good/NexaOS-test.iso t.img && v=ok || v=bad
check "writes and verifies an exact copy (exit $r)" $v

fresh t.img 200M; r=$(run bad/NexaOS-test.iso t.img)
[ "$r" = 1 ] && untouched t.img && v=ok || v=bad; check "refuses a checksum mismatch (exit $r)" $v

fresh s.img 50M; r=$(run good/NexaOS-test.iso s.img)
[ "$r" = 1 ] && untouched s.img && v=ok || v=bad; check "refuses a disk that is too small (exit $r)" $v

fresh t.img 200M; r=$(run xz/NexaOS-test.iso t.img)
[ "$r" = 1 ] && untouched t.img && v=ok || v=bad; check "refuses a compressed .xz (exit $r)" $v

r=$(run notiso/NexaOS-test.iso t.img)
[ "$r" = 1 ] && untouched t.img && v=ok || v=bad; check "refuses a file that is not an ISO (exit $r)" $v

if [ -n "$shot" ]; then
    NEXA_TEST_ISO="$(wp "$work/good/NexaOS-test.iso")" NEXA_TEST_TARGET="$(wp "$work/t.img")" "$wine" "$exe" >/dev/null 2>&1 &
    sleep 8; import -window root "$shot" || true; kill $! 2>/dev/null || true
    echo "screenshot: $shot"
fi

[ $fail = 0 ] || { echo "--- wine stderr:"; tail -20 "$work/wine.err" 2>/dev/null; }
[ $fail = 0 ] && echo "all GUI tests passed" || { echo "GUI tests FAILED"; exit 1; }
