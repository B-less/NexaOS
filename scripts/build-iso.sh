#!/bin/sh
# Build a bootable hybrid ISO: GRUB for both BIOS and UEFI computers (one
# menu, boot/grub/grub.cfg), bootable as an optical disc (VirtualBox, real CD/DVD) or from a
# USB stick written with Rufus in either mode:
#   - DD mode: the raw ISO lands on the stick; GRUB's MBR (BIOS) and
#     the GPT-flagged EFI image (UEFI) make the stick itself bootable.
#   - ISO mode: Rufus copies the files onto FAT32 and installs syslinux from
#     /boot/isolinux (BIOS); UEFI firmware runs /EFI/BOOT/BOOTX64.EFI.
# Every entry passes nexa.live so /init goes straight to looking for nexa.img
# on whatever medium this ended up on (see build-initramfs.sh), and
# mac80211_hwsim.radios=0: the kernel has the virtual Wi-Fi simulator built
# in for VM testing, and its fake wlan0 otherwise shadows the real card.
# usb-storage.delay_use=200ms: the kernel waits 1 s before reading a new
# USB stick by default (for old sticks that need settling); that second
# was spent at every live boot waiting for the stick NexaOS runs from.
#
# It ships the exact same kernel, initramfs, and rootfs (nexa.img) as a
# direct-disk boot, just with nexa.img embedded as a plain file on the ISO
# instead of attached as a virtio-blk/SATA disk. /init's live-CD fallback
# (see build-initramfs.sh) finds it there, loop-mounts it read-only, and
# layers a tmpfs on top via overlayfs -- a normal writable-feeling session
# that simply discards changes on reboot, like any other live CD.
#
# Runs as root inside a throwaway Alpine container (same no-host-sudo
# pattern as the rest of the build): xorriso/syslinux are build-time-only
# tools, never installed in the shipped OS.
set -eu

DIST_DIR=$1
ISO_OUTPUT=$2

# Boot readahead map (make preload-map). It lists places inside nexa.img, so
# it only fits the nexa.img it was recorded on: the boot skips any other, and
# a map left over from an earlier build once shipped that way (3.2.0 booted
# with no readahead). Checked first, before any slow work: a stale map stops
# the build; a missing one only warns.
MAP="$DIST_DIR/nexa-preload.map"
if [ -f "$MAP" ]; then
    PRELOAD=
    for p in build/native/nexa-preload rootfs/usr/local/bin/nexa-preload; do
        [ -x "$p" ] && { PRELOAD=$p; break; }
    done
    if [ -z "$PRELOAD" ]; then
        echo "ERROR: can't check $MAP: nexa-preload isn't built (run 'make native')." >&2
        exit 1
    fi
    if ! "$PRELOAD" matches "$DIST_DIR/nexa.img" "$MAP" 2>/dev/null; then
        cat >&2 <<EOF
ERROR: $MAP was recorded for a different nexa.img (an earlier build).
  Every boot would skip it, so this ISO would have no boot readahead.
  Run 'make preload-map': it packs the ISO without the old map, boots it
  once to record a new one, and packs the ISO again with that.
EOF
        exit 1
    fi
else
    echo "[!] No boot readahead map: this ISO boots without readahead. Run 'make preload-map' before giving it out."
fi

# Retried: a DNS hiccup in the container makes apk report the packages as
# missing ("no such package"), which used to fail the whole build.
# Already in the nexa-build image: only missing tools are downloaded.
missing=$(for p in xorriso syslinux grub grub-bios grub-efi mtools dosfstools sbsigntool gnupg; do apk info -e "$p" >/dev/null || echo "$p"; done)
for try in 1 2 3 4 5; do
    [ -z "$missing" ] && break
    apk add --no-cache $missing >/dev/null 2>&1 && break
    [ "$try" = 5 ] && { echo "ERROR: couldn't download the ISO tools (no internet in the build container?)"; exit 1; }
    echo "[*] package download failed (network?), retrying in 5 s ($try/5)"
    sleep 5
done

STAGE=$(mktemp -d)
trap 'rm -rf "$STAGE"' EXIT

