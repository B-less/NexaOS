#!/bin/sh
# Build NexaOS's native (Rust) tools as static binaries -> build/native/.
#   sh scripts/build-native.sh           release build of every tool
#   sh scripts/build-native.sh test      cargo test for the whole workspace
#   NEXA_ARCH=aarch64 sh scripts/...      the same for phones (build/aarch64/native)
#
# Fast on repeat: a builder image with Rust already installed (nexa-rust),
# one Cargo workspace (shared dependencies compile once) and a persistent
# target folder (tools/target), so only what changed recompiles.
set -eu
repo=$(cd "$(dirname "$0")/.." && pwd)
mode=${1:-build}
. "$repo/scripts/arch.sh"  # NEXA_ARCH: base, images, out
image=nexa-rust:$images
if ! docker image inspect "$image" >/dev/null 2>&1; then
    printf 'FROM %s\nRUN apk add -q cargo rust gcc musl-dev make pkgconf gtk+3.0-dev zip unzip\n' "$base" \
        | docker build -t "$image" -
fi
# PCs: tools/target, as always. Others keep theirs with their output.
targets=/src/tools/target
[ "$out" = build ] || targets=/src/$out/target
mkdir -p "$repo/$out/native" /var/tmp/nexa-cargo
docker run --rm -v "$repo:/src" -v /var/tmp/nexa-cargo:/root/.cargo/registry \
    -e MODE="$mode" -e OUT="/src/$out/native" -e CARGO_TARGET_DIR="$targets" -e OWNER="$(id -u):$(id -g)" -w /src/tools "$image" sh -c '
set -e
target=$(rustc -vV | sed -n "s/^host: //p")
if [ "$MODE" = test ]; then
    rc=0; cargo test --workspace -q >/tmp/test.log 2>&1 || rc=$?
    grep -E "^test result|FAILED|panicked|^error" /tmp/test.log || true
    [ $rc = 0 ] || { tail -40 /tmp/test.log; exit $rc; }
else
    # An explicit --target keeps the static flag off build-time macro crates.
    RUSTFLAGS="-C target-feature=+crt-static" cargo build --release --workspace -q --target "$target"
    # Each crate'"'"'s main binary, plus any extra ones (src/bin/*.rs, such as
    # nexa-signalctl beside nexa-signald).
    for main in */src/main.rs */src/bin/*.rs; do
        [ -e "$main" ] || continue
        case $main in */src/bin/*) name=$(basename "$main" .rs) ;; *) name=${main%%/*} ;; esac
        install -m 0755 "$CARGO_TARGET_DIR/$target/release/$name" "$OUT/$name"
        echo "built $name: $(stat -c %s "$OUT/$name") bytes"
    done
    # nexac, the NexaLang compiler (its own Cargo project, no dependencies):
    # nexa-pack builds apps written in NexaLang with it (scripts/build-apps.sh)
    RUSTFLAGS="-C target-feature=+crt-static" cargo build --release -q --manifest-path /src/nexalang/Cargo.toml \
        --target "$target" --target-dir "$CARGO_TARGET_DIR/nexalang"
    install -m 0755 "$CARGO_TARGET_DIR/nexalang/$target/release/nexac" "$OUT/nexac"
    echo "built nexac: $(stat -c %s "$OUT/nexac") bytes"
fi
chown -R "$OWNER" "$CARGO_TARGET_DIR" /src/tools/Cargo.lock "$OUT" 2>/dev/null || true
'
