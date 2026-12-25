#!/bin/sh
# NexaOS updating itself, for real, in a virtual machine (UEFI, BIOS with
# MODE=bios, or an ARM phone with MODE=phone): the real
# kernel, initramfs (scripts/build-initramfs.sh), boot menu
# (scripts/build-iso.sh) and nexa-update, around a tiny stand-in system
# whose init runs one step per boot:
#   1  build 1: refuses a release signed with another key, installs build 2
#   2  build 2 starts from the update, settings carried over; not confirmed
#   3  build 2 again, second try; not confirmed
#   4  back to build 1 on its own, with build 1's settings; installs again
#   5  build 2; confirmed once "the desktop" is up
#   6  build 2 stays
#   7  "start without saving": nothing saved is used
#   8  a freshly written disk (no saved files): starts, and says what's needed
# Usage: [MODE=bios|phone] sh scripts/test-update-boot.sh [workdir]
# Needs dist/bzImage, build/native/nexa-{update,brokerd}, docker, QEMU and OVMF;
# for the phone what scripts/build-mobile.sh leaves in build/aarch64.
set -eu
repo=$(cd "$(dirname "$0")/.." && pwd)
W=${1:-$repo/dist/update-boot-test}
version=$(sed -n 's/^ALPINE_VERSION=//p' "$repo/build.conf")
image=nexa-build:${version%.*}
ovmf=${OVMF:-/usr/share/OVMF}
mode=${MODE:-uefi}
if [ "$mode" = phone ]; then
    A=$repo/build/aarch64
    [ -f "$A/vmlinuz" ] && [ -f "$A/BOOTAA64.EFI" ] && [ -x "$A/native/nexa-update" ] || {
        echo "needs build/aarch64: sh scripts/build-mobile.sh"; exit 1; }
    serial=ttyAMA0 steps="1 2 3 4 5 6 7"
else
serial=ttyS0 steps="1 2 3 4 5 6 7 8"
[ -f "$repo/dist/bzImage" ] && [ -x "$repo/build/native/nexa-update" ] || {
    echo "needs dist/bzImage (make kernel) and build/native/nexa-update (sh scripts/build-native.sh)"; exit 1; }
fi
rm -rf "$W"; mkdir -p "$W"; W=$(cd "$W" && pwd)

cat > "$W/init" <<'INIT'
#!/bin/sh
export PATH=/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
mount -t proc proc /proc; mount -t sysfs sys /sys; mount -t devtmpfs dev /dev 2>/dev/null
mount -t tmpfs tmpfs /run; mount -t tmpfs tmpfs /tmp
chmod 666 /dev/null /dev/zero /dev/urandom  # as a device manager would
mkdir -p /tmp/scn
mount -o ro /dev/vdb /tmp/scn
sh /tmp/scn/run.sh > /dev/SERIAL 2>&1
sync
mount -o remount,ro /mnt/nexa-persist 2>/dev/null
sync
poweroff -f
INIT
sed -i "s/SERIAL/$serial/" "$W/init"

echo "[1/3] two tiny NexaOS images (build 1 and 2) and a signed release..."
if [ "$mode" = phone ]; then
    sh "$repo/scripts/test-update-boot-phone.sh" "$W" "$version"
else
docker run --rm -v "$repo:/src:ro" -v "$W:/w" "$image" sh -c '
set -e
apk add -q bash openssh-keygen xz e2fsprogs >/dev/null
apk add -q --root /tmp/r --initdb --keys-dir /etc/apk/keys --repositories-file /etc/apk/repositories \
    alpine-base openssh-keygen curl xz