mkdir -p "$STAGE/boot/isolinux"
cp "$DIST_DIR/bzImage" "$STAGE/boot/vmlinuz"
# The initramfs in pieces (see build-initramfs.sh) so the boot loader reads
# only the firmware this machine can use. No GPU firmware: the GPU drivers
# are modules and read theirs from nexa.img.
for f in initramfs-core.cpio.gz initramfs-iwlwifi.cpio initramfs-sof.cpio; do
    cp "$DIST_DIR/$f" "$STAGE/boot/$f"
done
# Boot readahead map, checked against nexa.img at the top.
[ -f "$MAP" ] && cp "$MAP" "$STAGE/boot/nexa-preload.map"
cp "$DIST_DIR/nexa.img" "$STAGE/nexa.img"

# isolinux only starts sticks that Rufus made in ISO mode, on BIOS computers;
# everything else starts with GRUB (below).
for f in isolinux.bin ldlinux.c32; do
    src=""
    for d in /usr/share/syslinux /usr/lib/syslinux/bios; do
        [ -f "$d/$f" ] && src="$d/$f" && break
    done
    if [ -z "$src" ]; then
        echo "ERROR: $f not found (syslinux package layout changed?)" >&2
        exit 1
    fi
    cp "$src" "$STAGE/boot/isolinux/$f"
done

cat > "$STAGE/boot/isolinux/isolinux.cfg" << 'CFG_EOF'
DEFAULT nexa
TIMEOUT 10
PROMPT 1

LABEL nexa
  MENU LABEL NexaOS (live)
  KERNEL /boot/vmlinuz
  APPEND initrd=/boot/initramfs-core.cpio.gz,/boot/initramfs-iwlwifi.cpio,/boot/initramfs-sof.cpio nexa.live mac80211_hwsim.radios=0 usb-storage.delay_use=200ms nexa.menu=isolinux quiet splash loglevel=3 vt.global_cursor_default=0 console=ttyS0 console=tty0

