/*
 * NexaOS Installer - a small native Win32 GUI (no .NET / no runtime needed).
 *
 * It presents a window: pick the NexaOS ISO, pick a disk from a list that
 * shows each disk's volumes (so you can recognise your spare disk), then
 * Write. The real work is done by the bundled PowerShell writer
 * (Write-NexaOS-USB.ps1), which this app carries inside itself, drops to a
 * temp file and runs with -Porcelain so its STATUS/PROGRESS/DONE/ERR lines
 * drive the progress bar and log. The embedded manifest asks Windows for
 * Administrator, so launching it triggers the UAC prompt.
 *
 * Built with MinGW-w64 (see build-gui.sh).
 */

#ifndef UNICODE
#define UNICODE
#endif
#ifndef _UNICODE
#define _UNICODE
#endif

#include <windows.h>
#include <commctrl.h>
#include <commdlg.h>
#include <shlobj.h>
#include <stdio.h>
#include <string.h>

#include "script_data.h"   /* kScript[], kScriptLen - generated from the .ps1 */

#define IDC_ISO       1001
#define IDC_BROWSE    1002
#define IDC_LIST      1003
#define IDC_REFRESH   1004
#define IDC_WRITE     1005
#define IDC_PROGRESS  1006
#define IDC_STATUS    1007
#define IDC_LOG       1008

#define WM_APP_LINE     (WM_APP + 1)   /* lParam = char* line (freed by UI) */
#define WM_APP_FINISHED (WM_APP + 2)   /* wParam = exit code */

#define MAX_DISKS 64

static HWND g_main, g_iso, g_list, g_write, g_refresh, g_browse, g_prog, g_status, g_log;
static HINSTANCE g_inst;
static wchar_t g_scriptPath[MAX_PATH];
static wchar_t g_psPath[MAX_PATH];
static int  g_diskNumber[MAX_DISKS];
static int  g_diskProtected[MAX_DISKS];
static int  g_diskCount = 0;
static volatile LONG g_busy = 0;

/* ---- helpers ---------------------------------------------------------- */

static void log_appendW(const wchar_t *s) {
    int len = GetWindowTextLengthW(g_log);
    SendMessageW(g_log, EM_SETSEL, len, len);
    SendMessageW(g_log, EM_REPLACESEL, FALSE, (LPARAM)s);
    SendMessageW(g_log, EM_REPLACESEL, FALSE, (LPARAM)L"\r\n");
}

static void log_appendA(const char *s) {
    wchar_t w[2048];
    MultiByteToWideChar(CP_UTF8, 0, s, -1, w, 2048);
    log_appendW(w);
}

static void set_status(const wchar_t *s) { SetWindowTextW(g_status, s); }

/* Resolve <windir>\System32\...\powershell.exe once. */
static void resolve_powershell(void) {
    wchar_t win[MAX_PATH];
    if (GetWindowsDirectoryW(win, MAX_PATH) == 0) wcscpy(win, L"C:\\Windows");
    swprintf(g_psPath, MAX_PATH,
             L"%s\\System32\\WindowsPowerShell\\v1.0\\powershell.exe", win);
}

/* Drop the embedded script to %TEMP%\NexaOS-Writer-<pid>.ps1 (once). */
static BOOL drop_script(void) {
    wchar_t tmp[MAX_PATH];
    DWORD n = GetTempPathW(MAX_PATH, tmp);
    if (n == 0 || n > MAX_PATH) return FALSE;
    swprintf(g_scriptPath, MAX_PATH, L"%sNexaOS-Writer-%lu.ps1", tmp, GetCurrentProcessId());
    HANDLE h = CreateFileW(g_scriptPath, GENERIC_WRITE, 0, NULL,
                           CREATE_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL);
    if (h == INVALID_HANDLE_VALUE) return FALSE;
    DWORD wr = 0;
    BOOL ok = WriteFile(h, kScript, (DWORD)kScriptLen, &wr, NULL);
    CloseHandle(h);
    return ok && wr == (DWORD)kScriptLen;
}

