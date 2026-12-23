#!/bin/sh
# Hexa 2 phase 3: is GTK 4 slower than GTK 3 on a machine without a GPU?
# The same Settings-like window (common/tests/bench_gtk.py) in GTK 3 and in
# GTK 4 (its default renderer, and its plain-CPU "cairo" renderer), in a
# headless Sway drawing on the CPU (pixman), limited to CPUS cores (2, like
# a small tablet in QEMU). RUNS times each; prints a table and writes
# dist/bench-gtk4.json.
#   sh scripts/bench-gtk4.sh
set -eu
repo=$(cd "$(dirname "$0")/.." && pwd)
version=$(sed -n 's/^ALPINE_VERSION=//p' "$repo/build.conf")
base=nexa-apptest:${version%.*}
image=nexa-gtk4bench:${version%.*}
docker image inspect "$base" >/dev/null 2>&1 || { echo "build $base first (scripts/test-app-headless.sh)" >&2; exit 1; }
docker image inspect "$image" >/dev/null 2>&1 || printf 'FROM %s\nRUN apk add -q gtk4.0 mesa-dri-gallium mesa-egl\n' "$base" | docker build -q -t "$image" - >/dev/null
mkdir -p "$repo/dist"
docker run --rm --cap-add SYS_NICE --cpus "${CPUS:-2}" -v "$repo:/src:ro" -v "$repo/dist:/out" -e RUNS="${RUNS:-3}" "$image" sh -c '
set -e
export XDG_RUNTIME_DIR=/tmp/xdg WLR_BACKENDS=headless WLR_RENDERER=pixman WLR_LIBINPUT_NO_DEVICES=1 HOME=/root
mkdir -p $XDG_RUNTIME_DIR && chmod 700 $XDG_RUNTIME_DIR
printf "output * resolution 1280x800 bg #1a1f2e solid_color\ndefault_border none\n" > /tmp/sway.conf
sway -c /tmp/sway.conf >/tmp/sway.log 2>&1 &
for i in $(seq 50); do ls $XDG_RUNTIME_DIR/wayland-* >/dev/null 2>&1 && break; sleep 0.2; done
export WAYLAND_DISPLAY=$(basename $(ls $XDG_RUNTIME_DIR/wayland-* | grep -v lock | head -1))
python3 /src/common/tests/bench_gtk.py 3 /tmp/warm.json >/dev/null 2>&1 || true   # fonts, caches
python3 /src/common/tests/bench_gtk.py 4 /tmp/warm.json >/dev/null 2>&1 || true
echo "[" > /tmp/all.json
first=1
for r in $(seq $RUNS); do
  for case in "3 -" "4 default" "4 cairo"; do
    set -- $case
    rm -f /tmp/r.json
    if [ "$2" = cairo ]; then GSK_RENDERER=cairo python3 /src/common/tests/bench_gtk.py $1 /tmp/r.json >/tmp/app.log 2>&1 || true
    else python3 /src/common/tests/bench_gtk.py $1 /tmp/r.json >/tmp/app.log 2>&1 || true; fi
    [ -s /tmp/r.json ] || { echo "no result for $case:"; tail -5 /tmp/app.log; continue; }
    [ $first = 1 ] || echo "," >> /tmp/all.json; first=0
    python3 -c "import json,sys; d=json.load(open(\"/tmp/r.json\")); d[\"renderer\"]=sys.argv[1]; print(json.dumps(d))" "$2" >> /tmp/all.json
  done
done
echo "]" >> /tmp/all.json
cp /tmp/all.json /out/bench-gtk4.json; chmod 666 /out/bench-gtk4.json
grep -iE "renderer|gsk|egl|vulkan" /tmp/app.log | head -3 || true
'
python3 - "$repo/dist/bench-gtk4.json" <<'PY'
import json, statistics, sys
rows = json.load(open(sys.argv[1]))
groups = {}
for r in rows:
    groups.setdefault((r["gtk"], r["renderer"], r["gtk_version"]), []).append(r)
print(f"{'toolkit':32} {'start ms':>9} {'memory MB':>10} {'slide med/p95/max ms':>22} {'slow':>5} {'CPU/frame':>9} {'scroll med/p95/max ms':>22} {'slow':>5} {'CPU/frame':>9}")
for (g, ren, v), rs in groups.items():
    m = lambda f: statistics.median(f(r) for r in rs)
    used = rs[0].get("renderer_used", "").replace("Renderer", "").replace("Gsk", "")
    name = f"GTK {v}" + ("" if ren == "-" else f" ({ren}: {used})")
    print(f"{name:32} {m(lambda r: r['start_ms']):9.0f} {m(lambda r: r['memory_mb']):10.1f} "
          f"{m(lambda r: r['pages']['median_ms']):6.1f}/{m(lambda r: r['pages']['p95_ms']):5.1f}/{m(lambda r: r['pages']['max_ms']):6.1f}   {m(lambda r: r['pages']['slow']):5.0f} {m(lambda r: r['pages']['cpu_ms_per_frame']):7.1f}ms "
          f"{m(lambda r: r['scroll']['median_ms']):6.1f}/{m(lambda r: r['scroll']['p95_ms']):5.1f}/{m(lambda r: r['scroll']['max_ms']):6.1f}   {m(lambda r: r['scroll']['slow']):5.0f} {m(lambda r: r['scroll']['cpu_ms_per_frame']):7.1f}ms")
PY
