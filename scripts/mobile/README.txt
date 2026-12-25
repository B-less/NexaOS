NexaOS Mobile, a test version for QEMU
======================================

On Windows
1. Install QEMU: https://www.qemu.org/download/#windows (keep "aarch64" ticked).
   One from MSYS2 (pacman) is found too.
2. Unzip everything into one folder.
3. Double-click start-nexaos-mobile.bat.
4. Wait. Your PC imitates a phone's processor, so the start takes a few
   minutes and everything is slower than on a phone.
5. At the lock screen, hold the mouse button and slide up. No password.
If QEMU stops, the black window says why; nexaos-mobile-log.txt has it too.

On Linux or a Mac: sh run-mobile.sh NexaOS-Mobile-3.2.0.qcow2

The mouse works as a finger: hold its button and move.
  Slide up on the lock screen          opens the phone
  Tap an icon                          starts that app
  Hold an icon                         choose the icon size, keep it at the
                                       front, or close the app
  Swipe the home sideways              more apps
  Pull the home down                   quick settings and notifications
  Tap the hexagon in the dock          find an app (or just type)
  Hold the hexagon                     Nexa AI
The bar at the bottom edge:
  Tap it                               home
  Slide up from it                     the open apps (throw one up to close it)
  Slide left or right on it            the next app
  Hold it                              Nexa AI
The keyboard opens when you tap where you can write; tap beside it to put it
away. Your PC's own keyboard works too.
In an app, pull down from the top edge for quick settings.

What you change is kept in the .qcow2 file; to start fresh, unzip it again.
Settings > Updates installs a newer NexaOS and keeps your files.

In an app: drag anywhere to scroll, drag a row of buttons sideways to see
the rest, and use the arrow at the top left to go back.

Settings has what a phone needs: airplane mode, the home's icon size and sky,
a PIN, battery saver, storage, the keyboard's size and alphabets. In QEMU,
Brightness, Battery, Wi-Fi and Bluetooth say that there is nothing to set.

The phone's own apps: Phone, Contacts, Messages, Clock, Calendar, Camera,
Recorder and Weather. QEMU has no SIM and no camera, so Phone, Messages and
Camera open but say that; the others work. Alarms ring with the Clock closed.

Not in this version: the Store has no phone apps yet. QEMU can't show calls,
the camera or battery life.