/* Run PowerShell with the given extra args; capture all stdout into a
 * caller-freed UTF-8 buffer. Returns NULL on failure. Used for -ListLines. */
static char *run_ps_capture(const wchar_t *extraArgs) {
    SECURITY_ATTRIBUTES sa = { sizeof(sa), NULL, TRUE };
    HANDLE rd = NULL, wr = NULL;
    if (!CreatePipe(&rd, &wr, &sa, 0)) return NULL;
    SetHandleInformation(rd, HANDLE_FLAG_INHERIT, 0);

    wchar_t cmd[4096];
    swprintf(cmd, 4096,
        L"\"%s\" -NoProfile -ExecutionPolicy Bypass -File \"%s\" %s",
        g_psPath, g_scriptPath, extraArgs);

    STARTUPINFOW si; PROCESS_INFORMATION pi;
    ZeroMemory(&si, sizeof(si)); si.cb = sizeof(si);
    si.dwFlags = STARTF_USESTDHANDLES;
    si.hStdOutput = wr; si.hStdError = wr; si.hStdInput = NULL;
    ZeroMemory(&pi, sizeof(pi));

    if (!CreateProcessW(g_psPath, cmd, NULL, NULL, TRUE,
                        CREATE_NO_WINDOW, NULL, NULL, &si, &pi)) {
        CloseHandle(rd); CloseHandle(wr); return NULL;
    }
    CloseHandle(wr);

    size_t cap = 65536, len = 0;
    char *buf = (char*)malloc(cap);
    if (!buf) { CloseHandle(rd); CloseHandle(pi.hProcess); CloseHandle(pi.hThread); return NULL; }
    for (;;) {
        if (len + 4096 + 1 > cap) { cap *= 2; char *nb = (char*)realloc(buf, cap); if (!nb) break; buf = nb; }
        DWORD got = 0;
        if (!ReadFile(rd, buf + len, 4096, &got, NULL) || got == 0) break;
        len += got;
    }
    buf[len] = 0;
    CloseHandle(rd);
    WaitForSingleObject(pi.hProcess, INFINITE);
    CloseHandle(pi.hProcess); CloseHandle(pi.hThread);
    return buf;
}

/* ---- disk list -------------------------------------------------------- */

static void add_list_columns(void) {
    LVCOLUMNW c; ZeroMemory(&c, sizeof(c));
    c.mask = LVCF_TEXT | LVCF_WIDTH | LVCF_SUBITEM;
    struct { const wchar_t *t; int w; } cols[] = {
        { L"#", 36 }, { L"Model", 180 }, { L"Size", 90 },
        { L"Kind", 80 }, { L"Volumes", 360 }
    };
    for (int i = 0; i < 5; i++) { c.iSubItem = i; c.pszText = (LPWSTR)cols[i].t; c.cx = cols[i].w; ListView_InsertColumn(g_list, i, &c); }
}

static void fmt_size(long long b, wchar_t *out, int n) {
    double v = (double)b;
    if (v >= 1099511627776.0) swprintf(out, n, L"%.2f TB", v/1099511627776.0);
    else if (v >= 1073741824.0) swprintf(out, n, L"%.2f GB", v/1073741824.0);
    else if (v >= 1048576.0) swprintf(out, n, L"%.0f MB", v/1048576.0);
    else swprintf(out, n, L"%lld B", b);
}

