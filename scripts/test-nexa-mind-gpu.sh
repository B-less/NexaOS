#!/bin/sh
# End-to-end test of Nexa Mind on the GPU (llama.cpp's Vulkan back-end),
# in a clean Alpine container with no graphics card:
#   1. a real Vulkan load: Mesa's software Vulkan driver (lavapipe) stands in
#      for a GPU (normally skipped, so the test lets it count), and the model
#      must be offloaded to it and answer;
#   2. a GPU that fails: a made-up device makes llama-server fail, and
#      nexa-mindd must fall back to the CPU, still answer, and remember it;
#   3. NEXA_MIND_GPU=off: the CPU only, never asking for a GPU.
# Speech recognition (whisper) follows the chat model: on the Vulkan device
# in 1 (a sentence spoken by espeak-ng must come back as text), the CPU in 3.
#
# Needs the model in /var/tmp/nexa-models (see docs/NEXA_MIND.md).
# Usage: sh scripts/test-nexa-mind-gpu.sh
set -eu
repo=$(cd "$(dirname "$0")/.." && pwd)
model=/var/tmp/nexa-models/qwen2.5-1.5b-instruct-q4_k_m.gguf
[ -s "$model" ] || { echo "missing $model"; exit 1; }
ears=/var/tmp/nexa-models/mind/ggml-base.en-q8_0.bin
[ -s "$ears" ] || { echo "missing $ears (sh scripts/test-voice.sh downloads it)"; exit 1; }
sh "$repo/scripts/build-native.sh" >/dev/null
image=nexa-mindgpu2:3.24
if ! docker image inspect "$image" >/dev/null 2>&1; then
    printf 'FROM alpine:3.24\nRUN apk add -q llama-server llama.cpp-cpu llama.cpp-vulkan vulkan-loader mesa-vulkan-swrast whisper.cpp espeak-ng curl python3\n' \
        | docker build -q -t "$image" - >/dev/null
fi
docker run --rm -v "$repo:/src:ro" -v /var/tmp/nexa-models:/models:ro "$image" sh -c '
# whisper-cli, with each run'"'"'s arguments written down (to see where it ran), in the run folder: the
# service'"'"'s Landlock sandbox keeps it out of /tmp.
printf "#!/bin/sh\necho \"\$*\" >> /run/nexa-mind/whisper-args\nexec /usr/bin/whisper-cli \"\$@\"\n" > /usr/local/bin/whisper-logged
chmod +x /usr/local/bin/whisper-logged
export NEXA_MIND_WHISPER=/usr/local/bin/whisper-logged
# A spoken sentence, 16 kHz mono as whisper wants it.
espeak-ng -s 140 -w /tmp/said22.wav "Open my documents folder please"
python3 - <<PY
import wave, struct
w = wave.open("/tmp/said22.wav"); r = w.getframerate(); n = w.getnframes()
src = struct.unpack("<%dh" % n, w.readframes(n))
out = [src[min(int(i * r / 16000), n - 1)] for i in range(int(n * 16000 / r))]
o = wave.open("/tmp/said.wav", "wb"); o.setnchannels(1); o.setsampwidth(2); o.setframerate(16000)
o.writeframes(struct.pack("<%dh" % len(out), *out)); o.close()
PY
hear() {
    t=$(date +%s)
    : > /run/nexa-mind/whisper-args
    heard=$(curl -s --unix-socket $NEXA_MIND_SOCKET -H "Content-Type: audio/wav" --data-binary @/tmp/said.wav http://x/v1/audio/transcriptions)
    echo "   heard: $heard  ($(( $(date +%s) - t )) s)"
    echo "$heard" | grep -qi "documents" || { echo "FAIL: whisper did not hear it"; exit 1; }
    echo "   whisper ran with: $(grep -o -- "-ng\|-dev [0-9]*" /run/nexa-mind/whisper-args | tr "\n" " ")"
}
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
    cp /models/mind/ggml-base.en-q8_0.bin $NEXA_MIND_STATE/models/
    echo a4d4a0768075e13cfd7e19df3ae2dbc4a68d37d36a7dad45e8410c9a34f8c87e > $NEXA_MIND_STATE/models/ggml-base.en-q8_0.bin.verified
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
# Speech recognition is timed on the Vulkan device and the CPU at start-up
# (the first GPU run compiles shaders; lavapipe is slow at it).
for i in $(seq 900); do [ "$(st "s[\"listen_on\"]")" != checking ] && break; sleep 1; done
echo "   speech recognition: $(st "s[\"listen_on\"]"): $(st "s[\"listen_why\"]")"
grep -q -- "-dev 0" /run/nexa-mind/whisper-args || { echo "FAIL: speech recognition was never tried on the GPU"; cat /run/nexa-mind/whisper-args; exit 1; }
st "s[\"listen_why\"]" | grep -q "faster on" || { echo "FAIL: the GPU and the CPU were not both timed"; exit 1; }
hear
echo "ok  speech recognition timed on the Vulkan device and the CPU, and hears on the faster one"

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
[ "$(st "s[\"listen_on\"]")" = cpu ] || { echo "FAIL: speech recognition should be on the CPU"; exit 1; }
hear
grep -q -- "-ng" /run/nexa-mind/whisper-args || { echo "FAIL: speech recognition should be on the CPU"; exit 1; }
echo "ok  speech recognition on the CPU"
pkill -f "nexa-mindd serve" || true
echo PASS
'
