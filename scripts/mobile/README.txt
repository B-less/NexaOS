NexaOS Mobile, a test version for QEMU
======================================

On Windows
1. Install QEMU: https://www.qemu.org/download/#windows (keep "aarch64" ticked).
2. Unzip everything into one folder.
3. Double-click start-nexaos-mobile.bat.
4. Wait. Your PC imitates a phone's processor, so the start takes a few
   minutes and everything is slower than on a phone.
5. At the lock screen, hold the mouse button and slide up. No password.

On Linux or a Mac: sh run-mobile.sh NexaOS-Mobile-3.2.0.qcow2

The mouse works as a finger: hold its button and move.
  Slide up on the lock screen          opens the phone
  Tap a hexagon                        starts that app
  Hold a hexagon                       keep it at the top, or close the app
  Drag the home up or down             more apps
  Just type, or tap the search box     find an app, or ask Nexa AI
The white half hexagon at the bottom is the Cell:
  Tap it                               home
  Slide up from it                     the open apps (throw one up to close it)
  Slide left or right on it            the next app
  Hold it                              Nexa AI
The keyboard key beside it shows and hides the on-screen keyboard; it doesn't
come up by itself yet. Your PC's own keyboard works too.
Pull the line at the top down for quick settings and notifications.

What you change is kept in the .qcow2 file; to start fresh, unzip it again.

Not in this version: the Store has no phone apps yet, and some apps still
have their PC layout inside. QEMU can't show calls, the camera or battery
life.