static void refresh_disks(void) {
    ListView_DeleteAllItems(g_list);
    g_diskCount = 0;
    set_status(L"Scanning disks...");
    char *out = run_ps_capture(L"-ListLines");
    if (!out) { set_status(L"Could not list disks."); return; }

    char *line = out, *nl;
    while (line && *line) {
        nl = strchr(line, '\n');
        if (nl) *nl = 0;
        char *cr = strchr(line, '\r'); if (cr) *cr = 0;
        if (strncmp(line, "DISK|", 5) == 0 && g_diskCount < MAX_DISKS) {
            /* DISK|num|model|size|bus|rem|prot|ro|volumes */
            char *f[9]; int nf = 0; char *p = line;
            while (nf < 9) { f[nf++] = p; char *bar = strchr(p, '|'); if (!bar) break; *bar = 0; p = bar + 1; }
            if (nf >= 8) {
                int num = atoi(f[1]);
                long long size = _atoi64(f[3]);
                int rem = atoi(f[5]);
                int prot = atoi(f[6]);
                const char *vols = (nf >= 9) ? f[8] : "";
                wchar_t wnum[16], wmodel[256], wsize[32], wkind[32], wvol[1024];
                swprintf(wnum, 16, L"%d", num);
                MultiByteToWideChar(CP_UTF8, 0, f[2], -1, wmodel, 256);
                fmt_size(size, wsize, 32);
                wcscpy(wkind, prot ? L"WINDOWS" : (rem ? L"removable" : L"fixed"));
                if (vols[0]) MultiByteToWideChar(CP_UTF8, 0, vols, -1, wvol, 1024);
                else wcscpy(wvol, L"(empty - no volumes)");

                LVITEMW it; ZeroMemory(&it, sizeof(it));
                it.mask = LVIF_TEXT; it.iItem = g_diskCount; it.iSubItem = 0; it.pszText = wnum;
                int row = ListView_InsertItem(g_list, &it);
                ListView_SetItemText(g_list, row, 1, wmodel);
                ListView_SetItemText(g_list, row, 2, wsize);
                ListView_SetItemText(g_list, row, 3, wkind);
                ListView_SetItemText(g_list, row, 4, wvol);
                g_diskNumber[g_diskCount] = num;
                g_diskProtected[g_diskCount] = prot;
                g_diskCount++;
            }
        }
        if (!nl) break;
        line = nl + 1;
    }
    free(out);
    set_status(g_diskCount ? L"Pick the disk to write to, then Write NexaOS." : L"No disks found.");
}

/* Try to find a NexaOS ISO next to the .exe; prefill the ISO box if found. */
static void autodetect_iso(void) {
    wchar_t exe[MAX_PATH]; GetModuleFileNameW(NULL, exe, MAX_PATH);
    wchar_t *slash = wcsrchr(exe, L'\\'); if (slash) *(slash+1) = 0;
    wchar_t pat[MAX_PATH]; swprintf(pat, MAX_PATH, L"%sNexaOS-*.iso", exe);
    WIN32_FIND_DATAW fd; HANDLE h = FindFirstFileW(pat, &fd);
    if (h != INVALID_HANDLE_VALUE) {
        wchar_t full[MAX_PATH]; swprintf(full, MAX_PATH, L"%s%s", exe, fd.cFileName);
        SetWindowTextW(g_iso, full);
        FindClose(h);
    }
}

static void browse_iso(void) {
    wchar_t file[MAX_PATH] = L"";
    OPENFILENAMEW ofn; ZeroMemory(&ofn, sizeof(ofn));
    ofn.lStructSize = sizeof(ofn); ofn.hwndOwner = g_main;
    ofn.lpstrFilter = L"ISO images\0*.iso\0All files\0*.*\0";
    ofn.lpstrFile = file; ofn.nMaxFile = MAX_PATH;
    ofn.lpstrTitle = L"Choose the NexaOS ISO";
    ofn.Flags = OFN_FILEMUSTEXIST | OFN_PATHMUSTEXIST;
    if (GetOpenFileNameW(&ofn)) SetWindowTextW(g_iso, file);
}

/* ---- write worker ----------------------------------------------------- */

typedef struct { wchar_t cmd[8192]; } WriteArgs;

