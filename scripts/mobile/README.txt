NexaOS Mobile, a test version for QEMU
======================================

On Windows
1. Install QEMU: https://www.qemu.org/download/#windows (keep "aarch64" ticked).
2. Unzip everything into one folder.
3. Double-click start-nexaos-mobile.bat.
4. Wait. Your PC imitates a phone's processor, so the start takes a few
   minutes and everything is slower than on a phone.
5. At the lock screen, click it and press Enter: there is no password.

On Linux or a Mac: sh run-mobile.sh NexaOS-Mobile-3.2.0.qcow2

The mouse works as a finger. What you change is kept in the .qcow2 file;
to start fresh, unzip it again.

Not in this version: the Store has no phone apps yet, and the desktop is
still the PC's layout. QEMU can't show calls, the camera or battery life.
