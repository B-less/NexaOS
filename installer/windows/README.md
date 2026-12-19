# NexaOS disk writer (Windows)

Writes a NexaOS ISO onto a disk — a USB stick **or** an internal disk — so you
can boot it on a real PC. Once booted, NexaOS's own Installer puts NexaOS onto
an internal disk. This tool prepares the bootable disk; there is no installer
that runs inside Windows.

It is a raw image writer, like Rufus or balenaEtcher, but specialised for the
NexaOS hybrid ISO and built to **fail safely**.

## Ways to run it

All of these do the same thing; pick whichever suits you. The graphical app is
the easiest.

1. **`NexaOS-Installer.exe` (graphical app)** — built from
   `installer/windows/gui/build-gui.sh`. A single native Windows program: no
   .NET, no PowerShell, nothing else to install. It reads and writes disks with
   Windows' own disk functions, so **every physical disk is listed** — USB
   sticks, internal SATA/NVMe disks, and empty or never-initialised disks —
   with its model, size, connection, **volumes (drive letters, labels,
   filesystems)** and a status. Double-click it, approve the administrator
   prompt, pick the ISO (it finds `NexaOS-*.iso` beside the app or in
   Downloads by itself), click the disk, click **Write NexaOS**. A progress bar
   (with speed and time left), a log and a **Cancel** button show what is
   happening; it confirms before erasing (twice for an internal disk) and
   verifies the write byte-for-byte when done.
2. **`NexaOS-Installer.exe` (console version)** — built from
   `installer/windows/exe/build-exe.sh`. Same checks, text prompts instead of
   a window. Good as a fallback.
3. **`Write-NexaOS-USB.cmd`** — double-click; it asks for administrator and
   runs the PowerShell writer. Needs `Write-NexaOS-USB.ps1` beside it.
4. **PowerShell directly**, in an elevated window:
   ```powershell
   .\Write-NexaOS-USB.ps1 -IsoPath C:\path\to\NexaOS-3.2.0.iso
   ```

The graphical and console apps run the writer with `-AllowFixedDisk` so you can
choose an **internal** disk (the Windows disk is still refused and you still
confirm before anything is erased).

The `.exe` and the `.cmd` both pick the ISO automatically if a `NexaOS-*.iso`
sits next to them or in your Downloads folder; otherwise pass `-IsoPath`.

The `.exe` runs with `-AllowFixedDisk` so you can choose an **internal** disk
(it still refuses the Windows disk and still asks you to type a confirmation).

## Before you start

1. Download the ISO (`NexaOS-3.2.0.iso`) and, if you have it, the `SHA256SUMS`
   file next to it. If you only have `NexaOS-3.2.0.iso.xz`, decompress it first
   (7-Zip: right-click → 7-Zip → Extract Here).
2. Decide the target disk. The tool lists every disk **with its volumes
   (drive letters and labels)** so you can tell them apart; an empty spare disk
   shows `volumes: (none - empty/uninitialized disk)`.
3. **Everything on the disk you pick will be erased.**

## Installing onto an internal disk with no USB stick

If you have a spare, empty internal disk and want NexaOS there while keeping
Windows on its own disk:

1. Run the tool and choose the **spare** disk (check the volumes shown so you
   don't pick the Windows disk — it is blocked anyway, and shown in red).
2. Reboot and pick that disk in your PC's boot menu (often F12/F9/Esc at
   power-on). NexaOS starts as a live system.