static DWORD WINAPI write_thread(LPVOID param) {
    WriteArgs *wa = (WriteArgs*)param;
    SECURITY_ATTRIBUTES sa = { sizeof(sa), NULL, TRUE };
    HANDLE rd = NULL, wr = NULL;
    if (!CreatePipe(&rd, &wr, &sa, 0)) { PostMessage(g_main, WM_APP_FINISHED, 1, 0); free(wa); return 1; }
    SetHandleInformation(rd, HANDLE_FLAG_INHERIT, 0);

    STARTUPINFOW si; PROCESS_INFORMATION pi;
    ZeroMemory(&si, sizeof(si)); si.cb = sizeof(si);
    si.dwFlags = STARTF_USESTDHANDLES;
    si.hStdOutput = wr; si.hStdError = wr; si.hStdInput = NULL;
    ZeroMemory(&pi, sizeof(pi));

    if (!CreateProcessW(g_psPath, wa->cmd, NULL, NULL, TRUE,
                        CREATE_NO_WINDOW, NULL, NULL, &si, &pi)) {
        CloseHandle(rd); CloseHandle(wr); PostMessage(g_main, WM_APP_FINISHED, 1, 0); free(wa); return 1;
    }
    CloseHandle(wr);

    char acc[8192]; size_t accLen = 0; char chunk[4096];
    for (;;) {
        DWORD got = 0;
        if (!ReadFile(rd, chunk, sizeof(chunk), &got, NULL) || got == 0) break;
        for (DWORD i = 0; i < got; i++) {
            char c = chunk[i];
            if (c == '\n' || accLen >= sizeof(acc) - 1) {
                acc[accLen] = 0;
                /* strip trailing CR */
                if (accLen && acc[accLen-1] == '\r') acc[accLen-1] = 0;
                if (acc[0]) {
                    char *copy = _strdup(acc);
                    if (copy) PostMessage(g_main, WM_APP_LINE, 0, (LPARAM)copy);
                }
                accLen = 0;
            } else {
                acc[accLen++] = c;
            }
        }
    }
    if (accLen) { acc[accLen] = 0; char *copy = _strdup(acc); if (copy) PostMessage(g_main, WM_APP_LINE, 0, (LPARAM)copy); }

    CloseHandle(rd);
    WaitForSingleObject(pi.hProcess, INFINITE);
    DWORD code = 1; GetExitCodeProcess(pi.hProcess, &code);
    CloseHandle(pi.hProcess); CloseHandle(pi.hThread);
    PostMessage(g_main, WM_APP_FINISHED, (WPARAM)code, 0);
    free(wa);
    return 0;
}

static void enable_controls(BOOL on) {
    EnableWindow(g_write, on); EnableWindow(g_refresh, on);
    EnableWindow(g_browse, on); EnableWindow(g_list, on); EnableWindow(g_iso, on);
}

static void start_write(void) {
    if (InterlockedCompareExchange(&g_busy, 1, 0) != 0) return;

    int sel = ListView_GetNextItem(g_list, -1, LVNI_SELECTED);
    if (sel < 0 || sel >= g_diskCount) {
        MessageBoxW(g_main, L"Select a disk from the list first.", L"NexaOS Installer", MB_OK | MB_ICONINFORMATION);
        g_busy = 0; return;
    }
    if (g_diskProtected[sel]) {
        MessageBoxW(g_main, L"That is the Windows system disk and cannot be used.", L"Blocked", MB_OK | MB_ICONERROR);
        g_busy = 0; return;
    }
    wchar_t iso[MAX_PATH]; GetWindowTextW(g_iso, iso, MAX_PATH);

    wchar_t msg[512];
    swprintf(msg, 512,
        L"This will ERASE disk %d and write NexaOS to it.\n\nEverything on that disk will be lost.\n\nContinue?",
        g_diskNumber[sel]);
    if (MessageBoxW(g_main, msg, L"Erase this disk?", MB_YESNO | MB_ICONWARNING | MB_DEFBUTTON2) != IDYES) {
        g_busy = 0; return;
    }

    WriteArgs *wa = (WriteArgs*)malloc(sizeof(WriteArgs));
    if (!wa) { g_busy = 0; return; }
    if (iso[0]) {
        swprintf(wa->cmd, 8192,
            L"\"%s\" -NoProfile -ExecutionPolicy Bypass -File \"%s\" -Porcelain -AllowFixedDisk -Yes -DiskNumber %d -IsoPath \"%s\"",
            g_psPath, g_scriptPath, g_diskNumber[sel], iso);
    } else {
        swprintf(wa->cmd, 8192,
            L"\"%s\" -NoProfile -ExecutionPolicy Bypass -File \"%s\" -Porcelain -AllowFixedDisk -Yes -DiskNumber %d",
            g_psPath, g_scriptPath, g_diskNumber[sel]);
    }

    SetWindowTextW(g_log, L"");
    SendMessage(g_prog, PBM_SETPOS, 0, 0);
    enable_controls(FALSE);
    set_status(L"Starting...");
    HANDLE th = CreateThread(NULL, 0, write_thread, wa, 0, NULL);
    if (!th) { free(wa); enable_controls(TRUE); g_busy = 0; set_status(L"Could not start the writer."); return; }
    CloseHandle(th);
}

