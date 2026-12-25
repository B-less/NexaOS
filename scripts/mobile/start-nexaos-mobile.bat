@echo off
rem Starts NexaOS Mobile in QEMU on Windows. Keep this file in the same folder
rem as NexaOS-Mobile-*.qcow2. QEMU for Windows: https://www.qemu.org/download/
setlocal
cd /d "%~dp0"

set "QEMU=%ProgramFiles%\qemu"
if not exist "%QEMU%\qemu-system-aarch64.exe" for %%Q in (qemu-system-aarch64.exe) do set "QEMU=%%~dp$PATH:Q"
if not exist "%QEMU%\qemu-system-aarch64.exe" (
    echo QEMU isn't installed. Get it from https://www.qemu.org/download/#windows
    echo and keep "aarch64" ticked in its installer. Then start this file again.
    pause
    exit /b 1
)
set "FIRMWARE=%QEMU%\share\edk2-aarch64-code.fd"
if not exist "%FIRMWARE%" (
    echo QEMU's ARM start-up firmware is missing: %FIRMWARE%
    echo Install QEMU again with everything ticked.
    pause
    exit /b 1
)
set "IMAGE="
for %%F in (NexaOS-Mobile-*.qcow2) do set "IMAGE=%%F"
if not defined IMAGE (
    echo NexaOS-Mobile-....qcow2 isn't in this folder. Unzip everything first.
    pause
    exit /b 1
)

echo Starting %IMAGE%
echo Your PC is pretending to be a phone's processor, so this is slow:
echo the first start can take 10 minutes or more. Leave the window open.
"%QEMU%\qemu-system-aarch64.exe" -M virt -accel tcg,thread=multi -cpu cortex-a76 -smp 4 -m 3G ^
    -bios "%FIRMWARE%" -drive "file=%IMAGE%,if=none,id=disk,format=qcow2" -device virtio-blk-pci,drive=disk ^
    -device virtio-gpu-pci,xres=720,yres=1440 -device virtio-keyboard-pci -device virtio-tablet-pci ^
    -device virtio-rng-pci -nic user,model=virtio-net-pci -display gtk,zoom-to-fit=on -name "NexaOS Mobile"
if errorlevel 1 pause
