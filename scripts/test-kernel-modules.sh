#!/bin/sh
# Proves the kernel's loadable GPU drivers work the way NexaOS uses them:
# boots dist/bzImage in QEMU with Alpine's own userspace and kmod (the
# modprobe/depmod the system ships) and the modules from dist/modules, then
# checks inside the VM that
#
#   - module signatures are enforced (sig_enforce=Y);
#   - depmod indexes the modules, with hardware aliases for i915, xe,
#     amdgpu and nouveau (what udev and nexa-gpu load a device's driver by);
#   - modprobe loads each GPU driver with its helpers (zstd, signed);
#   - a module with its signature cut off is REFUSED, while the same module
#     with its signature kept loads;
#   - modprobe -b (as nexa-gpu runs it) honours a blacklist, so
#     modprobe.blacklist= / modprobe.d can keep a driver out;
#   - the real nexa-gpu service (taken from generate-configs.sh) runs and
#     leaves an adapter that already has a driver alone.
#
# A VM has no Intel/AMD/NVIDIA GPU, so the drivers load but drive nothing:
# a real GPU taking the screen over still needs a real PC.
# Needs: qemu-system-x86_64, cpio, zstd, python3, curl, and `make kernel`
# (dist/bzImage + dist/modules). Skips cleanly (exit 0) when any is missing.
# Alpine's minirootfs and kmod packages are cached in .build_cache/kmod-test.
# Usage: sh scripts/test-kernel-modules.sh
set -eu
REPO=$(cd "$(dirname "$0")/.." && pwd)

skip() { echo "SKIP: $*"; exit 0; }
need() { command -v "$1" >/dev/null 2>&1 || skip "$1 not installed"; }
need qemu-system-x86_64; need cpio; need zstd; need python3; need curl

KERNEL="$REPO/dist/bzImage"
[ -f "$KERNEL" ] || skip "no kernel at dist/bzImage (run make kernel)"
[ -d "$REPO/dist/modules/lib/modules" ] || skip "no dist/modules (run make kernel)"
KVER=$(ls "$REPO/dist/modules/lib/modules")
MODS="$REPO/dist/modules/lib/modules/$KVER"

conf() { sed -n "s/^$1=//p" "$REPO/build.conf"; }
ALPINE_VERSION=$(conf ALPINE_VERSION)
REPO_URL=$(conf ALPINE_REPO)
ARCH=$(conf ALPINE_ARCH)

# Alpine userspace with kmod, cached between runs.
CACHE="$REPO/.build_cache/kmod-test"
mkdir -p "$CACHE"
ROOTFS_TGZ="$CACHE/alpine-minirootfs-$ALPINE_VERSION-$ARCH.tar.gz"
[ -f "$ROOTFS_TGZ" ] || curl -fsSL -o "$ROOTFS_TGZ" "$REPO_URL/releases/$ARCH/alpine-minirootfs-$ALPINE_VERSION-$ARCH.tar.gz" \
    || skip "couldn't download Alpine's minirootfs"
if [ ! -f "$CACHE/APKINDEX" ]; then
    curl -fsSL "$REPO_URL/main/$ARCH/APKINDEX.tar.gz" | tar xzO APKINDEX > "$CACHE/APKINDEX.part" \
        || skip "couldn't download Alpine's package index"
    mv "$CACHE/APKINDEX.part" "$CACHE/APKINDEX"
fi
APKS=""
for p in kmod kmod-libs zstd-libs xz-libs; do
    v=$(awk -v p="$p" 'substr($0,1,2)=="P:"{n=substr($0,3)} substr($0,1,2)=="V:" && n==p{print substr($0,3); exit}' "$CACHE/APKINDEX")
    [ -n "$v" ] || skip "package $p isn't in Alpine's index"
    f="$CACHE/$p-$v.apk"
    [ -f "$f" ] || curl -fsSL -o "$f" "$REPO_URL/main/$ARCH/$p-$v.apk" || skip "couldn't download $p"
    APKS="$APKS $f"
done

W=$(mktemp -d); trap 'rm -rf "$W"' EXIT
fail() { echo "FAIL: $*"; [ -f "$W/serial.log" ] && { echo "--- serial (tail) ---"; tail -30 "$W/serial.log"; }; exit 1; }

R="$W/root"
mkdir -p "$R/lib/modules"
tar xzf "$ROOTFS_TGZ" -C "$R"
for a in $APKS; do tar xzf "$a" -C "$R" 2>/dev/null; done
rm -f "$R"/.PKGINFO "$R"/.SIGN.* "$R"/.post-* "$R"/.pre-* "$R"/.trigger
cp -a "$MODS" "$R/lib/modules/"

# The real nexa-gpu service, exactly as generate-configs.sh writes it.
awk '/<< .GPU_EOF.$/{f=1; next} f && /^GPU_EOF$/{exit} f' "$REPO/scripts/generate-configs.sh" > "$R/nexa-gpu"
grep -q '^start()' "$R/nexa-gpu" || fail "couldn't find the nexa-gpu service in generate-configs.sh"

