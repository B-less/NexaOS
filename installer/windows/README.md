# NexaOS disk writer (Windows)

Writes a NexaOS ISO onto a disk — a USB stick **or** an internal disk — so you
can boot it on a real PC. Once booted, NexaOS's own Installer puts NexaOS onto
an internal disk. This tool prepares the bootable disk; there is no installer
that runs inside Windows.

It is a raw image writer, like Rufus or balenaEtcher, but specialised for the
NexaOS hybrid ISO and built to **fail safely**.

## Three ways to run it

All three do the same thing; pick whichever suits you.

1. **`NexaOS-Installer.exe`** — a single native Windows program (no .NET or
   anything else to install). Double-click it, approve the administrator
   prompt, and follow the on-screen list. Build it from source with
   `installer/windows/exe/build-exe.sh`, or use a copy provided to you.
2. **`Write-NexaOS-USB.cmd`** — double-click; it asks for administrator and
   runs the PowerShell writer. Needs `Write-NexaOS-USB.ps1` beside it.
3. **PowerShell directly**, in an elevated window:
   ```powershell
   .\Write-NexaOS-USB.ps1 -IsoPath C:\path\to\NexaOS-3.2.0.iso
   ```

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
3. Changes are not saved yet. To make it permanent on that disk, open
   **Settings → System → make this persistent**. NexaOS creates a
   `NEXA_PERSIST` partition in the free space of the same disk, and from then
   on your files and settings are kept across reboots. Windows is never
   touched.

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

- Runs only on Windows, only as Administrator, only with the Storage module.
- The ISO exists, is readable, is a plain `.iso` (not `.xz`), and is big enough.
- The ISO's SHA-256 matches, when a checksum is available — **aborts before
  writing** if not.
- Lists disks with model, size, bus, kind **and their volumes (drive letters
  and labels)**; colours the Windows disk red.
- **Never** targets the system/boot disk, and re-checks that right before
  erasing. Only offers removable disks unless you pass `-AllowFixedDisk`.
- Refuses a disk smaller than the ISO, and handles write-protected disks.
- Requires a typed `ERASE <n>` confirmation (unless `-Yes`), showing the drive
  letters that will be lost.
- Takes the disk offline for exclusive access, pads the final write to the
  sector size, flushes to hardware, then **reads the disk back and compares
  SHA-256 to the ISO** — a failed verify is reported loudly.
- On any error it tries to bring the disk back online rather than leave it
  stuck offline.

## After writing

Windows doesn't understand the hybrid-ISO filesystem, so it may say
**"You need to format the disk"** — click **Cancel**; the stick is fine and
bootable. Eject it, then boot the PC from it (usually F12/F9/Esc at power-on).
At the lock screen press **Enter** (the live system has no password) and open
the **Installer** to install NexaOS onto an internal disk.
