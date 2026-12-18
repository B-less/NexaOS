# NexaOS USB writer (Windows)

Writes a NexaOS ISO onto a USB stick so you can boot it on a real PC. Once
booted, NexaOS's own Installer puts NexaOS onto an internal disk — this tool
only prepares the bootable USB.

It is a raw image writer, like Rufus or balenaEtcher, but specialised for the
NexaOS hybrid ISO and built to **fail safely**.

## Use it

1. Download the ISO (`NexaOS-3.2.0.iso`) and, if you have it, the `SHA256SUMS`
   file next to it. If you only have `NexaOS-3.2.0.iso.xz`, decompress it first
   (7-Zip: right-click → 7-Zip → Extract Here).
2. Put `Write-NexaOS-USB.cmd` and `Write-NexaOS-USB.ps1` in the same folder
   (the ISO can be anywhere; by default the tool looks beside itself and in
   Downloads).
3. Plug in the USB stick (8 GB or larger). **Everything on it will be erased.**
4. Double-click **`Write-NexaOS-USB.cmd`** and approve the administrator
   prompt. Pick the disk from the list and follow the confirmations.

Prefer the command line? In an elevated PowerShell:

```powershell
.\Write-NexaOS-USB.ps1 -IsoPath C:\path\to\NexaOS-3.2.0.iso
```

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
- Lists disks with model, size, bus and kind; colours the Windows disk red.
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