# The signature test's subject: ch7006 (an NVIDIA TV encoder helper) needs
# nothing and nothing needs it. Its signature is cut off here, on the host.
victim=$(find "$MODS" -name 'ch7006.ko*' | head -n 1)
[ -n "$victim" ] || fail "no ch7006 module in dist/modules"
case "$victim" in *.zst) zstd -dqc "$victim" > "$R/signed.ko" ;; *) cp "$victim" "$R/signed.ko" ;; esac
python3 -I - "$R/signed.ko" "$R/unsigned.ko" << 'PY' || fail "dist/modules isn't signed (MODULE_SIG_ALL off?)"
import struct, sys
data = open(sys.argv[1], "rb").read()
magic = b"~Module signature appended~\n"
if not data.endswith(magic):
    sys.exit(1)
# [module][PKCS#7 signature][12-byte struct module_signature][magic]; sig_len is its last 4 bytes (big endian).
sig_len = struct.unpack(">I", data[-len(magic) - 4:-len(magic)])[0]
open(sys.argv[2], "wb").write(data[:len(data) - len(magic) - 12 - sig_len])
PY

cat > "$R/init" << 'INIT_EOF'
#!/bin/sh
mount -t proc proc /proc; mount -t sysfs sys /sys; mount -t devtmpfs dev /dev
k=$(uname -r)
ok() { echo "PASS: $*"; }
bad() { echo "FAIL: $*"; }
check() { if eval "$1"; then ok "$2"; else bad "$2"; fi; }

check '[ "$(cat /sys/module/module/parameters/sig_enforce)" = Y ]' "module signatures are enforced"
check '/sbin/depmod -a "$k"' "depmod indexes the modules"
for m in i915 xe amdgpu nouveau; do
    n=$(grep -c " $m\$" "/lib/modules/$k/modules.alias")
    check '[ "$n" -gt 0 ]' "$m has hardware aliases ($n)"
done
for m in i915 xe amdgpu nouveau; do
    /sbin/modprobe "$m" 2>/tmp/err
    check '[ -d "/sys/module/$m" ]' "modprobe $m loads it $(cat /tmp/err)"
done
echo "INFO: loaded: $(/sbin/lsmod | awk 'NR>1{print $1}' | tr '\n' ' ')"

/sbin/insmod /unsigned.ko 2>/tmp/err
check '[ ! -d /sys/module/ch7006 ]' "a module without its signature is refused ($(cat /tmp/err))"
/sbin/insmod /signed.ko 2>/tmp/err
check '[ -d /sys/module/ch7006 ]' "the same module with its signature loads $(cat /tmp/err)"

mkdir -p /etc/modprobe.d && echo "blacklist sil164" > /etc/modprobe.d/test.conf
/sbin/modprobe -b sil164 2>/dev/null
check '[ ! -d /sys/module/sil164 ]' "modprobe -b keeps a blacklisted driver out"
rm /etc/modprobe.d/test.conf

# nexa-gpu with OpenRC's helpers stubbed.
before=$(for d in /sys/bus/pci/devices/*; do echo "$d $(readlink $d/driver)"; done)
( ebegin() { :; }; eend() { return "$1"; }; . /nexa-gpu; start ) 2>/tmp/err
rc=$?
check '[ "$rc" = 0 ]' "nexa-gpu runs ($(cat /tmp/err))"
after=$(for d in /sys/bus/pci/devices/*; do echo "$d $(readlink $d/driver)"; done)
check '[ "$before" = "$after" ]' "nexa-gpu leaves already-driven adapters alone"
dmesg | grep -q "Loading of unsigned module is rejected" && ok "the kernel logged the refusal" || bad "no refusal in the kernel log"
echo "TEST-DONE"
poweroff -f
INIT_EOF
chmod +x "$R/init"
( cd "$R" && find . -print0 | cpio --null -o --format=newc 2>/dev/null | gzip -1 ) > "$W/initramfs.gz"

ACCEL=""; [ -r /dev/kvm ] && [ -w /dev/kvm ] && ACCEL="-enable-kvm"
echo "[*] booting $KVER with Alpine $ALPINE_VERSION userspace and $(find "$MODS" -name '*.ko*' | wc -l) modules..."
timeout 300 qemu-system-x86_64 $ACCEL -m 2048 -smp 2 -kernel "$KERNEL" -initrd "$W/initramfs.gz" \
    -append "console=ttyS0 loglevel=4 rdinit=/init" -nographic -no-reboot -vga std > "$W/serial.log" 2>&1 || true

grep -E "^(PASS|FAIL|INFO):" "$W/serial.log" || true
grep -q "^TEST-DONE" "$W/serial.log" || fail "the VM didn't finish the checks"
grep -q "^FAIL:" "$W/serial.log" && fail "see above"
echo "OK: $(grep -c '^PASS:' "$W/serial.log") checks passed"
