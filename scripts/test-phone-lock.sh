#!/bin/sh
# The lock screen on a phone (nexa-locker with NEXA_PHONE=1) in a 720x1440
# headless Sway, used with a pointer as the finger: a slide opens a phone
# without a password; with one, the slide brings the pad: a wrong PIN stays
# locked, the right one opens, and letters, capitals and symbols can be typed.
# After a start it carries on from the boot animation (bootsplash-phone.h),
# with no black in between. The sky behind it drifts, but not with the screen off or with Reduce motion.
# Usage: sh scripts/test-phone-lock.sh [OUT_DIR]   (default dist/phone-lock-test)
#        PARTS="open sky boot": only some of it
set -eu
repo=$(cd "$(dirname "$0")/.." && pwd)
version=$(sed -n 's/^ALPINE_VERSION=//p' "$repo/build.conf")
[ -x "$repo/build/native/nexa-locker" ] && [ -x "$repo/build/test/nexa-vpointer" ] || { echo "build them first: sh scripts/build-c-tools.sh"; exit 1; }
out=${1:-$repo/dist/phone-lock-test}
mkdir -p "$out"
part() {
docker run --rm --cap-add SYS_NICE -e PART=$1 -v "$repo:/src:ro" -v "$(cd "$out" && pwd):/out" "nexa-apptest:${version%.*}" sh -c '
missing=$(for p in grim linux-pam font-inter wtype; do apk info -e $p >/dev/null || echo $p; done)
[ -z "$missing" ] || apk add --no-cache -q $missing >/dev/null
mkdir -p /etc/pam.d
cp /src/lockscreen/nexa-lock.pam /etc/pam.d/nexa-lock
export XDG_RUNTIME_DIR=/tmp/xdg WLR_BACKENDS=headless WLR_RENDERER=pixman WLR_LIBINPUT_NO_DEVICES=1 HOME=/root NEXA_PHONE=1 NEXA_HIVE_HOUR=18
mkdir -p $XDG_RUNTIME_DIR && chmod 700 $XDG_RUNTIME_DIR
printf "output * resolution 720x1440 scale 2\n" > /tmp/sway.conf
sway -c /tmp/sway.conf >/tmp/sway.log 2>&1 &
for i in $(seq 50); do ls $XDG_RUNTIME_DIR/wayland-* >/dev/null 2>&1 && break; sleep 0.2; done
export SWAYSOCK=$(ls $XDG_RUNTIME_DIR/sway-ipc.* | head -1) WAYLAND_DISPLAY=$(basename $(ls $XDG_RUNTIME_DIR/wayland-* | grep -v lock | head -1))
install -m 0755 /src/build/native/nexa-locker /usr/local/bin/nexa-locker
rc=0
pass() { echo "PASS $1"; }
fail() { echo "FAIL $1"; rc=1; }
finger() { /src/build/test/nexa-vpointer 720 1440 "$@"; }
slide() { finger move 360 1300 wait 60 press drag 360 700 release; sleep 0.7; }
tap() { taps=""; while [ $# -gt 1 ]; do taps="$taps move $1 $2 wait 30 click wait 40"; shift 2; done; finger $taps; }
locked() { pgrep -x nexa-locker >/dev/null; }
opens() { for i in $(seq 30); do locked || return 0; sleep 0.2; done; return 1; }

if [ $PART = open ]; then
NEXA_LOCKER_LIVE=1 nexa-locker --daemonize; sleep 1; grim /out/lock.png
tap 360 1300; sleep 1; locked && pass "a tap alone opens nothing" || fail "a tap opened it"
finger move 360 1300 wait 60 press drag 360 1220 wait 200 release; sleep 1
locked && pass "nor does a short slide" || fail "a short slide opened it"
echo "root:" | chpasswd -e >/dev/null 2>&1; passwd -d root >/dev/null 2>&1
slide; opens && pass "without a password a slide up opens the phone" || fail "the slide did not open it"

echo "root:2580" | chpasswd >/dev/null
# A PIN that the lock screen was not told about (no /etc/nexa/login-required)
nexa-locker --daemonize; sleep 1
slide; sleep 3; grim /out/pin-untold.png
locked && pass "a PIN it did not know of keeps the phone locked" || fail "the slide opened a phone with a PIN"
tap 360 728 360 888 360 1048 360 1208 360 1360
opens && pass "and it asks for that PIN" || { fail "it did not ask for the PIN"; pkill -x nexa-locker; sleep 1; }
export NEXA_LOCKER_LIVE=0
nexa-locker --daemonize; sleep 1
slide; locked && pass "with a password the slide brings the pad" || fail "the slide opened a phone with a password"
grim /out/pin.png
# Where the digits are: phone_keys() in tools-c/nexa-locker/phone.h.
d1="164 728" d2="360 728" d5="360 888" d8="360 1048" d0="360 1208"
tap $d1 $d1 $d1 $d1; sleep 0.3; grim /out/pin-typed.png; tap 360 1360; sleep 4
locked && pass "a wrong PIN stays locked" || fail "a wrong PIN opened it"
grim /out/wrong.png
tap $d2 $d5 $d8 $d8 556 1208 $d0 360 1360
opens && pass "the right one, with a slip deleted, opens" || fail "the right PIN did not open it"

# A password of letters: q, capital W, #, 7
echo "root:qW#7" | chpasswd >/dev/null
nexa-locker --daemonize; sleep 1; slide
tap 164 1208; sleep 0.3; grim /out/letters.png; sleep 1.5; grim /out/letters-later.png
magick compare -metric AE -fuzz 12% -extract 720x600+0+700 /out/letters.png /out/letters-later.png null: >/tmp/ae 2>&1 || true
[ "$(sed "s/[^0-9].*//" /tmp/ae)" = 0 ] && pass "the letters are there at once" || fail "the letters came late ($(cat /tmp/ae))"
kw=69.6
key() { awk -v c=$1 -v r=$2 -v n=$3 "BEGIN {printf \"%d %d\", 360 - n * $kw / 2 + (c + 0.5) * $kw, 908 + r * 100 + 50}"; }
tap $(key 0 1 10) 60 1258 $(key 1 1 10) 190 1360 $(key 2 0 10) 190 1360 $(key 6 0 10); sleep 0.2
grim /out/letters-typed.png
tap 620 1360
opens && pass "letters, a capital, a symbol and a digit can be typed" || fail "the letters did not open it"

# A real keyboard still works.
nexa-locker --daemonize; sleep 1.2
printf "\033qW#7\n" | wtype -
opens && pass "a real keyboard opens it too" || fail "a real keyboard did not open it"

elif [ $PART = boot ]; then
near() { magick compare -metric MAE $1 $2 null: 2>&1 | sed "s/.*(\(.*\))/\1/" | awk "{printf \"%d\", \$1 * 100000}"; }
mkdir -p $HOME/.config/nexa; echo dusk > $HOME/.config/nexa/phone-sky; mkdir -p /home/user/.config/nexa; echo dusk > /home/user/.config/nexa/phone-sky
/src/build/native/nexa-bootframe & sleep 1; grim /tmp/still.png; cp /tmp/still.png /out/boot-0.png
/src/build/native/nexa-locker --preview 720 1440 /tmp/a.png boot:0; d=$(near /tmp/still.png /tmp/a.png)
[ "$d" -lt 700 ] && pass "the desktop starts with the last picture of the boot animation ($d)" || fail "the desktop starts with something else ($d)"
passwd -d root >/dev/null 2>&1
export NEXA_LOCKER_LIVE=1
(for i in $(seq 24); do grim -t ppm /tmp/f$(printf %02d $i).ppm; done) & shots=$!
sleep 0.3; nexa-locker --daemonize --boot; wait $shots
sleep 2; grim /out/boot-end.png
dark=0
for f in /tmp/f*.ppm; do
    l=$(magick $f -resize 1x1 -colorspace Gray -format "%[fx:int(mean*100000)]" info:)
    [ "$l" -gt 20000 ] || dark=$((dark + 1))
done
# Sway itself draws one black frame when it locks.
[ $dark -le 1 ] && pass "it stays lit on the way to the lock screen ($dark of 24 pictures dark)" || fail "$dark of 24 pictures on the way to the lock screen were dark"
magick /tmp/f*.ppm -resize 12.5% +append -depth 8 PNG24:/out/boot-way.png
magick /out/boot-end.png -crop 200x90+260+30 -colorspace Gray -format "%[fx:maxima]" info: | grep -q "^1" && pass "the mark ends over the date" || fail "no mark over the date"
slide; opens && pass "and it opens as ever" || fail "it did not open"
nexa-locker --daemonize --boot; slide; opens && pass "a slide does not wait for the animation" || fail "a slide during the animation did not open it"

else
# The sky: its lights drift, slowly and cheaply, and rest with Reduce motion.
sky() { magick compare -metric MAE -extract 720x500+0+500 $1 $2 null: 2>&1 | sed "s/.*(\(.*\))/\1/" | awk "{printf \"%d\", \$1 * 100000}"; }
passwd -d root >/dev/null 2>&1
export NEXA_LOCKER_LIVE=1
nexa-locker --daemonize; sleep 5; grim /tmp/s0.png; sleep 0.2; grim /tmp/s1.png; sleep 3; grim /tmp/s2.png
near=$(sky /tmp/s0.png /tmp/s1.png) far=$(sky /tmp/s0.png /tmp/s2.png)
[ "$far" -gt 400 ] && [ "$near" -lt $((far / 2)) ] && pass "the colours drift ($near in a moment, $far in 3 s)" || fail "the colours do not drift ($near, $far)"
p=$(pgrep -n -x nexa-locker); t0=$(awk "{print \$14+\$15}" /proc/$p/stat); sleep 4; t1=$(awk "{print \$14+\$15}" /proc/$p/stat)
cpu=$(( (t1 - t0) * 100 / (4 * $(getconf CLK_TCK)) ))
[ $cpu -le 35 ] && pass "drifting takes ${cpu}% of one core" || fail "drifting takes ${cpu}% of one core"
swaymsg -q "output * power off"; sleep 1.5
t0=$(awk "{print \$14+\$15}" /proc/$p/stat); sleep 4; t1=$(awk "{print \$14+\$15}" /proc/$p/stat)
cpu=$(( (t1 - t0) * 100 / (4 * $(getconf CLK_TCK)) ))
[ $cpu -le 5 ] && pass "with the screen off it rests: ${cpu}% of one core" || fail "with the screen off it takes ${cpu}% of one core"
swaymsg -q "output * power on"; sleep 1; grim /tmp/s3.png; sleep 3; grim /tmp/s4.png
[ $(sky /tmp/s3.png /tmp/s4.png) -gt 400 ] && pass "and drifts again when the screen is back" || fail "it stays still after the screen was off"
slide; opens || fail "the drifting lock screen did not open"
mkdir -p $HOME/.config/nexa; echo "reduce_motion=1" > $HOME/.config/nexa/lock.conf
nexa-locker --daemonize; sleep 3; grim /tmp/s5.png; sleep 3; grim /tmp/s6.png
[ $(sky /tmp/s5.png /tmp/s6.png) = 0 ] && pass "Reduce motion keeps the colours still" || fail "the colours move with Reduce motion"
fi
exit $rc
'
}
pids=
for p in ${PARTS:-open sky boot}; do part "$p" & pids="$pids $!"; done
rc=0
for p in $pids; do wait "$p" || rc=1; done
exit $rc
