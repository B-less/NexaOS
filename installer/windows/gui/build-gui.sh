#!/bin/sh
# Build NexaOS-Installer.exe (GUI) from gui.c + the PowerShell writer, using
# MinGW-w64. Runs on Linux; produces a native 64-bit Windows GUI app that
# needs no .NET or other runtime on the user's PC.
#
# Usage: sh build-gui.sh [output.exe]
set -eu

dir=$(cd "$(dirname "$0")" && pwd)
ps1="$dir/../Write-NexaOS-USB.ps1"
out="${1:-$dir/NexaOS-Installer.exe}"

CC=${CC:-x86_64-w64-mingw32-gcc}
WINDRES=${WINDRES:-x86_64-w64-mingw32-windres}

command -v "$CC" >/dev/null 2>&1 || { echo "ERROR: $CC not found (apt-get install gcc-mingw-w64-x86-64)"; exit 1; }
command -v "$WINDRES" >/dev/null 2>&1 || { echo "ERROR: $WINDRES not found (apt-get install binutils-mingw-w64-x86-64)"; exit 1; }
[ -f "$ps1" ] || { echo "ERROR: cannot find $ps1"; exit 1; }

echo "[1/3] embedding $ps1"
python3 - "$ps1" > "$dir/script_data.h" <<'PY'
import sys
data = open(sys.argv[1], 'rb').read()
print('/* generated from Write-NexaOS-USB.ps1 - do not edit */')
print('static const unsigned char kScript[] = {')
line = []
for b in data:
    line.append(str(b))
    if len(line) == 20:
        print('  ' + ','.join(line) + ',')
        line = []
if line:
    print('  ' + ','.join(line))
print('};')
print('static const unsigned long kScriptLen = %d;' % len(data))
PY

echo "[2/3] compiling the manifest resource"
( cd "$dir" && "$WINDRES" -i gui.rc -o gui_res.o --input-format=rc --output-format=coff )

echo "[3/3] linking $out"
"$CC" -mwindows -O2 -s -o "$out" "$dir/gui.c" "$dir/gui_res.o" -I"$dir" \
    -lcomctl32 -lcomdlg32 -lshell32 -lole32 -lgdi32 -luser32 -lkernel32

echo "built: $out"