/* ---- line handling (UI thread) --------------------------------------- */

static void handle_line(char *line) {
    if (strncmp(line, "PROGRESS ", 9) == 0) {
        int p = atoi(line + 9);
        SendMessage(g_prog, PBM_SETPOS, (WPARAM)p, 0);
    } else if (strncmp(line, "STATUS ", 7) == 0) {
        wchar_t w[1024]; MultiByteToWideChar(CP_UTF8, 0, line + 7, -1, w, 1024); set_status(w);
    } else if (strncmp(line, "ERR ", 4) == 0) {
        log_appendA(line);
    } else if (strcmp(line, "DONE") == 0) {
        log_appendA("Finished.");
    } else {
        log_appendA(line);
    }
    free(line);
}

/* ---- window ----------------------------------------------------------- */

static HWND mk(const wchar_t *cls, const wchar_t *txt, DWORD style, int x, int y, int w, int h, int id) {
    return CreateWindowExW(0, cls, txt, style | WS_CHILD | WS_VISIBLE,
                           x, y, w, h, g_main, (HMENU)(INT_PTR)id, g_inst, NULL);
}

static LRESULT CALLBACK WndProc(HWND hwnd, UINT msg, WPARAM wp, LPARAM lp) {
    switch (msg) {
    case WM_CREATE: {
        g_main = hwnd;
        mk(L"STATIC", L"1. Choose the NexaOS ISO (left blank = look in Downloads):",
           SS_LEFT, 12, 10, 560, 18, 0);
        g_iso    = mk(L"EDIT", L"", WS_BORDER | ES_AUTOHSCROLL | ES_READONLY, 12, 30, 460, 24, IDC_ISO);
        g_browse = mk(L"BUTTON", L"Browse...", BS_PUSHBUTTON, 480, 29, 92, 26, IDC_BROWSE);

        mk(L"STATIC", L"2. Pick the disk to write to (the Windows disk is blocked):",
           SS_LEFT, 12, 64, 560, 18, 0);
        g_list = CreateWindowExW(WS_EX_CLIENTEDGE, WC_LISTVIEWW, L"",
           WS_CHILD | WS_VISIBLE | LVS_REPORT | LVS_SINGLESEL | LVS_SHOWSELALWAYS,
           12, 84, 560, 150, hwnd, (HMENU)IDC_LIST, g_inst, NULL);
        ListView_SetExtendedListViewStyle(g_list, LVS_EX_FULLROWSELECT | LVS_EX_GRIDLINES);
        add_list_columns();

        g_refresh = mk(L"BUTTON", L"Refresh disks", BS_PUSHBUTTON, 12, 242, 120, 28, IDC_REFRESH);
        g_write   = mk(L"BUTTON", L"Write NexaOS", BS_PUSHBUTTON | BS_DEFPUSHBUTTON, 452, 242, 120, 28, IDC_WRITE);

        g_prog = CreateWindowExW(0, PROGRESS_CLASSW, L"", WS_CHILD | WS_VISIBLE,
           12, 282, 560, 20, hwnd, (HMENU)IDC_PROGRESS, g_inst, NULL);
        SendMessage(g_prog, PBM_SETRANGE, 0, MAKELPARAM(0, 100));

        g_status = mk(L"STATIC", L"Loading...", SS_LEFT, 12, 308, 560, 18, IDC_STATUS);

        g_log = mk(L"EDIT", L"", WS_BORDER | WS_VSCROLL | ES_MULTILINE | ES_READONLY | ES_AUTOVSCROLL,
           12, 330, 560, 140, IDC_LOG);

        resolve_powershell();
        if (!drop_script()) {
            MessageBoxW(hwnd, L"Could not prepare the writer script in the temp folder.", L"Error", MB_OK | MB_ICONERROR);
        }
        autodetect_iso();
        refresh_disks();
        return 0;
    }
    case WM_COMMAND:
        switch (LOWORD(wp)) {
        case IDC_BROWSE:  browse_iso(); return 0;
        case IDC_REFRESH: if (!g_busy) refresh_disks(); return 0;
        case IDC_WRITE:   start_write(); return 0;
        }
        return 0;
    case WM_APP_LINE:
        handle_line((char*)lp);
        return 0;
    case WM_APP_FINISHED: {
        enable_controls(TRUE);
        DWORD code = (DWORD)wp;
        if (code == 0) {
            SendMessage(g_prog, PBM_SETPOS, 100, 0);
            set_status(L"Done - NexaOS written and verified.");
            MessageBoxW(hwnd, L"NexaOS was written and verified successfully.\n\n"
                              L"Reboot and pick this disk in your PC's boot menu. To keep your "
                              L"changes, open Settings > System and make it persistent.",
                        L"Finished", MB_OK | MB_ICONINFORMATION);
        } else {
            set_status(L"Failed - see the log.");
            MessageBoxW(hwnd, L"The write did not complete. See the log for details.", L"Failed", MB_OK | MB_ICONERROR);
        }
        g_busy = 0;
        return 0;
    }
    case WM_CLOSE:
        if (g_busy) {
            if (MessageBoxW(hwnd, L"A write is in progress. Quitting now could leave the disk unusable. Quit anyway?",
                            L"Still writing", MB_YESNO | MB_ICONWARNING | MB_DEFBUTTON2) != IDYES)
                return 0;
        }
        if (g_scriptPath[0]) DeleteFileW(g_scriptPath);
        DestroyWindow(hwnd);
        return 0;
    case WM_DESTROY:
        PostQuitMessage(0);
        return 0;
    }
    return DefWindowProcW(hwnd, msg, wp, lp);
}