LABEL fresh
  MENU LABEL NexaOS (live, don't load saved changes)
  KERNEL /boot/vmlinuz
  APPEND initrd=/boot/initramfs-core.cpio.gz,/boot/initramfs-iwlwifi.cpio,/boot/initramfs-sof.cpio nexa.live nexa.nopersist mac80211_hwsim.radios=0 usb-storage.delay_use=200ms nexa.menu=isolinux quiet splash loglevel=3 vt.global_cursor_default=0 console=ttyS0 console=tty0
CFG_EOF

# UEFI. The volume label can't be used to find the boot files: Rufus's ISO
# mode relabels the stick. A marker file works on the CD and on any copy.
# The device GRUB was loaded from is checked first (the CD itself, or the
# FAT partition in Rufus ISO mode); a full search is only the fallback, for
# Rufus DD mode where GRUB comes from the small EFI image instead.
touch "$STAGE/boot/nexa-live.id"
mkdir -p "$STAGE/boot/grub" "$STAGE/EFI/BOOT"
cat > "$STAGE/boot/grub/grub.cfg" << 'CFG_EOF'
insmod all_video
# On a BIOS computer nothing has set up a graphics screen yet. Without one the
# boot animation has nowhere to draw (and safe graphics no screen at all)
# until the graphics card's own driver is up. A size every screen can show.
if [ "$grub_platform" = pc ]; then
    set gfxpayload="1024x768x32,1024x768,800x600x32,auto"
    export gfxpayload
fi
# No GPU firmware here: the GPU drivers are modules and read it from
# nexa.img. Intel Wi-Fi firmware always: AMD laptops often have Intel Wi-Fi
# cards too. Intel audio DSP firmware (SOF) unless the CPU is AMD's (read
# from the firmware's SMBIOS tables; kept when that can't be told).
set nexa_amd=
if smbios --type 4 --get-string 7 --set nexa_cpu; then
    if regexp "AMD|Advanced Micro" "$nexa_cpu"; then set nexa_amd=1; fi
fi
export nexa_amd
function nexa_initrd {
    if [ "$nexa_amd" = 1 ]; then
        initrd /boot/initramfs-core.cpio.gz /boot/initramfs-iwlwifi.cpio
    else
        initrd /boot/initramfs-core.cpio.gz /boot/initramfs-iwlwifi.cpio /boot/initramfs-sof.cpio
    fi
}
# NexaOS updates itself (tools/nexa-update, docs/UPDATES.md): a newer ISO
# kept on the saved-files partition (partition 3 of the disk this menu came
# from) is started from inside it. Its state, in grubenv: new -> try1 ->
# try2 -> failed (two starts that never reached the desktop: back to the one
# before), or good once the desktop came up. $nexa_args is set when this is
# already the menu inside an update. This GRUB stays the installed one, so
# later menus may only use the modules it was built with.
set nexa_iso=
set nexa_prev=
set nexa_state=
if [ -z "$nexa_args" ]; then
    regexp --set=1:nexa_disk '^([^,]+)' "$root"
    set nexa_env="($nexa_disk,msdos3)/nexaos/updates/grubenv"
    if [ -s "$nexa_env" ]; then
        load_env --skip-sig -f "$nexa_env" nexa_iso nexa_prev nexa_state
    fi
    export nexa_disk nexa_iso nexa_prev
fi
function nexa_start_update {
    if [ -s "($nexa_disk,msdos3)/nexaos/updates/$1" ]; then
        set nexa_medium="$root"
        if loopback nexaupd "($nexa_disk,msdos3)/nexaos/updates/$1"; then
            set nexa_args="nexa.update=$1"
            export nexa_args
            set root=nexaupd
            configfile /boot/grub/grub.cfg
            # Still here: it didn't start. Carry on with what's on the disk.
            set root="$nexa_medium"
            set nexa_args=
            loopback -d nexaupd
        fi
    fi
}
# Boot straight away, no menu and no waiting (the boot animation takes the
# screen next); hold Shift for the menu. If the firmware can't report keys,
# Esc within 1 s shows it instead. BIOS computers always wait that second: a
# BIOS only notices keys while GRUB waits for one, so a Shift held since
# power-on looks up at first. The wait ends at once for Shift as well as Esc.
set nexa_menu=
set nexa_keys=
if [ "$grub_platform" = efi ]; then
    if keystatus; then set nexa_keys=1; fi
fi
if [ -n "$nexa_keys" ]; then
    if keystatus --shift; then set nexa_menu=1; fi
else
    if sleep --interruptible 1; then set nexa_menu=; else set nexa_menu=1; fi
fi
if [ -z "$nexa_menu" ]; then
    if [ -n "$nexa_iso" ]; then
        set nexa_pick="$nexa_iso"
        if [ "$nexa_state" = new ]; then
            set nexa_state=try1
            save_env -f "$nexa_env" nexa_state
        elif [ "$nexa_state" = try1 ]; then
            set nexa_state=try2
            save_env -f "$nexa_env" nexa_state
        elif [ "$nexa_state" = try2 ]; then
            set nexa_state=failed
            save_env -f "$nexa_env" nexa_state
            set nexa_pick="$nexa_prev"
        elif [ "$nexa_state" = failed ]; then
            set nexa_pick="$nexa_prev"
        fi
        if [ -n "$nexa_pick" ]; then
            nexa_start_update "$nexa_pick"
        fi
    fi
    linux /boot/vmlinuz nexa.live mac80211_hwsim.radios=0 usb-storage.delay_use=200ms quiet splash loglevel=3 vt.global_cursor_default=0 console=ttyS0 console=tty0 $nexa_args
    nexa_initrd
    boot
fi
set timeout=-1
set default=0
set color_normal=white/blue
set color_highlight=black/light-gray
set menu_color_normal=white/blue
set menu_color_highlight=black/light-gray

if [ -n "$nexa_iso" ]; then
    menuentry "NexaOS (newest update)" {
        nexa_start_update "$nexa_iso"
    }
fi
if [ -n "$nexa_prev" ]; then
    menuentry "NexaOS (the update before)" {
        nexa_start_update "$nexa_prev"
    }
fi
menuentry "NexaOS (live)" {
    linux /boot/vmlinuz nexa.live mac80211_hwsim.radios=0 usb-storage.delay_use=200ms quiet splash loglevel=3 vt.global_cursor_default=0 console=ttyS0 console=tty0 $nexa_args
    nexa_initrd
}
# Persistent live USB: start once without the files and settings kept on
# the stick (e.g. if a saved change stops the desktop from starting).
menuentry "NexaOS (live, don't load saved changes)" {
    linux /boot/vmlinuz nexa.live nexa.nopersist mac80211_hwsim.radios=0 usb-storage.delay_use=200ms quiet splash loglevel=3 vt.global_cursor_default=0 console=ttyS0 console=tty0 $nexa_args
    nexa_initrd
}
# The GPU drivers (modules) decline to start: stays on the firmware framebuffer.
menuentry "NexaOS (live, safe graphics)" {
    linux /boot/vmlinuz nexa.live mac80211_hwsim.radios=0 usb-storage.delay_use=200ms nomodeset quiet splash loglevel=3 vt.global_cursor_default=0 console=ttyS0 console=tty0 $nexa_args
    nexa_initrd
}
# Kernel messages on screen from the first instant (EFI framebuffer
# earlycon), nothing filtered, and a panic stays on screen.
menuentry "NexaOS (live, debug: show all boot messages)" {
    echo "Loading kernel..."
    linux /boot/vmlinuz nexa.live mac80211_hwsim.radios=0 usb-storage.delay_use=200ms earlycon=efifb keep_bootcon ignore_loglevel panic=0 console=ttyS0 console=tty0 $nexa_args
    echo "Loading initramfs..."
    nexa_initrd
    echo "Starting kernel..."
}
if [ "$grub_platform" = efi ]; then
    menuentry "UEFI firmware settings" {
        fwsetup
    }
fi
menuentry "Reboot" {
    reboot
}
CFG_EOF
# GRUB's built-in first script runs before its full language is loaded:
# plain commands only (no if/else). --hint looks on the device GRUB was
# started from first, so another NexaOS stick or disk isn't picked by mistake.
# GRUB verifies every file it loads (kernel, initramfs, grub.cfg) with the
# NexaOS GRUB key (scripts/grub-verify-key.sh), so a tampered kernel is
# refused even though Alpine's GRUB has no shim_lock -- Secure Boot only
# verifies shim and GRUB, not what GRUB loads. Gated on the key (next to the
# Secure Boot key); without it an unsigned ISO is built as before, so
# check_signatures stays off and nothing needs signing.
GV_DIR=${NEXA_SB_KEYS:-}
GV_ENFORCE=""
if [ -n "$GV_DIR" ] && [ -f "$GV_DIR/grub-verify.key" ] && [ -f "$GV_DIR/grub-verify.pub" ]; then
    GNUPGHOME=$(mktemp -d); export GNUPGHOME; chmod 700 "$GNUPGHOME"
    gpg --batch --quiet --import "$GV_DIR/grub-verify.key" 2>/dev/null
    GV_KEYID=$(gpg --list-secret-keys --with-colons | awk -F: '/^sec:/{print $5; exit}')
    [ -n "$GV_KEYID" ] && GV_ENFORCE=1
fi
grub_sign() { gpg --batch --yes --detach-sign --local-user "$GV_KEYID" -o "$1.sig" "$1"; }

# The built-in script shim runs first (plain commands, no if/else). --hint
# looks on the device GRUB started from first. With a verification key, turn
# on enforcement before loading grub.cfg (so grub.cfg itself must be signed).
cat > "$STAGE/embedded.cfg" << 'CFG_EOF'
regexp --set=1:bootdev '^\(([^)]*)\)' "$cmdpath"
search --no-floppy --file /boot/nexa-live.id --set=root --hint="$bootdev"
CFG_EOF
[ -n "$GV_ENFORCE" ] && printf 'set check_signatures=enforce\nexport check_signatures\n' >> "$STAGE/embedded.cfg"
printf 'configfile ($root)/boot/grub/grub.cfg\n' >> "$STAGE/embedded.cfg"
# Only reached when the menu didn't load (a Dell with Secure Boot off ended
# at a bare "grub>" with no clue why). Once more without the hint, in case it
# pointed at the wrong drive, then say what happened and how to go on, so the
# person sees more than a prompt and can report what GRUB saw.
cat >> "$STAGE/embedded.cfg" << 'CFG_EOF'
search --no-floppy --file /boot/nexa-live.id --set=root
configfile ($root)/boot/grub/grub.cfg
echo "NexaOS couldn't open its start menu on this USB stick."
echo "  GRUB started from: $cmdpath"
echo "  It looked for the menu on: ($root)"
echo "To start by hand: type  ls  to list the drives, then for each one, e.g. (hd1,msdos1):"
echo "  ls (hd1,msdos1)/boot/    (the stick has nexa-live.id there)"
echo "  configfile (hd1,msdos1)/boot/grub/grub.cfg"
echo "Please report what this screen and  ls  show."
CFG_EOF
# One GRUB image with every module it needs built in (`grub-mkimage`, not
# a standalone image with modules in a memdisk): with Secure Boot on, GRUB
# refuses to load module files, so nothing may need loading. Only the
# modules this boot uses: with all of them in, GRUB probes every
# filesystem type it knows on the CD, and under UEFI on an optical drive
# that hangs (seen in QEMU/OVMF: `ls (cd0)/` never returned). The SBAT
# section says which GRUB this is; shim refuses a GRUB without one, or
# with a generation older than the revocations (grub,5 since 2025).
cat > "$STAGE/sbat.csv" << 'SBAT_EOF'
sbat,1,SBAT Version,sbat,1,https://github.com/rhboot/shim/blob/main/SBAT.md
grub,5,Free Software Foundation,grub,2.14,https://www.gnu.org/software/grub/
grub.nexaos,1,NexaOS,grub,2.14,https://github.com/B-less/NexaOS
SBAT_EOF
GV_PUBKEY_ARG=""
[ -n "$GV_ENFORCE" ] && GV_PUBKEY_ARG="--pubkey $GV_DIR/grub-verify.pub"
# pgp (+ its gcry deps) is what checks file signatures; the key is embedded
# with --pubkey. Harmless to include the modules even when not enforcing.
grub-mkimage -O x86_64-efi -o "$STAGE/grub.efi" -p /boot/grub -c "$STAGE/embedded.cfg" --sbat "$STAGE/sbat.csv" $GV_PUBKEY_ARG \
    normal linux echo test regexp search search_fs_file configfile iso9660 fat exfat ntfs part_gpt part_msdos \
    loopback ext2 loadenv \
    all_video efi_gop efi_uga video_bochs video_cirrus gzio ls reboot halt efifwsetup sleep smbios keystatus \
    pgp gcry_rsa gcry_sha256 gcry_sha512
# The same menu on BIOS computers. There $cmdpath is empty, and $root starts as
# the disk GRUB came from.
sed -e '/^regexp /d' -e 's/\$bootdev/$root/' -e '/check_signatures/d' "$STAGE/embedded.cfg" > "$STAGE/embedded-bios.cfg"
grub-mkimage -O i386-pc-eltorito -o "$STAGE/boot/grub/bios.img" -p /boot/grub -c "$STAGE/embedded-bios.cfg" \
    normal linux echo test regexp search search_fs_file configfile iso9660 fat exfat ntfs part_gpt part_msdos \
    loopback ext2 loadenv biosdisk \
    all_video vbe vga gzio ls reboot halt sleep smbios keystatus
rm "$STAGE/embedded.cfg" "$STAGE/embedded-bios.cfg" "$STAGE/sbat.csv"

# Secure Boot (docs/SECURE_BOOT.md): with the NexaOS key on the build
# machine (scripts/secureboot-key.sh, mounted at $NEXA_SB_KEYS) and the
# Microsoft-signed shim fetched (scripts/fetch-shim.sh -> build/shim), the
# firmware starts shim, shim starts GRUB (signed with the NexaOS key),
# GRUB starts the kernel (signed too, checked through shim). A PC learns
# the NexaOS key once, in MokManager, from ENROLL-THIS-KEY-NexaOS.cer on
# the stick. Without them: the same GRUB, unsigned (Secure Boot off).
SB_KEYS=${NEXA_SB_KEYS:-}
EFI_FILES="BOOTX64.EFI"
if [ -n "$SB_KEYS" ] && [ -f "$SB_KEYS/nexa-sb.key" ] && [ -f "$SB_KEYS/nexa-sb.crt" ] && [ -f "$SB_KEYS/nexa-sb.cer" ] \
        && [ -f build/shim/shimx64.efi ] && [ -f build/shim/mmx64.efi ]; then
    sbsign --key "$SB_KEYS/nexa-sb.key" --cert "$SB_KEYS/nexa-sb.crt" --output "$STAGE/EFI/BOOT/grubx64.efi" "$STAGE/grub.efi" >/dev/null
    sbsign --key "$SB_KEYS/nexa-sb.key" --cert "$SB_KEYS/nexa-sb.crt" --output "$STAGE/boot/vmlinuz.signed" "$STAGE/boot/vmlinuz" >/dev/null
    mv "$STAGE/boot/vmlinuz.signed" "$STAGE/boot/vmlinuz"
    cp build/shim/shimx64.efi "$STAGE/EFI/BOOT/BOOTX64.EFI"
    cp build/shim/mmx64.efi "$STAGE/EFI/BOOT/mmx64.efi"
    cp "$SB_KEYS/nexa-sb.cer" "$STAGE/EFI/BOOT/ENROLL-THIS-KEY-NexaOS.cer"
    cp "$SB_KEYS/nexa-sb.cer" "$STAGE/ENROLL-THIS-KEY-NexaOS.cer"
    cat > "$STAGE/SECURE-BOOT-README.txt" << 'SBREADME_EOF'
NexaOS starts with Secure Boot ON.

The first time on each PC, a blue screen ("Shim UEFI key management")
appears instead of NexaOS. Do this once:

  1. Press a key, choose "Enroll key from disk".
  2. Choose this USB stick, then the file ENROLL-THIS-KEY-NexaOS.cer
     (inside EFI/BOOT if it isn't at the top).
  3. Choose "Continue", then "Yes", then "Reboot".

From then on this PC starts NexaOS with Secure Boot left on.

If the PC refuses the stick before that screen ("Secure Boot violation",
or the boot menu just returns), its firmware doesn't trust Microsoft's
third-party UEFI CA yet. Turn that on; it doesn't turn Secure Boot off:
  ThinkPad: F1 > Security > Secure Boot > "Allow Microsoft 3rd Party UEFI CA"
  Other PCs: "Third-party UEFI CA", "Microsoft UEFI CA" or similar.
Or just start the stick with Secure Boot off.

  NEVER choose "Clear All Secure Boot Keys", "Delete All Keys" or
  "Reset to Setup Mode". That removes Microsoft's Windows key too, and
  Windows then won't start (the boot menu just blinks and returns).

If that already happened: in the same menu choose "Restore Factory Keys"
("Reset to Default Keys", "Install Default Keys"), save and restart.
Have your BitLocker recovery key ready (aka.ms/myrecoverykey): Windows
may ask for it once. If Windows still won't start with Secure Boot on,
turn Secure Boot off, start Windows, install all updates, then turn
Secure Boot on again.

NexaOS checks this at every start and warns you on the desktop
(details: nexa-doctor firmware-keys --text in a terminal).
SBREADME_EOF
    EFI_FILES="BOOTX64.EFI grubx64.efi mmx64.efi ENROLL-THIS-KEY-NexaOS.cer"
    echo "[*] Secure Boot: shim (Microsoft-signed) + GRUB and kernel signed with the NexaOS key"
else
    mv "$STAGE/grub.efi" "$STAGE/EFI/BOOT/BOOTX64.EFI"
    echo "[!] Secure Boot: no NexaOS key or shim here (scripts/secureboot-key.sh, scripts/fetch-shim.sh); this ISO needs Secure Boot off."
fi
rm -f "$STAGE/grub.efi"

# Sign everything GRUB loads, so the enforcing GRUB above will boot it (and
# refuse a tampered copy). vmlinuz is signed here, AFTER any sbsign changed
# it. The .sig files ride on the ISO next to each file, where GRUB reads them.
if [ -n "$GV_ENFORCE" ]; then
    grub_sign "$STAGE/boot/grub/grub.cfg"
    grub_sign "$STAGE/boot/vmlinuz"
    for f in initramfs-core.cpio.gz initramfs-iwlwifi.cpio initramfs-sof.cpio; do
        [ -f "$STAGE/boot/$f" ] && grub_sign "$STAGE/boot/$f"
    done
    echo "[*] GRUB verification: the kernel, initramfs and grub.cfg are GPG-signed; a tampered kernel is refused at boot"
fi

# El Torito UEFI boot image: a small FAT filesystem holding the same binary.
EFI_IMG="$STAGE/boot/efiboot.img"
EFI_KB=$(( $(du -kc "$STAGE/EFI/BOOT"/* | tail -1 | cut -f1) + 1024 ))
mkfs.vfat -C "$EFI_IMG" "$EFI_KB" >/dev/null
mmd -i "$EFI_IMG" ::/EFI ::/EFI/BOOT
for f in $EFI_FILES; do
    mcopy -i "$EFI_IMG" "$STAGE/EFI/BOOT/$f" "::/EFI/BOOT/$f"
done
# MokManager browses this small partition on a stick written in DD mode.
[ -f "$STAGE/ENROLL-THIS-KEY-NexaOS.cer" ] && mcopy -i "$EFI_IMG" "$STAGE/ENROLL-THIS-KEY-NexaOS.cer" ::/ENROLL-THIS-KEY-NexaOS.cer

mkdir -p "$(dirname "$ISO_OUTPUT")"
rm -f "$ISO_OUTPUT"
xorriso -as mkisofs \
    -V "NEXAOS" \
    -J -joliet-long -r \
    -isohybrid-mbr /usr/lib/grub/i386-pc/boot_hybrid.img \
    -b boot/grub/bios.img \
    -c boot/grub/boot.cat \
    -no-emul-boot -boot-load-size 4 -boot-info-table --grub2-boot-info \
    -eltorito-alt-boot \
    -e boot/efiboot.img \
    -no-emul-boot -isohybrid-gpt-basdat \
    -o "$ISO_OUTPUT" \
    "$STAGE"

# As a disk or stick on a BIOS computer: the first sector (GRUB's) holds the
# address of bios.img. xorriso's --grub2-mbr would write it right but leaves
# out the partition list, which UEFI computers need to find the EFI image;
# -isohybrid-mbr keeps the list and writes the file's first sector, where
# GRUB wants the one 4 further on (after its CD loader).
lba=$(od -An -t u4 -j 432 -N 4 "$ISO_OUTPUT" | tr -d ' ')
file_lba=$(xorriso -indev "$ISO_OUTPUT" -find /boot/grub/bios.img -exec report_lba 2>/dev/null \
    | sed -n 's/^File data lba: *[0-9]* , *\([0-9]*\) ,.*/\1/p')
[ -n "$file_lba" ] && [ "$lba" = $((file_lba * 4)) ] || {
    echo "ERROR: the ISO's first sector doesn't point at bios.img ($lba, not $file_lba * 4)" >&2; exit 1; }
lba=$((lba + 4))
# shellcheck disable=SC2059
printf "$(printf '\\%03o\\%03o\\%03o\\%03o' $((lba & 255)) $((lba >> 8 & 255)) $((lba >> 16 & 255)) $((lba >> 24 & 255)))" \
    | dd of="$ISO_OUTPUT" bs=1 seek=432 conv=notrunc 2>/dev/null
[ "$(od -An -t u4 -j 432 -N 4 "$ISO_OUTPUT" | tr -d ' ')" = "$lba" ] || { echo "ERROR: couldn't set the ISO's first sector" >&2; exit 1; }

echo "[OK] ISO created: $ISO_OUTPUT ($(du -h "$ISO_OUTPUT" | cut -f1))"
