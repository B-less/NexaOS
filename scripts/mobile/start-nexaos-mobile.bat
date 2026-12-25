@echo off
rem Starts NexaOS Mobile in QEMU on Windows. Keep this file in the same folder
rem as NexaOS-Mobile-*.qcow2. QEMU for Windows: https://www.qemu.org/download/
setlocal
cd /d "%~dp0"

rem QEMU's own installer, then MSYS2 (pacman), then wherever PATH finds it.
set "QEMU="
for %%D in ("%ProgramFiles%\qemu" "C:\msys64\ucrt64\bin" "C:\msys64\mingw64\bin" "C:\msys64\clang64\bin") do (
    if not defined QEMU if exist "%%~D\qemu-system-aarch64.exe" set "QEMU=%%~D"
)
if not defined QEMU for %%Q in (qemu-system-aarch64.exe) do if not "%%~$PATH:Q"=="" set "QEMU=%%~dp$PATH:Q"
if not defined QEMU (
    echo QEMU isn't installed. Get it from https://www.qemu.org/download/#windows
    echo and keep "aarch64" ticked in its installer. Then start this file again.
    pause
    exit /b 1
)
set "FIRMWARE="
for %%F in ("%QEMU%\share\edk2-aarch64-code.fd" "%QEMU%\..\share\qemu\edk2-aarch64-code.fd" "%QEMU%\..\share\edk2-aarch64-code.fd") do (
    if not defined FIRMWARE if exist "%%~F" set "FIRMWARE=%%~fF"
)
if not defined FIRMWARE (
    echo QEMU is in %QEMU%
    echo but its ARM start-up firmware, edk2-aarch64-code.fd, is missing.
    echo Install QEMU from https://www.qemu.org/download/#windows with everything ticked.
    pause
    exit /b 1
)
rem Not every QEMU has the GTK window.
set "WINDOW=sdl"
"%QEMU%\qemu-system-aarch64.exe" -display help 2>nul | findstr /b /c:"gtk" >nul && set "WINDOW=gtk,zoom-to-fit=on"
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
set "LOG=%~dp0nexaos-mobile-log.txt"
if exist "%LOG%" del "%LOG%"
call :phone
rem A crash ends with a negative number, so any number but 0 is an error.
if not "%CODE%"=="0" if not "%WINDOW%"=="sdl" (
    echo.
    echo QEMU stopped with error %CODE%. Trying once more with a simpler window...
    set "WINDOW=sdl"
    call :phone
)
echo.
if "%CODE%"=="0" (
    echo NexaOS Mobile has ended.
) else (
    echo QEMU stopped with error %CODE%. It said:
    type "%LOG%"
    echo.
    echo This is also in nexaos-mobile-log.txt, next to this file.
)
pause
exit /b

:phone
"%QEMU%\qemu-system-aarch64.exe" -M virt -accel tcg,thread=multi -cpu cortex-a76 -smp 4 -m 3G ^
    -bios "%FIRMWARE%" -drive "file=%IMAGE%,if=none,id=disk,format=qcow2" -device virtio-blk-pci,drive=disk ^
    -device virtio-gpu-pci,xres=720,yres=1440 -device virtio-keyboard-pci -device virtio-tablet-pci ^
    -device virtio-rng-pci -nic user,model=virtio-net-pci -display %WINDOW% -name "NexaOS Mobile" 2>>"%LOG%"
set "CODE=%ERRORLEVEL%"
>>"%LOG%" echo Ended with %CODE%, window %WINDOW%, QEMU in %QEMU%
exit /b