install -m 0755 /src/build/native/nexa-update /src/build/native/nexa-brokerd /tmp/r/usr/local/bin/
rm /tmp/r/sbin/init; install -m 0755 /w/init /tmp/r/sbin/init
mkdir -p /tmp/r/mnt
chroot /tmp/r adduser -D kofi && chroot /tmp/r addgroup kofi wheel  # the person at the desktop
for n in 1 2; do
    printf "{\"version\": \"3.2.0\", \"build\": %s}\n" $n > /tmp/r/etc/nexaos-build
    mke2fs -q -t ext4 -d /tmp/r /w/nexa$n.img 160M
    mkdir -p /w/dist$n && cp /src/dist/bzImage /w/dist$n/ && cp /w/nexa$n.img /w/dist$n/nexa.img
    bash /src/scripts/build-initramfs.sh /tmp/r /w/dist$n/initramfs.cpio.gz >/dev/null
    (cd /src && sh scripts/build-iso.sh /w/dist$n /w/iso$n.iso) >/w/build$n.log 2>&1 || { cat /w/build$n.log; exit 1; }
done
mkdir -p /w/release /w/forged && cd /w/release
xz -T0 -1 -c /w/iso2.iso > NexaOS.iso.xz
/tmp/r/usr/local/bin/nexa-update release --version 3.2.0 --build 2 --commit test --date 2026-12-23 --tag test \
    --iso /w/iso2.iso --xz NexaOS.iso.xz > manifest.json
ssh-keygen -q -t ed25519 -N "" -f /w/key
ssh-keygen -q -t ed25519 -N "" -f /w/other-key
ssh-keygen -q -Y sign -f /w/key -n nexaos-update manifest.json
printf "nexaos-update namespaces=\"nexaos-update\" %s\n" "$(cut -d" " -f1,2 /w/key.pub)" > /w/allowed_signers
cp manifest.json NexaOS.iso.xz /w/forged/
ssh-keygen -q -Y sign -f /w/other-key -n nexaos-update /w/forged/manifest.json
rm /w/dist1/nexa.img /w/dist2/nexa.img /w/nexa1.img /w/nexa2.img
chmod -R a+rX /w
'

echo "[2/3] a disk as the installer writes it, plus the saved-files partition..."
python3 - "$W" <<'PY'
import os, subprocess, sys
w = sys.argv[1]
disk = os.path.join(w, "disk.img")
with open(disk, "wb") as f, open(os.path.join(w, "iso1.iso"), "rb") as iso:
    f.write(iso.read())
    f.truncate(2 * 1024 ** 3)
