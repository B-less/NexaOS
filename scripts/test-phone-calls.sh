#!/bin/sh
# Calls and alarms on a phone's lock screen, whole: nexa-locker in a headless
# Sway with a pointer as the finger, nexa-remind behind it, and a pretend
# modem (phone-apps/tests/mock_modem.py). Answered, declined, hung up, stopped
# and put off without unlocking; emergency numbers called without the PIN and
# no others; a stuck nexa-remind keeps nobody out.
# Usage: sh scripts/test-phone-calls.sh [OUT_DIR]   (default dist/phone-calls-test)
#        PARTS="calls rings sos stuck": only some of it
set -eu
repo=$(cd "$(dirname "$0")/.." && pwd)
version=$(sed -n 's/^ALPINE_VERSION=//p' "$repo/build.conf")
[ -x "$repo/build/native/nexa-locker" ] && [ -x "$repo/build/test/nexa-vpointer" ] || { echo "build them first: sh scripts/build-c-tools.sh"; exit 1; }
docker image inspect "nexa-pockettest:${version%.*}" >/dev/null 2>&1 || { echo "run scripts/test-pocket-apps.sh once first: it makes the test image"; exit 1; }
out=${1:-$repo/dist/phone-calls-test}
mkdir -p "$out"
part() {
docker run --rm --cap-add SYS_NICE -e PART=$1 -v "$repo:/src:ro" -v "$(cd "$out" && pwd):/out" "nexa-pockettest:${version%.*}" sh -c '
missing=$(for p in grim linux-pam font-inter wtype swayidle; do apk info -e $p >/dev/null || echo $p; done)
[ -z "$missing" ] || apk add --no-cache -q $missing >/dev/null
mkdir -p /etc/pam.d /tmp/mock
cp /src/lockscreen/nexa-lock.pam /etc/pam.d/nexa-lock
export XDG_RUNTIME_DIR=/tmp/xdg WLR_BACKENDS=headless WLR_RENDERER=pixman WLR_LIBINPUT_NO_DEVICES=1 HOME=/root NEXA_PHONE=1 NEXA_HIVE_HOUR=18
export MOCK_DIR=/tmp/mock NEXA_MODEM_BUS=session NEXA_LOCKER_LIVE=0 PYTHONPATH=/src/phone-apps:/src/common PYTHONDONTWRITEBYTECODE=1 GTK_A11Y=none NO_AT_BRIDGE=1 GSK_RENDERER=cairo
mkdir -p $XDG_RUNTIME_DIR && chmod 700 $XDG_RUNTIME_DIR
echo "root:2580" | chpasswd >/dev/null 2>&1
install -m 0755 /src/build/native/nexa-locker /usr/local/bin/nexa-locker
printf "#!/bin/sh\nexec python3 -m nexa_ring \"\$@\"\n" > /usr/local/bin/nexa-ring
printf "#!/bin/sh\nexec python3 -m nexa_pocket.remind 2>>/tmp/remind.log\n" > /usr/local/bin/nexa-remind
printf "#!/bin/sh\necho \"\$@\" >> /tmp/mock/phone\n" > /usr/local/bin/nexa-phone
printf "#!/bin/sh\nsleep 1\n" > /usr/local/bin/aplay
chmod +x /usr/local/bin/*
printf "output * resolution 720x1440 scale 2\n" > /tmp/sway.conf
cat > /tmp/run.sh <<"RUN"
sway -c /tmp/sway.conf >/tmp/sway.log 2>&1 &
for i in $(seq 50); do ls $XDG_RUNTIME_DIR/wayland-* >/dev/null 2>&1 && break; sleep 0.2; done
export SWAYSOCK=$(ls $XDG_RUNTIME_DIR/sway-ipc.* | head -1) WAYLAND_DISPLAY=$(basename $(ls $XDG_RUNTIME_DIR/wayland-* | grep -v lock | head -1))
rc=0
pass() { echo "PASS $1"; }
fail() { echo "FAIL $1"; rc=1; }
finger() { /src/build/test/nexa-vpointer 720 1440 "$@"; }
slide() { finger move 360 1300 wait 60 press drag 360 700 release; sleep 0.9; }
tap() { taps=""; while [ $# -gt 1 ]; do taps="$taps move $1 $2 wait 40 click wait 60"; shift 2; done; finger $taps; }
locked() { pgrep -x nexa-locker >/dev/null; }
opens() { for i in $(seq 40); do locked || return 0; sleep 0.2; done; return 1; }
soon() { for i in $(seq 50); do eval "$1" && return 0; sleep 0.2; done; return 1; }
is() { if soon "$1"; then pass "$2"; else fail "$2"; fi; }
steer() { echo "$2" > /tmp/mock/.new; mv /tmp/mock/.new /tmp/mock/$1; }
said() { grep -qx "$1" /tmp/mock/log 2>/dev/null; }
times() { [ "$(grep -cx "$1" /tmp/mock/log 2>/dev/null)" = "$2" ]; }
alarm() { python3 -c "from nexa_pocket import alarms; import time; a = alarms.load()[\"alarms\"][0]; raise SystemExit(not ($1))"; }
modem() { python3 /src/phone-apps/tests/mock_modem.py >/tmp/mock.log 2>&1 & sleep 1; }
remind() { nexa-remind & soon "[ -S $XDG_RUNTIME_DIR/nexa-ring.sock ]"; }
lock() { nexa-locker --daemonize; sleep 1.5; }
# phone.h: draw_call_key(), draw_phone_ring(), phone_keys(), twice as large
answer="536 1124" decline="184 1124" hang="360 1124" stop="360 1048" snooze="360 1184"
d1="164 728" d2="360 728" d5="360 888" d8="360 1048" d0="360 1208" open="400 1360"
sos="196 1360" call="360 1360" del="544 1360" cancel="176 1360"
. /tmp/part.sh
grep -E "Traceback|Error" /tmp/remind.log && fail "nexa-remind had an error"
exit $rc
RUN
case $PART in
calls) cat > /tmp/part.sh <<"RUN"
modem; remind; lock
swayidle -w timeout 1 "swaymsg \"output * power off\"" resume "swaymsg \"output * power on\"" & 
lit() { swaymsg -r -t get_outputs | grep -q "\"power\": true"; }
is "! lit" "the screen goes off"
steer ring 0241234567
is lit "a call puts the screen on"
kill $!; swaymsg -q "output * power on"; sleep 1.5; grim /out/call-in.png
tap $answer; is "said answer" "Answer on the lock screen answers"
sleep 2; grim /out/call-on.png
locked && pass "the phone stays locked" || fail "answering opened the phone"
tap $hang; is "said hangup" "Hang up ends it"
sleep 1; grim /out/call-over.png
slide; tap $d1 $d1; steer ring 0209998888; sleep 1.5; grim /out/call-over-pin.png
tap $decline; is "times hangup 2" "a call comes over a half typed PIN, and can be declined"
sleep 1; slide; sleep 0.5; grim /out/pin-after.png
tap $d2 $d5 $d8 $d0 $open; opens && pass "what was typed before the call is gone: the PIN opens it" || fail "the PIN did not open it after a call"
RUN
;;
rings) cat > /tmp/part.sh <<"RUN"
cat > /tmp/set.py <<"PY"
import datetime as dt, sys, time
from nexa_pocket import alarms
s = alarms.load()
if sys.argv[1] == "timer":
    s["timer"] = time.time() + 1
else:
    s["alarms"] = [{"id": 9, "time": "%02d:00" % ((dt.datetime.now().hour + 12) % 24), "days": [], "label": "Wake up", "on": True, "snoozed": time.time() + 1, "set": 0}]
alarms.save(s)
PY
rings() { pgrep -f nexa_ring >/dev/null; }
modem; remind; lock
python3 /tmp/set.py alarm; is rings "an alarm rings"; sleep 1.5; grim /out/alarm.png
tap $snooze; is "! rings" "9 more minutes quiets it"
is "alarm \"500 < a[\\\"snoozed\\\"] - time.time() < 541 and a[\\\"on\\\"]\"" "and it rings again in 9 minutes"
python3 /tmp/set.py alarm; is rings "it rings"; sleep 1.5; tap $stop; is "! rings" "Stop stops it"
is "alarm \"not a[\\\"on\\\"] and not a[\\\"snoozed\\\"]\"" "and it stays off"
python3 /tmp/set.py timer; is rings "the timer rings"; sleep 1.5; grim /out/timer.png
tap 360 1176; is "! rings" "Stop stops the timer"
sleep 1; grim /out/after.png
locked && pass "the phone stays locked" || fail "it opened"
slide; tap $d2 $d5 $d8 $d0 $open; opens && pass "and opens with its PIN" || fail "the PIN did not open it"
RUN
;;
sos) cat > /tmp/part.sh <<"RUN"
export MOCK_STATE=2   # the SIM is locked too
modem; remind; lock; slide; grim /out/pin.png
tap $sos; sleep 0.5; tap $d5 $d5 $d5; sleep 0.3; grim /out/sos.png; tap $call; sleep 1.5; grim /out/sos-no.png
[ ! -s /tmp/mock/log ] && pass "no other number can be called without the PIN" || fail "555 was called: $(cat /tmp/mock/log)"
tap $del $del $del $d1 $d1 $d2 $call; is "said \"call 112\"" "112 is called without the PIN, with the SIM locked"
sleep 1.5; grim /out/sos-call.png; locked && pass "the phone stays locked" || fail "it opened"
tap $hang; is "said hangup" "and hung up"
pkill -f nexa_pocket.remind; sleep 1; : > /tmp/mock/log
slide; tap $sos; sleep 0.3; tap $d1 $d1 $d2 $call; is "said \"call 112\"" "also right after a start, before nexa-remind runs"
nexa-remind & sleep 2; n=$(pgrep -f "python3 -m nexa_pocket.remind" | wc -l); [ "$n" = 1 ] && pass "one nexa-remind is enough" || fail "$n nexa-reminds run"
sleep 0.5; tap $hang; is "said hangup" "and hung up"; sleep 1
slide; tap $sos; sleep 0.3; tap $cancel; sleep 0.3; tap $d2 $d5 $d8 $d0 $open; opens && pass "Cancel goes back to the PIN" || fail "Cancel did not go back"
RUN
;;
stuck) cat > /tmp/part.sh <<"RUN"
modem; remind; lock
steer ring 0241234567; sleep 2; kill -STOP $(pgrep -f nexa_pocket.remind); tap $answer $answer; sleep 1
slide; tap $d2 $d5 $d8 $d0 $open; opens && pass "with nexa-remind stuck in a call the PIN still opens the phone" || fail "a stuck nexa-remind keeps the phone locked"
lock; slide; tap $d2 $d5 $d8 $d0 $open; opens && pass "also when it is stuck from the start" || fail "a stuck nexa-remind keeps the phone locked from the start"
kill -9 $(pgrep -f nexa_pocket.remind); lock; slide; tap $d2 $d5 $d8 $d0 $open; opens && pass "and when it is gone" || fail "without nexa-remind the phone stays locked"
RUN
;;
esac
exec dbus-run-session -- sh /tmp/run.sh
'
}
pids=
for p in ${PARTS:-calls rings sos stuck}; do part "$p" 2>&1 | grep -v "dbus-daemon\|dbus-run-session" > "$out/$p.log" & pids="$pids $!"; done
wait
rc=0
for p in ${PARTS:-calls rings sos stuck}; do echo "== $p"; cat "$out/$p.log"; grep -q "^PASS" "$out/$p.log" && ! grep -q "^FAIL" "$out/$p.log" || rc=1; done
exit $rc