int WINAPI WinMain(HINSTANCE hInst, HINSTANCE hPrev, LPSTR cmd, int show) {
    (void)hPrev; (void)cmd;
    g_inst = hInst;
    INITCOMMONCONTROLSEX icc = { sizeof(icc), ICC_LISTVIEW_CLASSES | ICC_PROGRESS_CLASS | ICC_STANDARD_CLASSES };
    InitCommonControlsEx(&icc);

    WNDCLASSW wc; ZeroMemory(&wc, sizeof(wc));
    wc.lpfnWndProc = WndProc;
    wc.hInstance = hInst;
    wc.hCursor = LoadCursor(NULL, IDC_ARROW);
    wc.hbrBackground = (HBRUSH)(COLOR_BTNFACE + 1);
    wc.lpszClassName = L"NexaOSInstallerWnd";
    wc.hIcon = LoadIcon(NULL, IDI_APPLICATION);
    RegisterClassW(&wc);

    HWND h = CreateWindowExW(0, wc.lpszClassName, L"NexaOS Installer",
        WS_OVERLAPPED | WS_CAPTION | WS_SYSMENU | WS_MINIMIZEBOX,
        CW_USEDEFAULT, CW_USEDEFAULT, 600, 520,
        NULL, NULL, hInst, NULL);
    if (!h) return 1;
    ShowWindow(h, show); UpdateWindow(h);

    MSG m;
    while (GetMessage(&m, NULL, 0, 0) > 0) {
        if (!IsDialogMessage(h, &m)) { TranslateMessage(&m); DispatchMessage(&m); }
    }
    return 0;
}