3. Changes are not saved yet. To keep them on that disk, open
   **Settings → System → Keep my files on this disk** and restart. NexaOS
   creates a `NEXA_PERSIST` partition in the free space of the same disk
   (up to 2 TB of it — the most the image's partition table can describe), and
   from then on your files, settings, Wi-Fi networks and apps are kept across
   reboots. Windows is never touched. Writing a newer NexaOS to the disk later
   keeps your home folder only if you write it the same way and the
   `NEXA_PERSIST` partition is left in place — the Windows installer erases the
   whole disk, so copy your files off first.

This is tested in QEMU on every kind of disk: `scripts/test-persistence.py
--bus nvme` (and `--bus sata`) writes the ISO to an internal disk, boots it,
turns on "Keep my files", and checks that a file and a system change survive
two restarts.

A USB stick is still the simplest route if you can get one (even 8 GB): write
to the USB, boot it, then use the Installer to install onto the internal disk.

### Options

| Option | Meaning |
|---|---|
| `-IsoPath <file>` | The ISO to write. Omitted → newest `NexaOS-*.iso` beside the script or in Downloads. |
| `-DiskNumber <n>` | Target disk number. Omitted → you are shown the disks and asked. |
| `-Sha256 <hex>` | Expected ISO checksum. Omitted → read from a `SHA256SUMS` file next to the ISO if present. |
| `-AllowFixedDisk` | Allow choosing a non-removable disk (still never the Windows disk). Dangerous. |
| `-SkipVerify` | Skip the read-back verification (not recommended). |
| `-Yes` | Skip the typed confirmation (for scripts). The Windows disk is still refused. |

## What it checks (so it can't quietly do the wrong thing)

The graphical app:

- Warns if it is not running as administrator.
- The ISO exists, is readable, is a real ISO image (checks the ISO 9660
  signature), is not a still-compressed `.xz`, and is not a truncated download.
- The ISO's SHA-256 matches `SHA256SUMS` beside it, when present — **stops
  before writing anything** if not.
- **Never** writes to the disk Windows runs from (found three different ways;
  if it cannot be found at all, every internal disk is blocked to be safe), to
  the disk holding Windows' boot files (its EFI/system partition, which can be
  on a *different* disk if Windows was installed with both connected), or to
  the disk the ISO itself is stored on. Both are re-checked the moment
  before erasing.
- Refuses a disk smaller than the image, and a disk that was swapped or
  unplugged since the list was made.
- Locks and dismounts the disk's volumes (and the disk itself) so nothing
  else is writing to it, and names the volume and program to close if one is
  in use. Writes the start of the disk (the new partition table) last, so
  Windows can't mount NexaOS's partitions half-way, and retries a write that
  Windows blocks because it mounted something again.
- Clears a disk's "offline"/"read-only" flags for the write (not
  permanently), removes the old partition table including the backup GPT at
  the end of the disk, writes with sector-aligned, unbuffered I/O, flushes,
  then **reads the whole image back and compares it byte-for-byte**, reporting
  the first differing byte if the disk is faulty.
- Plain-English messages for write-protected disks, disks in use, unplugged
  disks and hardware read/write errors.
- Asks before quitting while writing, and never leaves volumes locked.

The console and PowerShell versions run the same kind of checks through
Windows' Storage module (only removable disks unless `-AllowFixedDisk`; typed
`ERASE <n>` confirmation unless `-Yes`; SHA-256 read-back verify).

The graphical app is tested under Wine on every change
(`gui/test-gui-wine.sh`, run by the "Build Windows tools" workflow): it writes
a test ISO to a file-backed test disk and verifies it, and must refuse a
wrong checksum, a disk that is too small, a `.xz` file and a non-ISO file
without writing anything.

## If writing fails with "Access is denied"

The app runs as administrator and locks the disk's volumes, so this means
something else in Windows blocked the raw write. The log says which:

- **Controlled folder access is on** (Windows Security's ransomware
  protection blocks unknown programs from writing to disks). Open Windows
  Security → Virus & threat protection → Manage ransomware protection →
  *Allow an app through Controlled folder access* → *Add an allowed app* →
  choose `NexaOS-Installer.exe`, then click **Write NexaOS** again. Or turn
  Controlled folder access off just while writing.
- **Otherwise** it is usually antivirus software guarding disks' boot
  sectors (look for "MBR", "boot sector" or "ransomware" protection and allow
  the app), or a program still using the disk. You can also open Disk
  Management, right-click each volume on that disk → *Delete Volume*, and
  try again.

A failed write leaves the chosen disk blank ("not initialized" in Disk
Management); nothing on any other disk is touched. Just write again.

## After writing

Windows doesn't understand the hybrid-ISO filesystem, so it may say
**"You need to format the disk"** — click **Cancel**; the stick is fine and
bootable. Eject it, then boot the PC from it (usually F12/F9/Esc at power-on).
At the lock screen press **Enter** (the live system has no password) and open
the **Installer** to install NexaOS onto an internal disk.
