#!/bin/sh
# Build NexaOS-Installer.exe (GUI) from gui.c with MinGW-w64. Runs on Linux;
# produces a native 64-bit Windows GUI app that needs no .NET, PowerShell
# or other runtime on the user's PC (disks are read and written with the
# Windows disk APIs directly).
#
# Usage: sh build-gui.sh [output.exe]
set -eu

dir=$(cd "$(dirname "$0")" && pwd)
out="${1:-$dir/NexaOS-Installer.exe}"

CC=${CC:-x86_64-w64-mingw32-gcc}
WINDRES=${WINDRES:-x86_64-w64-mingw32-windres}

command -v "$CC" >/dev/null 2>&1 || { echo "ERROR: $CC not found (apt-get install gcc-mingw-w64-x86-64)"; exit 1; }
command -v "$WINDRES" >/dev/null 2>&1 || { echo "ERROR: $WINDRES not found (apt-get install binutils-mingw-w64-x86-64)"; exit 1; }

echo "[1/2] compiling the manifest resource"
( cd "$dir" && "$WINDRES" -i gui.rc -o gui_res.o --input-format=rc --output-format=coff )

echo "[2/2] linking $out"
"$CC" -mwindows -O2 -s -Wall -Wextra -Wno-unused-parameter -Wno-cast-function-type \
    -o "$out" "$dir/gui.c" "$dir/gui_res.o" \
    -lbcrypt -lcomctl32 -lcomdlg32 -lgdi32 -luser32 -lkernel32 -ladvapi32

echo "built: $out"