start = (os.path.getsize(os.path.join(w, "iso1.iso")) // 512 + 2047) // 2048 * 2048
size = 2 * 1024 ** 3 // 512 - start
# The same entry Settings > System makes (nexa_common/persist.py).
subprocess.run(["sfdisk", "-q", "-N", "3", "--no-reread", "--no-tell-kernel", disk],
               input=f"start={start}, size={size}, type=83\n", text=True, check=True)
subprocess.run(["mke2fs", "-q", "-F", "-t", "ext4", "-L", "NEXA_PERSIST", "-E", f"offset={start * 512}",
                disk, f"{size // 2}k"], check=True)
PY
fi

cat > "$W/common.sh" <<'RUN'
echo   # the firmware's screen codes share the first line
export NEXA_UPDATE_URL=file:///tmp/scn/release/ NEXA_UPDATE_KEYS=/tmp/scn/allowed_signers
echo "R build=$(sed -n 's/.*"build": *\([0-9]*\).*/\1/p' /etc/nexaos-build)"
echo "R update=$(tr ' ' '\n' </proc/cmdline | sed -n 's/^nexa.update=//p')"
echo "R hostname=$(cat /etc/hostname)"
echo "R saved=$(grep -c ' /mnt/nexa-persist ' /proc/mounts)"
echo "R asks=$(ls /etc/nexa/login-required 2>/dev/null | wc -l)"
echo "R roothash=$(grep '^root:' /etc/shadow | cut -d: -f2)"
echo "R state=$(sed -n 's/^nexa_state=//p' /mnt/nexa-persist/nexaos/updates/grubenv 2>/dev/null)"
echo "R status=$(nexa-update status)"
RUN
cat > "$W/step1.sh" <<'RUN'
echo kofis-pc > /etc/hostname
sed -i 's|^root:[^:]*:|root:TESTHASH:|' /etc/shadow
mkdir -p /etc/nexa; : > /etc/nexa/login-required
echo "R check=$(nexa-update check)"
echo "R usercheck=$(su kofi -c 'nexa-update check' 2>&1)"
NEXA_UPDATE_URL=file:///tmp/scn/forged/ nexa-update install 2>&1 | sed 's/^/R forged=/'
[ -e /mnt/nexa-persist/nexaos/updates/grubenv ] && echo "R forged=left-something"
echo "R install=$(nexa-update install 2>&1)"
RUN
echo ':' > "$W/step2.sh"; echo ':' > "$W/step3.sh"
# Boots 4 and 5 go through the broker's sandboxed worker, as Settings does:
# Landlock on the real kernel. (The release is under /run, which it may read.)
cat > "$W/step4.sh" <<'RUN'
cp -r /tmp/scn/release /tmp/scn/allowed_signers /run/
export NEXA_UPDATE_URL=file:///run/release/ NEXA_UPDATE_KEYS=/run/allowed_signers
ask() { echo "{\"action\":\"$1\",\"args\":{},\"caller\":{\"uid\":0,\"user\":\"root\"}}" | nexa-brokerd exec; }
echo "R broker=$(ask os_update)"
for i in $(seq 180); do
    sleep 2
    nexa-update status | grep -qE '"state":"(ready|failed)"' && break
done
echo "R install=$(nexa-update status)"
RUN
# Confirmed as the desktop does it: a person, not root, asking the broker.
cat > "$W/step5.sh" <<'RUN'
nexa-brokerd serve >/tmp/broker.log 2>&1 &
sleep 3
echo "R confirm=$(su kofi -c 'nexa-update confirm' 2>&1)"
echo "R state=$(sed -n s/^nexa_state=//p /mnt/nexa-persist/nexaos/updates/grubenv)"
kill $!
RUN
echo 'echo "R again=$(nexa-update install 2>&1)"' > "$W/step6.sh"

echo 'echo "R check=$(nexa-update check)"' > "$W/step8.sh"; echo ':' > "$W/step7.sh"
[ "$mode" = phone ] || { cp "$W/iso1.iso" "$W/fresh.img"; truncate -s 2G "$W/fresh.img"; }

echo "[3/3] booting it $(echo "$steps" | wc -w) times in $mode mode (no KVM: a few minutes)..."
kvm=""; [ -w /dev/kvm ] && kvm="-enable-kvm -cpu host"
firmware=
if [ "$mode" = uefi ]; then
    cp "$ovmf/OVMF_VARS_4M.fd" "$W/vars.fd"
    firmware="-drive if=pflash,format=raw,readonly=on,file=$ovmf/OVMF_CODE_4M.fd -drive if=pflash,format=raw,file=$W/vars.fd"
fi
for n in ${BOOTS:-$steps}; do
    disk=$W/disk.img; direct=
    [ $n = 8 ] && disk=$W/fresh.img
    # The menu's "without saving" entry, started directly.
    [ $n = 7 ] && direct=1
    rm -rf "$W/scn" "$W/scn.img"; mkdir -p "$W/scn"
    cp -r "$W/release" "$W/forged" "$W/allowed_signers" "$W/scn/"
    cat "$W/common.sh" "$W/step$n.sh" > "$W/scn/run.sh"
    mke2fs -q -t ext4 -d "$W/scn" "$W/scn.img" 256M
    if [ "$mode" = phone ]; then
        timeout 900 qemu-system-aarch64 -M virt -accel tcg,thread=multi -cpu cortex-a76 -m 1024 -smp 2 -display none \
            -monitor none -no-reboot -serial "file:$W/boot$n.log" -bios "${ARM_UEFI:-/usr/share/qemu-efi-aarch64/QEMU_EFI.fd}" \
            -drive file="$disk",format=raw,if=none,id=d -device virtio-blk-pci,drive=d \
            -drive file="$W/scn.img",format=raw,if=none,id=s -device virtio-blk-pci,drive=s -nic none \
            ${direct:+-kernel "$A/vmlinuz" -initrd "$W/dist1/initramfs.cpio.gz"} \
            ${direct:+-append "nexa.live nexa.nopersist console=ttyAMA0 quiet"} \
            >/dev/null 2>&1 || echo "boot $n: qemu ended with $?"
    else
    timeout 900 qemu-system-x86_64 $kvm -m 2048 -smp 2 -display none -monitor none -no-reboot \
        -serial "file:$W/boot$n.log" \
        $firmware \
        -drive file="$disk",format=raw,if=virtio -drive file="$W/scn.img",format=raw,if=virtio \
        ${direct:+-kernel "$W/dist1/bzImage" -initrd "$W/dist1/initramfs.cpio.gz"} \
        ${direct:+-append "nexa.live nexa.nopersist console=ttyS0 quiet"} \
        >/dev/null 2>&1 || echo "boot $n: qemu ended with $?"
    fi
    grep -a '^R ' "$W/boot$n.log" | tr -d '\r' > "$W/r$n" || true
    echo "  boot $n: $(grep -E '^R (build|update|state)=' "$W/r$n" | sed 's/^R //' | tr '\n' ' ')"
done

fails=0
check() { case " $steps " in *" $1 "*) ;; *) return 0 ;; esac; if grep -aqE "$2" "$W/r$1"; then echo "PASS $3"; else echo "FAIL $3"; fails=$((fails + 1)); fi; }
check 1 '^R build=1$' "boots the installed NexaOS (build 1)"
check 1 '^R check=.*"available":true.*"blocked":null' "finds the newer release, nothing in the way"
check 1 '^R usercheck=.*"available":true.*"blocked":null' "...also when asked as the person at the desktop"
check 1 "^R forged=.*isn't signed" "a release signed with another key is refused"
grep -aq 'forged=left-something' "$W/r1" && { echo "FAIL a forged release changed the boot settings"; fails=$((fails + 1)); }
check 1 '^R install=.*ready. Restart' "downloads, checks and sets up build 2"
check 2 '^R build=2$' "the boot menu starts build 2 from inside the update"
check 2 '^R update=NexaOS-2.iso$' "...with the update's own kernel and system"
check 2 '^R hostname=kofis-pc$' "the computer's name came along"
check 2 '^R roothash=TESTHASH$' "the password came along"
check 2 '^R asks=1$' "...and that the lock screen has to ask for it"
check 2 '^R state=try1$' "the menu counts the first try"
check 3 '^R state=try2$' "not confirmed: a second try"
check 3 '^R build=2$' "...still build 2"
check 4 '^R build=1$' "after two tries without a desktop, back to build 1 by itself"
check 4 '^R hostname=kofis-pc$' "build 1's settings are as they were"
check 4 '^R status=.*"rolled_back":true' "and it says it went back"
check 4 '^R broker=.*"ok":true' "the broker starts the download"
check 4 '^R install=.*"state":"ready"' "it can be tried again, inside the broker's sandbox"
check 5 '^R build=2$' "build 2 again"
check 5 '^R confirm=.*kept' "confirmed once it works"
check 5 '^R state=good$' "marked good"
check 6 '^R build=2$' "and it stays"
check 6 '^R again=.*up to date' "nothing newer to install"
check 7 '^R build=1$' "without saving: the installed NexaOS"
check 7 '^R hostname=localhost$' "...with nothing saved applied"
check 7 '^R saved=0$' "...and the saved files left alone"
check 8 '^R build=1$' "a freshly written disk starts"
check 8 '^R check=.*"blocked":".*Keep my files' "...and updating asks for Keep my files on this disk first"
echo "$fails failure(s)"
[ $fails = 0 ]
