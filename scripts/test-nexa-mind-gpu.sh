#!/bin/sh
# End-to-end test of Nexa Mind on the GPU (llama.cpp's Vulkan back-end),
# in a clean Alpine container with no graphics card:
#   1. a real Vulkan load: Mesa's software Vulkan driver (lavapipe) stands in
#      for a GPU (normally skipped, so the test lets it count), and the model
#      must be offloaded to it and answer;
#   2. a GPU that fails: a made-up device makes llama-server fail, and
#      nexa-mindd must fall back to the CPU, still answer, and remember it;
#   3. NEXA_MIND_GPU=off: the CPU only, never asking for a GPU.
#
# Needs the model in /var/tmp/nexa-models (see docs/NEXA_MIND.md).
# Usage: sh scripts/test-nexa-mind-gpu.sh
set -eu
repo=$(cd "$(dirname "$0")/.." && pwd)
model=/var/tmp/nexa-models/qwen2.5-1.5b-instruct-q4_k_m.gguf
[ -s "$model" ] || { echo "missing $model"; exit 1; }
sh "$repo/scripts/build-native.sh" >/dev/null
image=nexa-mindgpu:3.24
if ! docker image inspect "$image" >/dev/null 2>&1; then
    printf 'FROM alpine:3.24\nRUN apk add -q llama-server llama.cpp-cpu llama.cpp-vulkan vulkan-loader mesa-vulkan-swrast curl python3\n' \
        | docker build -q -t "$image" - >/dev/null
fi
docker run --rm -v "$repo:/src:ro" -v /var/tmp/nexa-models:/models:ro "$image" sh -c '
set -e
M=/src/build/native/nexa-mindd
want=6a1a2eb6d15622bf3c96857206351ba97e1af16c30d7a74ee38970e434e9407e
st() { $M status | python3 -c "import json,sys; s=json.load(sys.stdin); print(eval(sys.argv[1]))" "$1"; }

# Starts the service with a fresh state folder; $1 names the run.
start() {
    pkill -f "nexa-mindd serve" 2>/dev/null || true; pkill -f llama-server 2>/dev/null || true; sleep 0.5
    export NEXA_MIND_STATE=/var/lib/nexa-mind-$1 NEXA_MIND_RUN=/run/nexa-mind NEXA_MIND_SOCKET=/run/nexa-mind/mind.sock
    mkdir -p $NEXA_MIND_STATE/models
    cp /models/qwen2.5-1.5b-instruct-q4_k_m.gguf $NEXA_MIND_STATE/models/
    echo "$want" > $NEXA_MIND_STATE/models/qwen2.5-1.5b-instruct-q4_k_m.gguf.verified
    rm -f $NEXA_MIND_SOCKET
    $M serve > /tmp/mindd-$1.log 2>&1 &
    for i in $(seq 50); do [ -S $NEXA_MIND_SOCKET ] && break; sleep 0.2; done
    for i in $(seq 150); do grep -q "GPU\|using the CPU" /tmp/mindd-$1.log && break; sleep 0.2; done
    grep "GPU\|CPU" /tmp/mindd-$1.log | sed "s/^/   service: /"
}
ask() {
    t=$(date +%s)
    a=$($M ask "What is the capital of Ghana? Answer with just the city name.")
    echo "   answer: $a  ($(( $(date +%s) - t )) s including loading the model)"
    echo "$a" | grep -qi accra || { echo "FAIL: unexpected answer"; tail -30 $NEXA_MIND_STATE/llama-server.log; exit 1; }
}

echo "=== 1. the model on a Vulkan device"
export NEXA_MIND_GPU_ALLOW_SOFTWARE=1 GGML_VK_VISIBLE_DEVICES=0
start vulkan
[ "$(st "len(s[\"gpu\"][\"devices\"])")" -ge 1 ] || { echo "FAIL: no Vulkan device found"; cat /tmp/mindd-vulkan.log; exit 1; }
ask
on=$(st "s[\"running_on\"]")
echo "   running on: $on"
[ "$on" != "[]" ] || { echo "FAIL: not running on the GPU"; exit 1; }
# llama.cpp only logs the offload at a high log level, so check what the
# running model server was told (a manual run with -lv 4 shows
# "offloaded 29/29 layers to GPU" for these arguments).
args=$(tr "\\0" " " < /proc/$(pgrep -f "llama-server --model" | head -1)/cmdline)
echo "   model server: ...$(echo "$args" | grep -o -- "--device [^ ]* --gpu-layers [^ ]*")"
echo "$args" | grep -q -- "--device Vulkan0 --gpu-layers auto" || { echo "FAIL: model server not on the GPU: $args"; exit 1; }
echo "ok  model ran on the Vulkan device"

echo "=== 2. a GPU that fails to load the model"
unset GGML_VK_VISIBLE_DEVICES
export NEXA_MIND_GPU_FAKE_LIST="Available devices:\n  Vulkan9: Broken Test GPU (4096 MiB, 4096 MiB free)"
start broken
ask
on=$(st "s[\"running_on\"]")
echo "   running on: $on"
[ "$on" = "[]" ] || { echo "FAIL: should have fallen back to the CPU"; exit 1; }
[ -s $NEXA_MIND_STATE/gpu-failed ] || { echo "FAIL: the failure was not remembered"; exit 1; }
echo "   remembered: $(st "s[\"gpu\"][\"failed\"]")"
echo "ok  fell back to the CPU and remembered why"
echo "--- after a restart, the broken GPU is not tried again"
pkill -f "nexa-mindd serve"; pkill -f llama-server || true; sleep 0.5; rm -f $NEXA_MIND_SOCKET
$M serve > /tmp/mindd-broken2.log 2>&1 &
for i in $(seq 50); do [ -S $NEXA_MIND_SOCKET ] && break; sleep 0.2; done
sleep 1
[ "$(st "s[\"gpu\"][\"using\"]")" = "cpu" ] || { echo "FAIL: would try the broken GPU again: $(st "s[\"gpu\"]")"; exit 1; }
echo "ok  uses the CPU straight away"

echo "=== 3. NEXA_MIND_GPU=off"
unset NEXA_MIND_GPU_FAKE_LIST
export NEXA_MIND_GPU=off GGML_VK_VISIBLE_DEVICES=0
start off
[ "$(st "s[\"gpu\"][\"enabled\"]")" = "False" ] || { echo "FAIL: GPU should be off"; exit 1; }
ask
echo "   running on: $(st "s[\"running_on\"]")"
args=$(tr "\\0" " " < /proc/$(pgrep -f "llama-server --model" | head -1)/cmdline)
echo "$args" | grep -q -- "--device none --gpu-layers 0" || { echo "FAIL: model server not CPU-only: $args"; exit 1; }
echo "ok  CPU only"
pkill -f "nexa-mindd serve" || true
echo PASS
'
