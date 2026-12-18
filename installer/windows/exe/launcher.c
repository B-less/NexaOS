/*
 * NexaOS-Installer.exe - a tiny native Windows launcher.
 *
 * It carries the PowerShell writer (Write-NexaOS-USB.ps1) inside it, drops it
 * to a temp file, and runs it elevated (the embedded manifest asks Windows for
 * Administrator, so double-clicking triggers the UAC prompt). The PowerShell
 * script does the real work: list disks and their volumes, verify the ISO,
 * erase the chosen disk and write + verify the image.
 *
 * Built with MinGW-w64 (see build-exe.sh). No .NET or other runtime is needed
 * on the user's PC.
 */

#include <windows.h>
#include <stdio.h>
#include <wchar.h>

#include "script_data.h"   /* kScript[], kScriptLen - generated from the .ps1 */

static void pause_exit(int code)
{
    fputws(L"\nPress Enter to close this window...", stdout);
    fflush(stdout);
    int c;
    while ((c = getwchar()) != L'\n' && c != WEOF) { /* drain the line */ }
    ExitProcess((UINT)code);
}

int wmain(int argc, wchar_t **argv)
{
    wchar_t tempDir[MAX_PATH];
    wchar_t scriptPath[MAX_PATH];
    wchar_t psPath[MAX_PATH];

    wprintf(L"NexaOS Installer - writes the NexaOS image to a disk you choose.\n");
    wprintf(L"This ERASES the disk you pick. Administrator rights are required.\n\n");

    /* Where to drop the script. */
    DWORD n = GetTempPathW(MAX_PATH, tempDir);
    if (n == 0 || n > MAX_PATH) {
        wprintf(L"ERROR: could not find the temp folder.\n");
        pause_exit(1);
    }
    swprintf(scriptPath, MAX_PATH, L"%sNexaOS-Writer-%lu.ps1", tempDir, GetCurrentProcessId());

    /* Write the embedded PowerShell script out verbatim. */
    HANDLE h = CreateFileW(scriptPath, GENERIC_WRITE, 0, NULL,
                           CREATE_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL);
    if (h == INVALID_HANDLE_VALUE) {
        wprintf(L"ERROR: could not create the temporary script (%lu).\n", GetLastError());
        pause_exit(1);
    }
    DWORD written = 0;
    BOOL ok = WriteFile(h, kScript, (DWORD)kScriptLen, &written, NULL);
    CloseHandle(h);
    if (!ok || written != (DWORD)kScriptLen) {
        wprintf(L"ERROR: could not write the temporary script.\n");
        DeleteFileW(scriptPath);
        pause_exit(1);
    }

    /* Resolve the real powershell.exe path rather than trusting PATH. */
    wchar_t winDir[MAX_PATH];
    if (GetWindowsDirectoryW(winDir, MAX_PATH) == 0) {
        wcscpy(winDir, L"C:\\Windows");
    }
    swprintf(psPath, MAX_PATH,
             L"%s\\System32\\WindowsPowerShell\\v1.0\\powershell.exe", winDir);

    /* Build the command line:
     *   "powershell.exe" -NoProfile -ExecutionPolicy Bypass -File "<script>"
     *   -AllowFixedDisk  <any args this exe was given>
     * -AllowFixedDisk is passed because the whole point here is to let you
     * choose an internal disk; the script still refuses the Windows disk and
     * still asks you to type a confirmation. */
    wchar_t cmd[8192];
    int off = swprintf(cmd, 8192,
        L"\"%s\" -NoProfile -ExecutionPolicy Bypass -File \"%s\" -AllowFixedDisk",
        psPath, scriptPath);

    for (int i = 1; i < argc && off > 0 && off < 7000; i++) {
        off += swprintf(cmd + off, 8192 - off, L" \"%s\"", argv[i]);
    }

    STARTUPINFOW si;
    PROCESS_INFORMATION pi;
    ZeroMemory(&si, sizeof(si));
    si.cb = sizeof(si);
    ZeroMemory(&pi, sizeof(pi));

    /* Share our (already-elevated) console so prompts and output appear here. */
    BOOL launched = CreateProcessW(psPath, cmd, NULL, NULL, TRUE,
                                   0, NULL, NULL, &si, &pi);
    if (!launched) {
        DWORD e = GetLastError();
        wprintf(L"ERROR: could not start PowerShell (%lu).\n", e);
        wprintf(L"Expected it at: %s\n", psPath);
        DeleteFileW(scriptPath);
        pause_exit(1);
    }

    WaitForSingleObject(pi.hProcess, INFINITE);
    DWORD exitCode = 1;
    GetExitCodeProcess(pi.hProcess, &exitCode);
    CloseHandle(pi.hThread);
    CloseHandle(pi.hProcess);

    DeleteFileW(scriptPath);

    pause_exit((int)exitCode);
    return (int)exitCode; /* not reached */
}
