# Updating NexaOS from inside NexaOS

Settings > Updates checks for a newer NexaOS, downloads it while you keep
working, and starts it at the next restart. Your files, settings, users,
passwords and Wi-Fi networks are kept. If the new version doesn't reach the
desktop twice in a row, NexaOS goes back to the one before by itself.

## One-time setup (repository owner)

Releases are signed with a key used only for updates. The release signing key
(`~/.config/nexaos-keys/`) is not involved and stays where it is.

1. On Windows, in PowerShell, make the key. Press Enter twice when it asks for
   a passphrase (the build server can't type one):

       ssh-keygen -t ed25519 -f "$HOME\nexaos-update"

2. Copy the private half:

       Get-Content "$HOME\nexaos-update" -Raw | Set-Clipboard

3. On GitHub: the repository > Settings > Secrets and variables > Actions >
   New repository secret. Name `UPDATE_SIGNING_KEY`, paste, save.
4. Keep `nexaos-update` somewhere safe and private. Anyone who has it, or who
   controls the GitHub account, can publish an update that installed systems
   accept. If it's lost, a new key only reaches a system by writing its disk
   again with the installer.

Optionally commit the public half (`nexaos-update.pub`) as
`assets/update-key.pub`: a build then fails if the secret ever doesn't match.

## Publishing an update

GitHub > Actions > Build ISO > Run workflow: pick the branch and **pc** or
**phone**, tick **Publish as an update**, write what's new, Run. About an hour
later (20 minutes for the phone) the release is up and installed systems offer
it.

## The first install

A system can only update itself if it was written from an image built with the
key, so write the disk **once more** with the NexaOS installer (this erases
it: copy your files off first). Use the `.iso.xz` from the release. Then:

1. Settings > System > Keep my files on this disk (updates are saved there).
2. Later: Settings > Updates > Check for a new NexaOS.

It works whether the computer starts NexaOS in UEFI mode or in the old BIOS
mode, on a disk written with an ISO whose start menu is GRUB in both (it has
`boot/grub/bios.img`). A stick that Rufus made in ISO mode starts through
isolinux on BIOS computers, which can't start updates; Settings says so.

## Phones

The same, with these differences:

- The phone image has its saved-files partition from the start: there is
  nothing to turn on. The first image that can update itself is the first one
  built after `UPDATE_SIGNING_KEY` was set; use its `.qcow2` once in place of
  the old one (what was saved in the old one stays in the old one).
- A phone release is `NexaOS-Mobile-*.iso.xz` in a release of its own, with
  `"for": "phone"` in its description. Phones and PCs refuse each other's.
  GitHub's "latest" release is always the PC's, so phones look for the newest
  description in the release named `phone`, which the workflow keeps up to
  date.
- The start menu is `scripts/mobile/grub.cfg`; the disk is made by
  `scripts/mobile-disk.sh`.

## How it works

- A release has `NexaOS-*.iso.xz`, `manifest.json` (version, build number,
  sizes and SHA-256 sums) and `manifest.json.sig` (`ssh-keygen -Y sign`,
  namespace `nexaos-update`). `nexa-update` checks the signature against
  `/usr/share/nexaos/update-keys/allowed_signers`, built into the image,
  before downloading anything the manifest names, then checks the download.
  Only a higher build number is installed.
- The ISO is saved as `nexaos/updates/NexaOS-<build>.iso` on the saved-files
  partition. Nothing on the boot part of the disk is rewritten, so a power cut
  during a download changes nothing about how the computer starts.
- The installed boot menu (GRUB) reads `nexaos/updates/grubenv`, loop-mounts
  the ISO and starts its kernel. `nexa_state` goes new, try1, try2, failed;
  the desktop marks it good 30 seconds after it starts.
- The initramfs takes the system from the same ISO. Each image has its own
  layer of saved system changes; `nexa-update layers` starts a new one with
  what you set up carried into it and keeps the old one for going back.
  Packages you added with apk are listed in Settings > Updates to install
  again. Changes made by hand to other system files stay with the old version.
- The boot menu on the disk is the one the installer wrote. A newer image's
  menu runs under it, so it may only use GRUB modules built into that one.

Holding Shift while starting shows the menu, with the installed version and
the update before the current one.

## Testing

`sh scripts/test-update-boot.sh` boots a UEFI virtual machine (BIOS
with `MODE=bios`; an ARM phone, seven times, with `MODE=phone`) eight times
through install, rollback, confirm and starting without saved files, with the real kernel, initramfs, boot
menu and updater around a tiny stand-in system.
