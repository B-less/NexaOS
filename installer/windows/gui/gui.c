/*
 * NexaOS Installer - native Win32 GUI (no .NET, no PowerShell, no runtime).
 *
 * Pick the NexaOS ISO, pick a disk, Write. Disks are listed straight from
 * Windows' disk APIs (every physical disk appears, including empty and
 * uninitialised ones), each with its model, size, connection and volumes
 * (drive letters, labels, filesystems) so the right one is easy to spot.
 *
 * Writing is done natively, the way Win32DiskImager/Rufus do it: lock and
 * dismount the target's volumes, clear read-only/offline flags, remove the
 * old partition table (including the backup GPT at the end of the disk),
 * write the image with sector-aligned unbuffered I/O, flush, then read the
 * whole thing back and compare it byte-for-byte with the ISO.
 *
 * Safety checks: refuses the disk Windows runs from and the disk the ISO is
 * stored on; checks the file really is an ISO (not a compressed .xz); checks
 * the SHA-256 against a SHA256SUMS file beside the ISO when present; refuses
 * disks smaller than the image; re-checks the disk right before erasing (in
 * case it was swapped); double confirmation for internal (fixed) disks;
 * plain-English messages for write-protect, in-use, disconnect and I/O
 * errors; Cancel button; never leaves volumes locked.
 *
 * Test hooks (used by the automated tests, harmless otherwise):
 *   NEXA_TEST_TARGET=<file>  adds a file-backed test "disk" to the list
 *   NEXA_TEST_AUTOWRITE=1    writes the ISO in NEXA_TEST_ISO to that test
 *                            disk without prompts, then exits (0 = success)
 *   NEXA_TEST_LOG=<file>     with AUTOWRITE: save the log there at the end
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
#include <winioctl.h>
#include <commctrl.h>
#include <commdlg.h>
#include <bcrypt.h>
#include <stdio.h>
#include <stdarg.h>
#include <string.h>
#include <wchar.h>

#ifndef IOCTL_DISK_GET_DISK_ATTRIBUTES
#define IOCTL_DISK_GET_DISK_ATTRIBUTES CTL_CODE(IOCTL_DISK_BASE, 0x003c, METHOD_BUFFERED, FILE_ANY_ACCESS)
#endif
#ifndef IOCTL_DISK_SET_DISK_ATTRIBUTES
#define IOCTL_DISK_SET_DISK_ATTRIBUTES CTL_CODE(IOCTL_DISK_BASE, 0x003d, METHOD_BUFFERED, FILE_READ_ACCESS | FILE_WRITE_ACCESS)
#endif
#ifndef DISK_ATTRIBUTE_OFFLINE
#define DISK_ATTRIBUTE_OFFLINE   0x0000000000000001ULL
#define DISK_ATTRIBUTE_READ_ONLY 0x0000000000000002ULL
#endif
typedef struct { DWORD Version; DWORD Reserved1; DWORDLONG Attributes; } NX_GET_DISK_ATTRIBUTES;
typedef struct { DWORD Version; BOOLEAN Persist; BOOLEAN Reserved1[3]; DWORDLONG Attributes;
                 DWORDLONG AttributesMask; DWORD Reserved2[4]; } NX_SET_DISK_ATTRIBUTES;

#define IDC_ISO       1001
#define IDC_BROWSE    1002
#define IDC_ISOINFO   1003
#define IDC_LIST      1004
#define IDC_REFRESH   1005
#define IDC_VERIFY    1006
#define IDC_WRITE     1007
#define IDC_CANCEL    1008
#define IDC_PROGRESS  1009
#define IDC_STATUS    1010
#define IDC_LOG       1011

#define WM_APP_LOG      (WM_APP + 1)   /* lParam = heap wchar_t* */
#define WM_APP_PROGRESS (WM_APP + 2)   /* wParam = percent, lParam = heap wchar_t* or 0 */
#define WM_APP_DONE     (WM_APP + 3)   /* wParam = 0 ok, 1 failed, 2 cancelled */

#define MAX_DISKS   64
#define MAX_VOLS    32
#define CHUNK       (4u * 1024u * 1024u)

typedef struct {
    int       number;                 /* PhysicalDrive number (-1 for test file) */
    wchar_t   path[MAX_PATH];
    wchar_t   model[160];
    wchar_t   conn[48];
    BOOL      removable;
    LONGLONG  size;
    DWORD     sector;
    BOOL      isSystem;
    int       sysWhy;                 /* 1 Windows, 2 Windows' boot files, 3 unknown */
    BOOL      isTest;
    wchar_t   volumes[1024];
    int       nvol;
    wchar_t   volDev[MAX_VOLS][64];   /* \\?\Volume{GUID} (no trailing slash) */
} DiskInfo;

static DiskInfo g_disks[MAX_DISKS];
static int      g_ndisks = 0;
static BOOL     g_sysKnown = TRUE;    /* FALSE: Windows' disk could not be identified */

static HWND g_main, g_iso, g_browse, g_isoinfo, g_list, g_refresh, g_verify,
            g_write, g_cancel, g_prog, g_status, g_log;
static HINSTANCE g_inst;
static HFONT g_font, g_bold, g_mono;
static int g_dpi = 96;
static volatile LONG g_busy = 0;
static volatile LONG g_cancelReq = 0;
static BOOL g_autowrite = FALSE;
static int g_exitCode = 0;

static int S(int v) { return MulDiv(v, g_dpi, 96); }

/* ------------------------------------------------------------------ utils */

static void fmt_size(LONGLONG b, wchar_t *out, int n) {
    double v = (double)b;
    if (v >= 1099511627776.0)  swprintf(out, n, L"%.2f TB", v / 1099511627776.0);
    else if (v >= 1073741824.0) swprintf(out, n, L"%.1f GB", v / 1073741824.0);
    else if (v >= 1048576.0)    swprintf(out, n, L"%.0f MB", v / 1048576.0);
    else                        swprintf(out, n, L"%lld bytes", b);
}

static void win_error_text(DWORD e, wchar_t *out, int n) {
    out[0] = 0;
    FormatMessageW(FORMAT_MESSAGE_FROM_SYSTEM | FORMAT_MESSAGE_IGNORE_INSERTS, NULL, e,
                   0, out, n, NULL);
    size_t l = wcslen(out);
    while (l && (out[l-1] == L'\r' || out[l-1] == L'\n' || out[l-1] == L' ' || out[l-1] == L'.')) out[--l] = 0;
    if (!out[0]) swprintf(out, n, L"error %lu", e);
}

/* Plain-English explanation for the errors people actually hit. */
static const wchar_t *explain(DWORD e) {
    switch (e) {
    case ERROR_WRITE_PROTECT:         return L"The disk is write-protected. If it has a lock switch, slide it off.";
    case ERROR_ACCESS_DENIED:         return L"Access denied. Run as administrator, and close any program or Explorer window using this disk.";
    case ERROR_SHARING_VIOLATION:
    case ERROR_LOCK_VIOLATION:        return L"The disk is in use by another program. Close it and try again.";
    case ERROR_NOT_READY:
    case ERROR_DEVICE_NOT_CONNECTED:
    case ERROR_NO_SUCH_DEVICE:
    case ERROR_FILE_NOT_FOUND:        return L"The disk is not ready or was disconnected.";
    case ERROR_CRC:
    case ERROR_IO_DEVICE:
    case ERROR_SECTOR_NOT_FOUND:      return L"The disk reported a hardware read/write error. It may be failing.";
    case ERROR_DISK_FULL:
    case ERROR_HANDLE_DISK_FULL:      return L"The disk is too small for the image.";
    default:                          return L"";
    }
}

static wchar_t *heap_wcsdup(const wchar_t *s) {
    size_t n = wcslen(s) + 1;
    wchar_t *p = (wchar_t*)malloc(n * sizeof(wchar_t));
    if (p) memcpy(p, s, n * sizeof(wchar_t));
    return p;
}

/* Log from any thread (posted to the UI thread). */
static void ulog(const wchar_t *fmt, ...) {
    wchar_t buf[2048];
    va_list ap; va_start(ap, fmt);
    vswprintf(buf, 2048, fmt, ap);
    va_end(ap);
    wchar_t *p = heap_wcsdup(buf);
    if (p) PostMessageW(g_main, WM_APP_LOG, 0, (LPARAM)p);
}

static void progressf(int pct, const wchar_t *fmt, ...) {
    wchar_t *p = NULL;
    if (fmt) {
        wchar_t buf[512];
        va_list ap; va_start(ap, fmt);
        vswprintf(buf, 512, fmt, ap);
        va_end(ap);
        p = heap_wcsdup(buf);
    }
    PostMessageW(g_main, WM_APP_PROGRESS, (WPARAM)pct, (LPARAM)p);
}

static void log_append_ui(const wchar_t *s) {
    int len = GetWindowTextLengthW(g_log);
    SendMessageW(g_log, EM_SETSEL, len, len);
    SendMessageW(g_log, EM_REPLACESEL, FALSE, (LPARAM)s);
    SendMessageW(g_log, EM_REPLACESEL, FALSE, (LPARAM)L"\r\n");
}

static BOOL is_elevated(void) {
    HANDLE tok; TOKEN_ELEVATION el; DWORD sz;
    if (!OpenProcessToken(GetCurrentProcess(), TOKEN_QUERY, &tok)) return FALSE;
    BOOL ok = GetTokenInformation(tok, TokenElevation, &el, sizeof(el), &sz);
    CloseHandle(tok);
    return ok && el.TokenIsElevated;
}

/* Disk numbers a volume lives on, from an open volume handle: its extents,
   or failing that its device number. */
static int disks_of_volume(HANDLE h, DWORD *out, int max) {
    BYTE buf[sizeof(VOLUME_DISK_EXTENTS) + 32 * sizeof(DISK_EXTENT)];
    DWORD br = 0; int n = 0;
    if (DeviceIoControl(h, IOCTL_VOLUME_GET_VOLUME_DISK_EXTENTS, NULL, 0, buf, sizeof(buf), &br, NULL)) {
        VOLUME_DISK_EXTENTS *ve = (VOLUME_DISK_EXTENTS*)buf;
        for (DWORD i = 0; i < ve->NumberOfDiskExtents && n < max; i++) out[n++] = ve->Extents[i].DiskNumber;
    }
    if (n == 0) {
        STORAGE_DEVICE_NUMBER dn;
        if (DeviceIoControl(h, IOCTL_STORAGE_GET_DEVICE_NUMBER, NULL, 0, &dn, sizeof(dn), &br, NULL)
            && dn.DeviceType == FILE_DEVICE_DISK && max > 0) out[n++] = dn.DeviceNumber;
    }
    return n;
}

static int disks_of_device(const wchar_t *dev, DWORD *out, int max) {
    HANDLE h = CreateFileW(dev, 0, FILE_SHARE_READ | FILE_SHARE_WRITE, NULL, OPEN_EXISTING, 0, NULL);
    if (h == INVALID_HANDLE_VALUE) return 0;
    int n = disks_of_volume(h, out, max);
    CloseHandle(h);
    return n;
}

/* Disk numbers that hold the volume containing 'path'. */
static int disks_of_path(const wchar_t *path, DWORD *out, int max) {
    wchar_t mount[MAX_PATH], vol[MAX_PATH];
    if (!GetVolumePathNameW(path, mount, MAX_PATH)) return 0;
    int n = 0;
    if (GetVolumeNameForVolumeMountPointW(mount, vol, MAX_PATH)) {
        size_t l = wcslen(vol); if (l && vol[l-1] == L'\\') vol[l-1] = 0;
        n = disks_of_device(vol, out, max);
    }
    if (n == 0 && mount[0] && mount[1] == L':') {   /* \\.\C: */
        wchar_t dl[8]; swprintf(dl, 8, L"\\\\.\\%lc:", mount[0]);
        n = disks_of_device(dl, out, max);
    }
    return n;
}

/* Disk numbers holding Windows' boot files: the "system partition" (the EFI
   system partition, or the System Reserved partition on BIOS PCs). Setup
   records it as an NT device path. When Windows was installed with two disks
   connected it can sit on the *other* disk - erasing that disk would leave
   Windows unable to start. */
static int disks_of_boot_files(DWORD *out, int max) {
    wchar_t nt[MAX_PATH]; DWORD sz = sizeof(nt);
    if (RegGetValueW(HKEY_LOCAL_MACHINE, L"SYSTEM\\Setup", L"SystemPartition", RRF_RT_REG_SZ, NULL, nt, &sz) != ERROR_SUCCESS)
        return 0;
    wchar_t dev[MAX_PATH + 32]; swprintf(dev, MAX_PATH + 32, L"\\\\?\\GLOBALROOT%ls", nt);
    return disks_of_device(dev, out, max);
}

/* Windows Security's "Controlled folder access" (ransomware protection)
   blocks unknown programs from writing to disks. 1 = on (2 = audit only). */
static BOOL controlled_folder_access_on(void) {
    static const wchar_t *keys[] = {
        L"SOFTWARE\\Microsoft\\Windows Defender\\Windows Defender Exploit Guard\\Controlled Folder Access",
        L"SOFTWARE\\Policies\\Microsoft\\Windows Defender\\Windows Defender Exploit Guard\\Controlled Folder Access" };
    for (int i = 0; i < 2; i++) {
        DWORD v = 0, sz = sizeof(v);
        if (RegGetValueW(HKEY_LOCAL_MACHINE, keys[i], L"EnableControlledFolderAccess", RRF_RT_REG_DWORD, NULL, &v, &sz) == ERROR_SUCCESS
            && v == 1) return TRUE;
    }
    return FALSE;
}

static const wchar_t *bus_name(STORAGE_BUS_TYPE b) {
    switch (b) {
    case BusTypeUsb:  return L"USB";
    case BusTypeSata: return L"SATA";
    case BusTypeNvme: return L"NVMe";
    case BusTypeSd:   return L"SD card";
    case BusTypeMmc:  return L"MMC";
    case BusTypeAta:  return L"ATA";
    case BusTypeScsi: return L"SCSI";
    case BusTypeSas:  return L"SAS";
    case BusTypeRAID: return L"RAID";
    case BusTypeVirtual:
    case BusTypeFileBackedVirtual: return L"Virtual";
    default:          return L"Disk";
    }
}

static void trim_ascii(char *s) {
    size_t l = strlen(s);
    while (l && (s[l-1] == ' ' || s[l-1] == '\t')) s[--l] = 0;
    char *p = s; while (*p == ' ' || *p == '\t') p++;
    if (p != s) memmove(s, p, strlen(p) + 1);
}

/* ------------------------------------------------------------ enumeration */

static void enumerate_disks(void) {
    g_ndisks = 0;

    wchar_t windir[MAX_PATH]; GetWindowsDirectoryW(windir, MAX_PATH);
    DWORD sys[32]; int nsys = disks_of_path(windir, sys, 32);
    g_sysKnown = nsys > 0;
    DWORD bootd[32]; int nboot = disks_of_boot_files(bootd, 32);

    for (int i = 0; i < 64 && g_ndisks < MAX_DISKS; i++) {
        wchar_t p[64]; swprintf(p, 64, L"\\\\.\\PhysicalDrive%d", i);
        HANDLE h = CreateFileW(p, 0, FILE_SHARE_READ | FILE_SHARE_WRITE, NULL, OPEN_EXISTING, 0, NULL);
        if (h == INVALID_HANDLE_VALUE) continue;

        DiskInfo *d = &g_disks[g_ndisks];
        ZeroMemory(d, sizeof(*d));
        d->number = i;
        wcscpy(d->path, p);
        d->sector = 512;

        STORAGE_PROPERTY_QUERY q; ZeroMemory(&q, sizeof(q));
        q.PropertyId = StorageDeviceProperty; q.QueryType = PropertyStandardQuery;
        BYTE buf[1024]; DWORD br = 0;
        STORAGE_BUS_TYPE bus = BusTypeUnknown;
        if (DeviceIoControl(h, IOCTL_STORAGE_QUERY_PROPERTY, &q, sizeof(q), buf, sizeof(buf), &br, NULL)
            && br >= sizeof(STORAGE_DEVICE_DESCRIPTOR)) {
            STORAGE_DEVICE_DESCRIPTOR *sd = (STORAGE_DEVICE_DESCRIPTOR*)buf;
            char model[200] = "";
            if (sd->VendorIdOffset && sd->VendorIdOffset < br) {
                strncat(model, (char*)buf + sd->VendorIdOffset, 60); trim_ascii(model);
            }
            if (sd->ProductIdOffset && sd->ProductIdOffset < br) {
                char prod[100] = ""; strncat(prod, (char*)buf + sd->ProductIdOffset, 90); trim_ascii(prod);
                if (model[0] && prod[0]) strcat(model, " ");
                strncat(model, prod, 120);
            }
            if (!model[0]) strcpy(model, "Unknown disk");
            MultiByteToWideChar(CP_ACP, 0, model, -1, d->model, 160);
            d->removable = sd->RemovableMedia;
            bus = sd->BusType;
        } else {
            wcscpy(d->model, L"Unknown disk");
        }
        if (bus == BusTypeUsb || bus == BusTypeSd || bus == BusTypeMmc) d->removable = TRUE;

        BYTE gbuf[512];
        if (DeviceIoControl(h, IOCTL_DISK_GET_DRIVE_GEOMETRY_EX, NULL, 0, gbuf, sizeof(gbuf), &br, NULL)) {
            DISK_GEOMETRY_EX *g = (DISK_GEOMETRY_EX*)gbuf;
            d->size = g->DiskSize.QuadPart;
            if (g->Geometry.BytesPerSector >= 512) d->sector = g->Geometry.BytesPerSector;
        }
        CloseHandle(h);

        if (d->size <= 0) continue;   /* card reader with no card, etc. */

        swprintf(d->conn, 48, L"%ls, %ls", bus_name(bus), d->removable ? L"removable" : L"internal");
        for (int k = 0; k < nboot; k++) if ((int)bootd[k] == i) { d->isSystem = TRUE; d->sysWhy = 2; }
        for (int k = 0; k < nsys; k++) if ((int)sys[k] == i) { d->isSystem = TRUE; d->sysWhy = 1; }
        if (!g_sysKnown && !d->removable && !d->isSystem) { d->isSystem = TRUE; d->sysWhy = 3; }   /* fail safe */
        g_ndisks++;
    }

    /* Volumes -> the disks they live on. */
    wchar_t vname[MAX_PATH];
    HANDLE fv = FindFirstVolumeW(vname, MAX_PATH);
    if (fv != INVALID_HANDLE_VALUE) {
        do {
            wchar_t dev[MAX_PATH]; wcscpy(dev, vname);
            size_t l = wcslen(dev); if (l && dev[l-1] == L'\\') dev[l-1] = 0;
            HANDLE vh = CreateFileW(dev, 0, FILE_SHARE_READ | FILE_SHARE_WRITE, NULL, OPEN_EXISTING, 0, NULL);
            if (vh == INVALID_HANDLE_VALUE) continue;
            BYTE eb[sizeof(VOLUME_DISK_EXTENTS) + 32 * sizeof(DISK_EXTENT)];
            DWORD br = 0;
            BOOL got = DeviceIoControl(vh, IOCTL_VOLUME_GET_VOLUME_DISK_EXTENTS, NULL, 0, eb, sizeof(eb), &br, NULL);
            CloseHandle(vh);
            if (!got) continue;
            VOLUME_DISK_EXTENTS *ve = (VOLUME_DISK_EXTENTS*)eb;

            wchar_t letters[128] = L""; DWORD need = 0;
            wchar_t names[512];
            if (GetVolumePathNamesForVolumeNameW(vname, names, 512, &need)) {
                for (wchar_t *n = names; *n; n += wcslen(n) + 1) {
                    if (wcslen(n) <= 3 && n[1] == L':') {   /* "C:\" */
                        if (letters[0]) wcscat(letters, L" ");
                        wchar_t t[4] = { n[0], L':', 0, 0 }; wcscat(letters, t);
                    }
                }
            }
            wchar_t label[MAX_PATH] = L"", fs[64] = L"";
            if (!GetVolumeInformationW(vname, label, MAX_PATH, NULL, NULL, NULL, fs, 64)) {
                wcscpy(fs, L"RAW/unformatted");
            }
            LONGLONG vsize = 0;
            for (DWORD x = 0; x < ve->NumberOfDiskExtents; x++) vsize += ve->Extents[x].ExtentLength.QuadPart;
            wchar_t vs[32]; fmt_size(vsize, vs, 32);

            wchar_t desc[400];
            swprintf(desc, 400, L"%ls%ls%ls%ls%ls %ls",
                     letters[0] ? letters : L"(no letter)",
                     label[0] ? L" \"" : L"", label, label[0] ? L"\"" : L"",
                     fs[0] ? L" " : L"", fs);
            wcscat(desc, L" "); wcscat(desc, vs);

            for (DWORD x = 0; x < ve->NumberOfDiskExtents; x++) {
                for (int k = 0; k < g_ndisks; k++) {
                    DiskInfo *d = &g_disks[k];
                    if (d->number != (int)ve->Extents[x].DiskNumber) continue;
                    BOOL dup = FALSE;
                    for (int v = 0; v < d->nvol; v++) if (!wcscmp(d->volDev[v], dev)) dup = TRUE;
                    if (dup) continue;
                    if (d->nvol < MAX_VOLS) { wcsncpy(d->volDev[d->nvol], dev, 63); d->nvol++; }
                    if (d->volumes[0]) wcsncat(d->volumes, L";  ", 1023 - wcslen(d->volumes));
                    wcsncat(d->volumes, desc, 1023 - wcslen(d->volumes));
                }
            }
        } while (FindNextVolumeW(fv, vname, MAX_PATH));
        FindVolumeClose(fv);
    }

    /* Optional file-backed test disk. */
    wchar_t tt[MAX_PATH];
    if (GetEnvironmentVariableW(L"NEXA_TEST_TARGET", tt, MAX_PATH) && g_ndisks < MAX_DISKS) {
        WIN32_FILE_ATTRIBUTE_DATA fa;
        if (GetFileAttributesExW(tt, GetFileExInfoStandard, &fa)) {
            DiskInfo *d = &g_disks[g_ndisks];
            ZeroMemory(d, sizeof(*d));
            d->number = -1; d->isTest = TRUE; d->removable = TRUE; d->sector = 512;
            wcsncpy(d->path, tt, MAX_PATH - 1);
            wcscpy(d->model, L"Test image file");
            wcscpy(d->conn, L"File, test");
            d->size = ((LONGLONG)fa.nFileSizeHigh << 32) | fa.nFileSizeLow;
            g_ndisks++;
        }
    }
}

/* ------------------------------------------------------------ ISO checks */

static BOOL file_size(const wchar_t *path, LONGLONG *out) {
    WIN32_FILE_ATTRIBUTE_DATA fa;
    if (!GetFileAttributesExW(path, GetFileExInfoStandard, &fa)) return FALSE;
    *out = ((LONGLONG)fa.nFileSizeHigh << 32) | fa.nFileSizeLow;
    return TRUE;
}

/* 0 = ok, 1 = cannot read, 2 = compressed .xz, 3 = not an ISO */
static int check_iso_signature(const wchar_t *path) {
    HANDLE h = CreateFileW(path, GENERIC_READ, FILE_SHARE_READ, NULL, OPEN_EXISTING, 0, NULL);
    if (h == INVALID_HANDLE_VALUE) return 1;
    BYTE head[6] = {0}; DWORD got = 0;
    ReadFile(h, head, 6, &got, NULL);
    if (got == 6 && head[0] == 0xFD && head[1] == '7' && head[2] == 'z' && head[3] == 'X' && head[4] == 'Z') { CloseHandle(h); return 2; }
    LARGE_INTEGER off; off.QuadPart = 32768;   /* ISO 9660 primary volume descriptor */
    BYTE pvd[8] = {0};
    BOOL ok = SetFilePointerEx(h, off, NULL, FILE_BEGIN) && ReadFile(h, pvd, 8, &got, NULL) && got == 8;
    CloseHandle(h);
    if (!ok || memcmp(pvd + 1, "CD001", 5) != 0) return 3;
    return 0;
}

/* Expected hash from SHA256SUMS beside the ISO, lower-case hex, or "" */
static void expected_hash(const wchar_t *iso, char out[65]) {
    out[0] = 0;
    wchar_t dir[MAX_PATH]; wcsncpy(dir, iso, MAX_PATH - 1); dir[MAX_PATH-1] = 0;
    wchar_t *slash = wcsrchr(dir, L'\\'); if (!slash) return;
    const wchar_t *fname = slash + 1;
    char fnameA[MAX_PATH]; WideCharToMultiByte(CP_UTF8, 0, iso + (fname - dir), -1, fnameA, MAX_PATH, NULL, NULL);
    *(slash + 1) = 0;
    wchar_t sums[MAX_PATH]; swprintf(sums, MAX_PATH, L"%lsSHA256SUMS", dir);
    HANDLE h = CreateFileW(sums, GENERIC_READ, FILE_SHARE_READ, NULL, OPEN_EXISTING, 0, NULL);
    if (h == INVALID_HANDLE_VALUE) return;
    char buf[8192]; DWORD got = 0;
    ReadFile(h, buf, sizeof(buf) - 1, &got, NULL); CloseHandle(h);
    buf[got] = 0;
    for (char *line = strtok(buf, "\r\n"); line; line = strtok(NULL, "\r\n")) {
        if (strlen(line) < 66) continue;
        char hex[65]; memcpy(hex, line, 64); hex[64] = 0;
        BOOL okhex = TRUE;
        for (int i = 0; i < 64; i++) { char c = hex[i]; if (!((c>='0'&&c<='9')||(c>='a'&&c<='f')||(c>='A'&&c<='F'))) okhex = FALSE; }
        if (!okhex) continue;
        char *name = line + 64; while (*name == ' ' || *name == '\t' || *name == '*') name++;
        char *base = strrchr(name, '/'); if (base) name = base + 1;
        if (_stricmp(name, fnameA) == 0) {
            for (int i = 0; i < 64; i++) out[i] = (char)((hex[i] >= 'A' && hex[i] <= 'F') ? hex[i] + 32 : hex[i]);
            out[64] = 0;
            return;
        }
    }
}

static void update_iso_info(void) {
    wchar_t iso[MAX_PATH]; GetWindowTextW(g_iso, iso, MAX_PATH);
    if (!iso[0]) { SetWindowTextW(g_isoinfo, L"No ISO chosen. Click Browse to pick NexaOS-*.iso."); return; }
    LONGLONG sz = 0;
    if (!file_size(iso, &sz)) { SetWindowTextW(g_isoinfo, L"That file cannot be found."); return; }
    wchar_t s[32]; fmt_size(sz, s, 32);
    int sig = check_iso_signature(iso);
    char eh[65]; expected_hash(iso, eh);
    wchar_t msg[256];
    if (sig == 2)      swprintf(msg, 256, L"%ls - this is a compressed .xz file. Decompress it to a .iso first (e.g. with 7-Zip).", s);
    else if (sig == 3) swprintf(msg, 256, L"%ls - this does not look like an ISO image.", s);
    else if (sig == 1) swprintf(msg, 256, L"%ls - the file cannot be read.", s);
    else swprintf(msg, 256, L"%ls ISO image.  %ls", s,
                  eh[0] ? L"SHA256SUMS found: the checksum will be checked before writing."
                        : L"No SHA256SUMS beside it: the write will still be verified byte-for-byte.");
    SetWindowTextW(g_isoinfo, msg);
}

static void autodetect_iso(void) {
    wchar_t dirs[2][MAX_PATH];
    GetModuleFileNameW(NULL, dirs[0], MAX_PATH);
    wchar_t *sl = wcsrchr(dirs[0], L'\\'); if (sl) *(sl + 1) = 0;
    wchar_t prof[MAX_PATH] = L"";
    GetEnvironmentVariableW(L"USERPROFILE", prof, MAX_PATH);
    swprintf(dirs[1], MAX_PATH, L"%ls\\Downloads\\", prof);

    wchar_t best[MAX_PATH] = L""; FILETIME bestTime = {0, 0};
    for (int i = 0; i < 2; i++) {
        wchar_t pat[MAX_PATH]; swprintf(pat, MAX_PATH, L"%lsNexaOS-*.iso", dirs[i]);
        WIN32_FIND_DATAW fd; HANDLE h = FindFirstFileW(pat, &fd);
        if (h == INVALID_HANDLE_VALUE) continue;
        do {
            if (CompareFileTime(&fd.ftLastWriteTime, &bestTime) > 0) {
                bestTime = fd.ftLastWriteTime;
                swprintf(best, MAX_PATH, L"%ls%ls", dirs[i], fd.cFileName);
            }
        } while (FindNextFileW(h, &fd));
        FindClose(h);
    }
    wchar_t ti[MAX_PATH];
    if (GetEnvironmentVariableW(L"NEXA_TEST_ISO", ti, MAX_PATH)) wcscpy(best, ti);
    if (best[0]) SetWindowTextW(g_iso, best);
}

/* ------------------------------------------------------------ list UI */

static void fill_list(void) {
    ListView_DeleteAllItems(g_list);
    wchar_t iso[MAX_PATH]; GetWindowTextW(g_iso, iso, MAX_PATH);
    LONGLONG isz = 0; file_size(iso, &isz);

    for (int i = 0; i < g_ndisks; i++) {
        DiskInfo *d = &g_disks[i];
        wchar_t num[16], size[32], status[48];
        if (d->isTest) wcscpy(num, L"test"); else swprintf(num, 16, L"%d", d->number);
        fmt_size(d->size, size, 32);
        if (d->isSystem)                 wcscpy(status, d->sysWhy == 1 ? L"Windows - blocked"
                                                       : d->sysWhy == 2 ? L"Boot files - blocked" : L"Blocked (see log)");
        else if (isz && d->size < isz)   wcscpy(status, L"Too small");
        else                             wcscpy(status, L"OK to use");

        LVITEMW it; ZeroMemory(&it, sizeof(it));
        it.mask = LVIF_TEXT | LVIF_PARAM; it.iItem = i; it.pszText = num; it.lParam = i;
        int row = ListView_InsertItem(g_list, &it);
        ListView_SetItemText(g_list, row, 1, d->model);
        ListView_SetItemText(g_list, row, 2, size);
        ListView_SetItemText(g_list, row, 3, d->conn);
        ListView_SetItemText(g_list, row, 4, d->volumes[0] ? d->volumes : (LPWSTR)L"(empty - no volumes)");
        ListView_SetItemText(g_list, row, 5, status);
    }
}

static void refresh_disks(void) {
    SetWindowTextW(g_status, L"Scanning disks...");
    UpdateWindow(g_status);
    enumerate_disks();
    fill_list();
    wchar_t msg[160];
    if (g_ndisks == 0) {
        wcscpy(msg, L"No disks found. Make sure the app is running as administrator, then click Refresh.");
        log_append_ui(msg);
    } else {
        swprintf(msg, 160, L"Found %d disk(s). Click the one to write NexaOS to.", g_ndisks);
    }
    if (!g_sysKnown)
        log_append_ui(L"WARNING: could not work out which disk Windows is on, so every internal disk is blocked to keep Windows safe. Please report this.");
    for (int i = 0; i < g_ndisks; i++) if (g_disks[i].sysWhy == 2) {
        wchar_t m[300];
        swprintf(m, 300, L"Note: disk %d holds the files Windows needs to start (its EFI/system partition), so it is blocked too, even though Windows itself is on another disk.", g_disks[i].number);
        log_append_ui(m);
    }
    SetWindowTextW(g_status, msg);
}

/* ------------------------------------------------------------ writing */

typedef struct {
    DiskInfo disk;
    wchar_t  iso[MAX_PATH];
    BOOL     verify;
} Job;

static BOOL cancelled(void) { return g_cancelReq != 0; }

/* Volumes this write holds locked (and dismounted). */
typedef struct {
    HANDLE  h[MAX_VOLS];
    wchar_t dev[MAX_VOLS][64];
    int     n;
    int     fresh;      /* how many the last lock_volumes() call found */
} Locks;

/* Lock and dismount every volume currently on disk 'num' that isn't locked
   yet. With 'report', a volume that can't be locked is an error (logged);
   otherwise it is retried later. */
static BOOL lock_volumes(int num, Locks *L, BOOL report) {
    wchar_t vname[MAX_PATH];
    L->fresh = 0;
    HANDLE fv = FindFirstVolumeW(vname, MAX_PATH);
    if (fv == INVALID_HANDLE_VALUE) return TRUE;
    BOOL ok = TRUE;
    do {
        wchar_t dev[MAX_PATH]; wcscpy(dev, vname);
        size_t l = wcslen(dev); if (l && dev[l-1] == L'\\') dev[l-1] = 0;
        BOOL have = FALSE;
        for (int i = 0; i < L->n; i++) if (!wcscmp(L->dev[i], dev)) have = TRUE;
        if (have || L->n >= MAX_VOLS) continue;
        DWORD dn[32]; int nd = disks_of_device(dev, dn, 32), on = 0;
        for (int i = 0; i < nd; i++) if ((int)dn[i] == num) on = 1;
        if (!on) continue;
        L->fresh++;
        wchar_t letters[64] = L""; DWORD need = 0; wchar_t names[512];
        if (GetVolumePathNamesForVolumeNameW(vname, names, 512, &need) && names[0])
            wcsncpy(letters, names, 63);
        HANDLE vh = CreateFileW(dev, GENERIC_READ | GENERIC_WRITE, FILE_SHARE_READ | FILE_SHARE_WRITE, NULL, OPEN_EXISTING, 0, NULL);
        if (vh == INVALID_HANDLE_VALUE) continue;   /* went away meanwhile */
        DWORD br; BOOL locked = FALSE;
        for (int t = 0; t < 20 && !locked; t++) {
            locked = DeviceIoControl(vh, FSCTL_LOCK_VOLUME, NULL, 0, NULL, 0, &br, NULL);
            if (!locked) Sleep(250);
        }
        if (!locked) {
            DWORD e = GetLastError();
            CloseHandle(vh);
            if (report) {
                wchar_t et[256]; win_error_text(e, et, 256);
                ulog(L"ERROR: the volume %ls on this disk is in use and cannot be locked (%ls).", letters[0] ? letters : L"(no letter)", et);
                ulog(L"  Close Explorer windows and programs using it (and make sure Windows' page file is not on it), then try again.");
                ok = FALSE; break;
            }
            continue;
        }
        DeviceIoControl(vh, FSCTL_DISMOUNT_VOLUME, NULL, 0, NULL, 0, &br, NULL);
        L->h[L->n] = vh; wcsncpy(L->dev[L->n], dev, 63); L->dev[L->n][63] = 0; L->n++;
    } while (FindNextVolumeW(fv, vname, MAX_PATH));
    FindVolumeClose(fv);
    return ok;
}

static void unlock_volumes(Locks *L) {
    for (int v = 0; v < L->n; v++) {
        DWORD br; DeviceIoControl(L->h[v], FSCTL_UNLOCK_VOLUME, NULL, 0, NULL, 0, &br, NULL);
        CloseHandle(L->h[v]);
    }
    L->n = 0;
}

static BOOL write_at(HANDLE h, LONGLONG off, const BYTE *b, DWORD len, DWORD *err) {
    LARGE_INTEGER o; o.QuadPart = off; DWORD wr = 0;
    if (SetFilePointerEx(h, o, NULL, FILE_BEGIN) && WriteFile(h, b, len, &wr, NULL) && wr == len) return TRUE;
    *err = GetLastError();
    if (!*err) *err = ERROR_WRITE_FAULT;
    return FALSE;
}

static DWORD WINAPI write_thread(LPVOID param) {
    Job *job = (Job*)param;
    DiskInfo *d = &job->disk;
    int result = 1;
    HANDLE iso = INVALID_HANDLE_VALUE, disk = INVALID_HANDLE_VALUE;
    Locks L; ZeroMemory(&L, sizeof(L));
    BOOL diskLocked = FALSE;
    BYTE *buf = NULL, *buf2 = NULL;
    BCRYPT_ALG_HANDLE alg = NULL; BCRYPT_HASH_HANDLE hh = NULL;
    wchar_t et[512];
    LONGLONG isz = 0;
    DWORD sector = d->sector ? d->sector : 512;

    buf  = (BYTE*)VirtualAlloc(NULL, CHUNK + 65536, MEM_COMMIT | MEM_RESERVE, PAGE_READWRITE);
    buf2 = (BYTE*)VirtualAlloc(NULL, CHUNK + 65536, MEM_COMMIT | MEM_RESERVE, PAGE_READWRITE);
    if (!buf || !buf2) { ulog(L"ERROR: out of memory."); goto done; }

    /* --- the ISO --- */
    ulog(L"Image: %ls", job->iso);
    iso = CreateFileW(job->iso, GENERIC_READ, FILE_SHARE_READ, NULL, OPEN_EXISTING, FILE_FLAG_SEQUENTIAL_SCAN, NULL);
    if (iso == INVALID_HANDLE_VALUE) {
        win_error_text(GetLastError(), et, 512);
        ulog(L"ERROR: cannot open the ISO: %ls", et); goto done;
    }
    { LARGE_INTEGER li; GetFileSizeEx(iso, &li); isz = li.QuadPart; }
    if (isz < 100LL * 1024 * 1024) { ulog(L"ERROR: the ISO is only %lld bytes - too small to be NexaOS (incomplete download?).", isz); goto done; }
    if (isz > d->size) {
        wchar_t a[32], b[32]; fmt_size(isz, a, 32); fmt_size(d->size, b, 32);
        ulog(L"ERROR: the image (%ls) is larger than the disk (%ls).", a, b); goto done;
    }

    /* --- checksum --- */
    {
        char eh[65]; expected_hash(job->iso, eh);
        if (!eh[0]) {
            ulog(L"No SHA256SUMS beside the ISO - skipping the checksum (the write is still verified byte-for-byte).");
        } else {
            ulog(L"Checking the ISO's SHA-256 against SHA256SUMS...");
            if (BCryptOpenAlgorithmProvider(&alg, BCRYPT_SHA256_ALGORITHM, NULL, 0) != 0 ||
                BCryptCreateHash(alg, &hh, NULL, 0, NULL, 0, 0) != 0) {
                ulog(L"WARNING: SHA-256 is unavailable on this system - skipping the checksum.");
            } else {
                LONGLONG done = 0; DWORD got;
                while (ReadFile(iso, buf, CHUNK, &got, NULL) && got) {
                    BCryptHashData(hh, buf, got, 0);
                    done += got;
                    progressf((int)(done * 100 / isz), L"Checking the ISO checksum... %d%%", (int)(done * 100 / isz));
                    if (cancelled()) { result = 2; goto done; }
                }
                UCHAR h[32]; BCryptFinishHash(hh, h, 32, 0);
                char hex[65]; for (int i = 0; i < 32; i++) sprintf(hex + i * 2, "%02x", h[i]);
                if (strcmp(hex, eh) != 0) {
                    wchar_t wh[65], we[65];
                    MultiByteToWideChar(CP_ACP, 0, hex, -1, wh, 65); MultiByteToWideChar(CP_ACP, 0, eh, -1, we, 65);
                    ulog(L"ERROR: checksum mismatch - the ISO is corrupt or not the expected build. Download it again.");
                    ulog(L"  expected %ls", we); ulog(L"  actual   %ls", wh);
                    goto done;
                }
                ulog(L"Checksum OK.");
                LARGE_INTEGER z; z.QuadPart = 0; SetFilePointerEx(iso, z, NULL, FILE_BEGIN);
            }
        }
    }

    /* --- re-check the target right before erasing --- */
    if (!d->isTest) {
        wchar_t windir[MAX_PATH]; GetWindowsDirectoryW(windir, MAX_PATH);
        DWORD sys[32]; int nsys = disks_of_path(windir, sys, 32);
        for (int k = 0; k < nsys; k++) if ((int)sys[k] == d->number) { ulog(L"ERROR: disk %d is the Windows disk. Refusing.", d->number); goto done; }
        if (nsys == 0 && !d->removable) { ulog(L"ERROR: cannot tell which disk Windows is on, so internal disks are refused."); goto done; }
        DWORD bd[32]; int nb = disks_of_boot_files(bd, 32);
        for (int k = 0; k < nb; k++) if ((int)bd[k] == d->number) {
            ulog(L"ERROR: disk %d holds Windows' boot files (EFI/system partition). Refusing.", d->number); goto done;
        }
        DWORD src[32]; int nsrc = disks_of_path(job->iso, src, 32);
        for (int k = 0; k < nsrc; k++) if ((int)src[k] == d->number) {
            ulog(L"ERROR: the ISO is stored on disk %d itself. Move the ISO to another disk first.", d->number); goto done;
        }
    }

    /* --- lock and dismount every volume on the target --- */
    if (!d->isTest && !lock_volumes(d->number, &L, TRUE)) goto done;
    if (L.n) ulog(L"Locked and dismounted %d volume(s).", L.n);

    /* --- open the target --- */
    disk = CreateFileW(d->path, GENERIC_READ | GENERIC_WRITE, FILE_SHARE_READ | FILE_SHARE_WRITE, NULL,
                       OPEN_EXISTING, FILE_FLAG_NO_BUFFERING | FILE_FLAG_WRITE_THROUGH, NULL);
    if (disk == INVALID_HANDLE_VALUE) {
        DWORD e = GetLastError(); win_error_text(e, et, 512);
        ulog(L"ERROR: cannot open the disk for writing: %ls. %ls", et, explain(e)); goto done;
    }

    if (!d->isTest) {
        DWORD br;
        /* Disk swapped since the list was made? */
        BYTE gbuf[512];
        if (DeviceIoControl(disk, IOCTL_DISK_GET_DRIVE_GEOMETRY_EX, NULL, 0, gbuf, sizeof(gbuf), &br, NULL)) {
            if (((DISK_GEOMETRY_EX*)gbuf)->DiskSize.QuadPart != d->size) {
                ulog(L"ERROR: disk %d changed since the list was made (was it unplugged?). Click Refresh and choose again.", d->number);
                goto done;
            }
        }
        /* Offline / read-only disks: clear those flags (not persistent). */
        NX_GET_DISK_ATTRIBUTES ga; ZeroMemory(&ga, sizeof(ga)); ga.Version = sizeof(ga);
        if (DeviceIoControl(disk, IOCTL_DISK_GET_DISK_ATTRIBUTES, NULL, 0, &ga, sizeof(ga), &br, NULL)
            && (ga.Attributes & (DISK_ATTRIBUTE_OFFLINE | DISK_ATTRIBUTE_READ_ONLY))) {
            NX_SET_DISK_ATTRIBUTES sa; ZeroMemory(&sa, sizeof(sa));
            sa.Version = sizeof(sa); sa.Persist = FALSE;
            sa.Attributes = 0; sa.AttributesMask = DISK_ATTRIBUTE_OFFLINE | DISK_ATTRIBUTE_READ_ONLY;
            if (DeviceIoControl(disk, IOCTL_DISK_SET_DISK_ATTRIBUTES, &sa, sizeof(sa), NULL, 0, &br, NULL))
                ulog(L"Cleared the disk's offline/read-only flags.");
            else
                ulog(L"WARNING: the disk is marked offline/read-only and the flags could not be cleared.");
        }
        /* Raw access to the whole disk, and hold the disk itself locked so
           Windows doesn't mount anything on it while it is being written. */
        DeviceIoControl(disk, FSCTL_ALLOW_EXTENDED_DASD_IO, NULL, 0, NULL, 0, &br, NULL);
        for (int t = 0; t < 10 && !diskLocked; t++) {
            diskLocked = DeviceIoControl(disk, FSCTL_LOCK_VOLUME, NULL, 0, NULL, 0, &br, NULL);
            if (!diskLocked) Sleep(200);
        }

        /* Remove the old partition table: turn the disk back into a blank
           ("uninitialised") one, so Windows drops its volumes. */
        CREATE_DISK cd; ZeroMemory(&cd, sizeof(cd)); cd.PartitionStyle = PARTITION_STYLE_RAW;
        if (!DeviceIoControl(disk, IOCTL_DISK_CREATE_DISK, &cd, sizeof(cd), NULL, 0, &br, NULL))
            DeviceIoControl(disk, IOCTL_DISK_DELETE_DRIVE_LAYOUT, NULL, 0, NULL, 0, &br, NULL);
        DeviceIoControl(disk, IOCTL_DISK_UPDATE_PROPERTIES, NULL, 0, NULL, 0, &br, NULL);
        /* Wait for its volumes to go away; lock any that are still there. */
        for (int t = 0; t < 20; t++) {
            Sleep(250);
            if (!lock_volumes(d->number, &L, FALSE)) break;
            if (L.fresh == 0 && t >= 3) break;
        }
        /* The backup GPT at the end of the disk. */
        LONGLONG tail = (d->size - 1024 * 1024) / sector * sector;
        if (tail > 0) {
            ZeroMemory(buf, 1024 * 1024);
            DWORD len = (DWORD)(d->size - tail) / sector * sector, e = 0;
            if (!write_at(disk, tail, buf, len, &e)) {
                win_error_text(e, et, 512);
                ulog(L"WARNING: could not clear the end of the disk (%ls).", et);
            }
        }
        ulog(L"Removed the old partition table.");
    }

    /* --- write ---
       The first 4 MiB (which holds the new partition table) is written last,
       so Windows doesn't spot NexaOS's partitions and mount them half-way. */
    {
        ulog(L"Writing...");
        LONGLONG done = 0, nchunks = (isz + CHUNK - 1) / CHUNK; DWORD t0 = GetTickCount();
        for (LONGLONG k = 1; k <= nchunks; k++) {
            LONGLONG c = (k == nchunks) ? 0 : k;          /* chunk 0 goes last */
            LONGLONG off = c * CHUNK;
            if (cancelled()) { result = 2; ulog(L"Cancelled. The disk is only partly written - write it again before using it."); goto done; }
            DWORD got = 0;
            LARGE_INTEGER o; o.QuadPart = off;
            if (!SetFilePointerEx(iso, o, NULL, FILE_BEGIN) || !ReadFile(iso, buf, CHUNK, &got, NULL) || got == 0) {
                win_error_text(GetLastError(), et, 512); ulog(L"ERROR: reading the ISO failed: %ls", et); goto done;
            }
            DWORD towrite = got;
            if (towrite % sector) { DWORD pad = sector - towrite % sector; ZeroMemory(buf + towrite, pad); towrite += pad; }
            DWORD e = 0; BOOL ok = FALSE;
            for (int t = 0; t < 4 && !ok; t++) {
                ok = write_at(disk, off, buf, towrite, &e);
                if (ok || d->isTest || (e != ERROR_ACCESS_DENIED && e != ERROR_SHARING_VIOLATION && e != ERROR_LOCK_VIOLATION)) break;
                /* Windows may have mounted something on the disk again: lock it and retry. */
                Sleep(500);
                lock_volumes(d->number, &L, FALSE);
            }
            if (!ok) {
                win_error_text(e, et, 512);
                wchar_t at[32]; fmt_size(off, at, 32);
                ulog(L"ERROR: write failed at %ls: %ls.", at, et);
                if (e == ERROR_ACCESS_DENIED) {
                    if (controlled_folder_access_on()) {
                        ulog(L"  Windows Security's \"Controlled folder access\" is ON, and it blocks programs from writing to disks.");
                        ulog(L"  Fix: Windows Security > Virus & threat protection > Manage ransomware protection >");
                        ulog(L"  Allow an app through Controlled folder access > Add an allowed app > choose NexaOS-Installer.exe,");
                        ulog(L"  then click Write again. (Or turn Controlled folder access off just while writing.)");
                    } else {
                        ulog(L"  Windows refused the write even though the disk's volumes were locked. This is usually");
                        ulog(L"  antivirus software guarding disks' boot sectors (look for \"MBR\", \"boot sector\" or");
                        ulog(L"  \"ransomware\" protection and allow NexaOS-Installer.exe), or a program still using the disk.");
                        ulog(L"  Also try: Disk Management > right-click each volume on this disk > Delete Volume, then Write again.");
                    }
                } else {
                    ulog(L"  %ls", explain(e));
                }
                goto done;
            }
            done += got;
            DWORD ms = GetTickCount() - t0; if (!ms) ms = 1;
            double mbs = (double)done / 1048576.0 / (ms / 1000.0);
            int eta = mbs > 0 ? (int)(((isz - done) / 1048576.0) / mbs) : 0;
            progressf((int)(done * 100 / isz), L"Writing... %d%%  (%.1f MB/s, about %d s left)", (int)(done * 100 / isz), mbs, eta);
        }
        if (!FlushFileBuffers(disk)) {
            DWORD e = GetLastError();
            if (e != ERROR_INVALID_FUNCTION) { win_error_text(e, et, 512); ulog(L"ERROR: flushing to the disk failed: %ls. %ls", et, explain(e)); goto done; }
        }
        wchar_t a[32]; fmt_size(done, a, 32);
        ulog(L"Wrote %ls in %lu s.", a, (unsigned long)((GetTickCount() - t0) / 1000));
    }

    /* --- verify --- */
    if (job->verify) {
        ulog(L"Verifying (reading the disk back)...");
        LARGE_INTEGER z; z.QuadPart = 0;
        SetFilePointerEx(disk, z, NULL, FILE_BEGIN);
        SetFilePointerEx(iso, z, NULL, FILE_BEGIN);
        LONGLONG done = 0;
        for (;;) {
            if (cancelled()) { result = 2; ulog(L"Verification cancelled."); goto done; }
            DWORD got = 0;
            if (!ReadFile(iso, buf, CHUNK, &got, NULL)) { ulog(L"ERROR: reading the ISO failed during verification."); goto done; }
            if (got == 0) break;
            DWORD toread = got; if (toread % sector) toread += sector - toread % sector;
            DWORD rd = 0;
            if (!ReadFile(disk, buf2, toread, &rd, NULL) || rd < got) {
                DWORD e = GetLastError(); win_error_text(e, et, 512);
                ulog(L"ERROR: reading the disk back failed: %ls. %ls", et, explain(e)); goto done;
            }
            if (memcmp(buf, buf2, got) != 0) {
                DWORD i = 0; while (i < got && buf[i] == buf2[i]) i++;
                ulog(L"ERROR: VERIFICATION FAILED - the disk differs from the ISO at byte %lld.", done + i);
                ulog(L"  The disk may be faulty. Do not boot from it; try writing again or use another disk.");
                goto done;
            }
            done += got;
            progressf((int)(done * 100 / isz), L"Verifying... %d%%", (int)(done * 100 / isz));
        }
        ulog(L"Verification passed: the disk matches the ISO byte-for-byte.");
    } else {
        ulog(L"Verification skipped (turned off).");
    }

    if (!d->isTest) {
        DWORD br;
        DeviceIoControl(disk, IOCTL_DISK_UPDATE_PROPERTIES, NULL, 0, NULL, 0, &br, NULL);
    }
    result = 0;

done:
    if (hh) BCryptDestroyHash(hh);
    if (alg) BCryptCloseAlgorithmProvider(alg, 0);
    if (disk != INVALID_HANDLE_VALUE) {
        DWORD br;
        if (diskLocked) DeviceIoControl(disk, FSCTL_UNLOCK_VOLUME, NULL, 0, NULL, 0, &br, NULL);
        CloseHandle(disk);
    }
    unlock_volumes(&L);
    if (iso != INVALID_HANDLE_VALUE) CloseHandle(iso);
    if (buf) VirtualFree(buf, 0, MEM_RELEASE);
    if (buf2) VirtualFree(buf2, 0, MEM_RELEASE);
    free(job);
    PostMessageW(g_main, WM_APP_DONE, (WPARAM)result, 0);
    return 0;
}

/* A problem found before writing starts: a message box normally; in the
   automated test mode, logged and reported as a failure instead. */
static void refuse(const wchar_t *text, const wchar_t *title, UINT icon) {
    if (g_autowrite) { log_append_ui(text); PostMessageW(g_main, WM_APP_DONE, 1, 0); return; }
    MessageBoxW(g_main, text, title, MB_OK | icon);
}

static void set_busy_ui(BOOL busy) {
    EnableWindow(g_write, !busy); EnableWindow(g_refresh, !busy); EnableWindow(g_browse, !busy);
    EnableWindow(g_list, !busy); EnableWindow(g_verify, !busy);
    EnableWindow(g_cancel, busy);
}

static void start_write(BOOL noConfirm) {
    if (g_busy) return;
    int sel = ListView_GetNextItem(g_list, -1, LVNI_SELECTED);
    if (sel < 0) { refuse(L"Click a disk in the list first.", L"NexaOS Installer", MB_ICONINFORMATION); return; }
    LVITEMW it; ZeroMemory(&it, sizeof(it)); it.mask = LVIF_PARAM; it.iItem = sel;
    ListView_GetItem(g_list, &it);
    int idx = (int)it.lParam;
    if (idx < 0 || idx >= g_ndisks) return;
    DiskInfo *d = &g_disks[idx];

    wchar_t iso[MAX_PATH]; GetWindowTextW(g_iso, iso, MAX_PATH);
    if (!iso[0]) { refuse(L"Choose the NexaOS ISO first (Browse...).", L"NexaOS Installer", MB_ICONINFORMATION); return; }
    int sig = check_iso_signature(iso);
    if (sig == 1) { refuse(L"The ISO file cannot be read.", L"NexaOS Installer", MB_ICONERROR); return; }
    if (sig == 2) { refuse(L"That is a compressed .xz file.\n\nDecompress it to NexaOS-*.iso first (for example with 7-Zip), then choose the .iso.", L"NexaOS Installer", MB_ICONERROR); return; }
    if (sig == 3) { refuse(L"That file is not an ISO image. Choose the NexaOS .iso file.", L"NexaOS Installer", MB_ICONERROR); return; }
    if (d->isSystem) {
        refuse(d->sysWhy == 2 ? L"That disk holds the files Windows needs to start (its EFI/system partition). Erasing it would stop Windows from booting, so it cannot be used."
                              : L"That is the disk Windows is running from. It cannot be used.", L"Blocked", MB_ICONERROR);
        return;
    }
    LONGLONG isz = 0; file_size(iso, &isz);
    if (isz > d->size) { refuse(L"That disk is smaller than the NexaOS image.", L"Too small", MB_ICONERROR); return; }

    if (!noConfirm) {
        wchar_t size[32], num[16]; fmt_size(d->size, size, 32);
        if (d->isTest) wcscpy(num, L"(test)"); else swprintf(num, 16, L"%d", d->number);
        wchar_t msg[2048];
        swprintf(msg, 2048,
            L"You are about to ERASE this disk:\n\n"
            L"    Disk %ls  -  %ls\n    %ls,  %ls\n    Volumes: %ls\n\n"
            L"Everything on it will be permanently lost, and NexaOS will be written to it.\n\nContinue?",
            num,
            d->model, size, d->conn, d->volumes[0] ? d->volumes : L"(empty - no volumes)");
        if (MessageBoxW(g_main, msg, L"Erase this disk?", MB_YESNO | MB_ICONWARNING | MB_DEFBUTTON2) != IDYES) return;
        if (!d->removable && !d->isTest) {
            if (MessageBoxW(g_main,
                    L"This is an INTERNAL disk, not a USB stick.\n\n"
                    L"Make sure it is your spare disk and holds nothing you need.\n\nReally erase it?",
                    L"Internal disk - are you sure?", MB_YESNO | MB_ICONWARNING | MB_DEFBUTTON2) != IDYES) return;
        }
    }

    Job *job = (Job*)malloc(sizeof(Job));
    if (!job) return;
    job->disk = *d;
    wcsncpy(job->iso, iso, MAX_PATH - 1); job->iso[MAX_PATH-1] = 0;
    job->verify = (SendMessageW(g_verify, BM_GETCHECK, 0, 0) == BST_CHECKED);

    g_busy = 1; g_cancelReq = 0;
    SetWindowTextW(g_log, L"");
    SendMessageW(g_prog, PBM_SETPOS, 0, 0);
    set_busy_ui(TRUE);
    SetWindowTextW(g_status, L"Starting...");
    HANDLE th = CreateThread(NULL, 0, write_thread, job, 0, NULL);
    if (!th) { free(job); g_busy = 0; set_busy_ui(FALSE); SetWindowTextW(g_status, L"Could not start."); return; }
    CloseHandle(th);
}

static void browse_iso(void) {
    wchar_t file[MAX_PATH] = L"";
    OPENFILENAMEW ofn; ZeroMemory(&ofn, sizeof(ofn));
    ofn.lStructSize = sizeof(ofn); ofn.hwndOwner = g_main;
    ofn.lpstrFilter = L"ISO images (*.iso)\0*.iso\0All files\0*.*\0";
    ofn.lpstrFile = file; ofn.nMaxFile = MAX_PATH;
    ofn.lpstrTitle = L"Choose the NexaOS ISO";
    ofn.Flags = OFN_FILEMUSTEXIST | OFN_PATHMUSTEXIST;
    if (GetOpenFileNameW(&ofn)) { SetWindowTextW(g_iso, file); update_iso_info(); fill_list(); }
}

/* ------------------------------------------------------------ window */

static HWND mk(DWORD ex, const wchar_t *cls, const wchar_t *txt, DWORD style, int x, int y, int w, int h, int id) {
    HWND c = CreateWindowExW(ex, cls, txt, style | WS_CHILD | WS_VISIBLE, S(x), S(y), S(w), S(h),
                             g_main, (HMENU)(INT_PTR)id, g_inst, NULL);
    SendMessageW(c, WM_SETFONT, (WPARAM)g_font, TRUE);
    return c;
}

static void make_fonts(void) {
    NONCLIENTMETRICSW ncm; ZeroMemory(&ncm, sizeof(ncm)); ncm.cbSize = sizeof(ncm);
    SystemParametersInfoW(SPI_GETNONCLIENTMETRICS, sizeof(ncm), &ncm, 0);
    LOGFONTW lf = ncm.lfMessageFont;
    lf.lfHeight = -MulDiv(9, g_dpi, 72);
    g_font = CreateFontIndirectW(&lf);
    lf.lfHeight = -MulDiv(14, g_dpi, 72); lf.lfWeight = FW_SEMIBOLD;
    g_bold = CreateFontIndirectW(&lf);
    LOGFONTW mf; ZeroMemory(&mf, sizeof(mf));
    mf.lfHeight = -MulDiv(9, g_dpi, 72); wcscpy(mf.lfFaceName, L"Consolas");
    g_mono = CreateFontIndirectW(&mf);
}

static LRESULT CALLBACK WndProc(HWND hwnd, UINT msg, WPARAM wp, LPARAM lp) {
    switch (msg) {
    case WM_CREATE: {
        g_main = hwnd;
        HWND t = mk(0, L"STATIC", L"Install NexaOS onto a disk", SS_LEFT, 16, 10, 724, 28, 0);
        SendMessageW(t, WM_SETFONT, (WPARAM)g_bold, TRUE);
        mk(0, L"STATIC", L"Writes the NexaOS image to the disk you choose. That disk is completely erased; your Windows disk is never touched.",
           SS_LEFT, 16, 40, 724, 18, 0);

        mk(0, L"BUTTON", L"1.  NexaOS image (ISO)", BS_GROUPBOX, 12, 64, 732, 84, 0);
        g_iso    = mk(WS_EX_CLIENTEDGE, L"EDIT", L"", ES_AUTOHSCROLL | ES_READONLY, 26, 88, 590, 24, IDC_ISO);
        g_browse = mk(0, L"BUTTON", L"Browse...", BS_PUSHBUTTON | WS_TABSTOP, 624, 87, 106, 26, IDC_BROWSE);
        g_isoinfo= mk(0, L"STATIC", L"", SS_LEFT, 26, 118, 704, 18, IDC_ISOINFO);

        mk(0, L"BUTTON", L"2.  Disk to write to", BS_GROUPBOX, 12, 154, 732, 236, 0);
        g_list = CreateWindowExW(WS_EX_CLIENTEDGE, WC_LISTVIEWW, L"",
            WS_CHILD | WS_VISIBLE | WS_TABSTOP | LVS_REPORT | LVS_SINGLESEL | LVS_SHOWSELALWAYS,
            S(26), S(176), S(704), S(166), hwnd, (HMENU)IDC_LIST, g_inst, NULL);
        SendMessageW(g_list, WM_SETFONT, (WPARAM)g_font, TRUE);
        ListView_SetExtendedListViewStyle(g_list, LVS_EX_FULLROWSELECT | LVS_EX_GRIDLINES | LVS_EX_DOUBLEBUFFER);
        {
            struct { const wchar_t *t; int w; } cols[] = {
                { L"Disk", 44 }, { L"Model", 170 }, { L"Size", 72 }, { L"Connection", 112 },
                { L"Volumes", 172 }, { L"Status", 124 } };
            LVCOLUMNW c; ZeroMemory(&c, sizeof(c)); c.mask = LVCF_TEXT | LVCF_WIDTH | LVCF_SUBITEM;
            for (int i = 0; i < 6; i++) { c.iSubItem = i; c.pszText = (LPWSTR)cols[i].t; c.cx = S(cols[i].w); ListView_InsertColumn(g_list, i, &c); }
        }
        g_refresh = mk(0, L"BUTTON", L"Refresh", BS_PUSHBUTTON | WS_TABSTOP, 26, 350, 100, 28, IDC_REFRESH);
        mk(0, L"STATIC", L"The disk Windows runs from is shown in red and cannot be chosen.", SS_LEFT, 136, 356, 594, 18, 0);

        g_verify = mk(0, L"BUTTON", L"Verify after writing (recommended)", BS_AUTOCHECKBOX | WS_TABSTOP, 16, 400, 300, 22, IDC_VERIFY);
        SendMessageW(g_verify, BM_SETCHECK, BST_CHECKED, 0);
        g_write  = mk(0, L"BUTTON", L"Write NexaOS", BS_DEFPUSHBUTTON | WS_TABSTOP, 520, 396, 112, 30, IDC_WRITE);
        g_cancel = mk(0, L"BUTTON", L"Cancel", BS_PUSHBUTTON | WS_TABSTOP, 640, 396, 104, 30, IDC_CANCEL);
        EnableWindow(g_cancel, FALSE);

        g_prog = CreateWindowExW(0, PROGRESS_CLASSW, L"", WS_CHILD | WS_VISIBLE, S(16), S(436), S(728), S(20), hwnd, (HMENU)IDC_PROGRESS, g_inst, NULL);
        SendMessageW(g_prog, PBM_SETRANGE, 0, MAKELPARAM(0, 100));
        g_status = mk(0, L"STATIC", L"", SS_LEFT, 16, 460, 728, 18, IDC_STATUS);
        g_log = mk(WS_EX_CLIENTEDGE, L"EDIT", L"", WS_VSCROLL | ES_MULTILINE | ES_READONLY | ES_AUTOVSCROLL, 16, 482, 728, 128, IDC_LOG);
        SendMessageW(g_log, WM_SETFONT, (WPARAM)g_mono, TRUE);

        if (!is_elevated()) log_append_ui(L"WARNING: not running as administrator - disks cannot be listed or written. Right-click the app and choose 'Run as administrator'.");
        autodetect_iso();
        update_iso_info();
        refresh_disks();

        if (g_autowrite) {
            for (int i = 0; i < g_ndisks; i++) if (g_disks[i].isTest) {
                ListView_SetItemState(g_list, i, LVIS_SELECTED | LVIS_FOCUSED, LVIS_SELECTED | LVIS_FOCUSED);
            }
            PostMessageW(hwnd, WM_COMMAND, MAKEWPARAM(IDC_WRITE, 0xBEEF), 0);
        }
        return 0;
    }
    case WM_COMMAND:
        switch (LOWORD(wp)) {
        case IDC_BROWSE:  browse_iso(); return 0;
        case IDC_REFRESH: if (!g_busy) refresh_disks(); return 0;
        case IDC_WRITE:   start_write(HIWORD(wp) == 0xBEEF); return 0;
        case IDC_CANCEL:  if (g_busy) { InterlockedExchange(&g_cancelReq, 1); SetWindowTextW(g_status, L"Cancelling..."); } return 0;
        }
        return 0;
    case WM_NOTIFY: {
        NMHDR *nh = (NMHDR*)lp;
        if (nh->idFrom == IDC_LIST && nh->code == NM_CUSTOMDRAW) {
            NMLVCUSTOMDRAW *cd = (NMLVCUSTOMDRAW*)lp;
            if (cd->nmcd.dwDrawStage == CDDS_PREPAINT) return CDRF_NOTIFYITEMDRAW;
            if (cd->nmcd.dwDrawStage == CDDS_ITEMPREPAINT) {
                int idx = (int)cd->nmcd.lItemlParam;
                if (idx >= 0 && idx < g_ndisks) {
                    wchar_t iso[MAX_PATH]; GetWindowTextW(g_iso, iso, MAX_PATH);
                    LONGLONG isz = 0; file_size(iso, &isz);
                    if (g_disks[idx].isSystem) cd->clrText = RGB(190, 0, 0);
                    else if (isz && g_disks[idx].size < isz) cd->clrText = RGB(130, 130, 130);
                }
                return CDRF_DODEFAULT;
            }
        }
        return 0;
    }
    case WM_APP_LOG: {
        wchar_t *s = (wchar_t*)lp; log_append_ui(s); free(s); return 0;
    }
    case WM_APP_PROGRESS: {
        SendMessageW(g_prog, PBM_SETPOS, wp, 0);
        if (lp) { SetWindowTextW(g_status, (wchar_t*)lp); free((void*)lp); }
        return 0;
    }
    case WM_APP_DONE: {
        int r = (int)wp;
        g_busy = 0;
        set_busy_ui(FALSE);
        g_exitCode = r;
        if (r == 0) {
            refresh_disks();
            SendMessageW(g_prog, PBM_SETPOS, 100, 0);
            SetWindowTextW(g_status, L"Done - NexaOS was written to the disk.");
            log_append_ui(L"Done.");
            if (!g_autowrite)
                MessageBoxW(hwnd,
                    L"NexaOS was written successfully.\n\n"
                    L"Next:\n"
                    L"  1. If Windows says the disk needs formatting, click Cancel - that is normal.\n"
                    L"  2. Restart and choose this disk in your PC's boot menu (often F12, F11, F9 or Esc).\n"
                    L"  3. At the NexaOS lock screen press Enter (no password).\n"
                    L"  4. To keep your files, open Settings > System > Keep my files on this disk.",
                    L"Finished", MB_OK | MB_ICONINFORMATION);
        } else if (r == 2) {
            SetWindowTextW(g_status, L"Cancelled.");
        } else {
            SetWindowTextW(g_status, L"Failed - see the details below.");
            if (!g_autowrite)
                MessageBoxW(hwnd, L"Writing did not complete. The details are in the box at the bottom of the window.",
                            L"Failed", MB_OK | MB_ICONERROR);
        }
        if (g_autowrite) {
            wchar_t lf[MAX_PATH];
            if (GetEnvironmentVariableW(L"NEXA_TEST_LOG", lf, MAX_PATH)) {
                int n = GetWindowTextLengthW(g_log);
                wchar_t *t = (wchar_t*)calloc(n + 1, sizeof(wchar_t));
                if (t) {
                    GetWindowTextW(g_log, t, n + 1);
                    int bn = WideCharToMultiByte(CP_UTF8, 0, t, -1, NULL, 0, NULL, NULL);
                    char *b = (char*)malloc(bn);
                    if (b) {
                        WideCharToMultiByte(CP_UTF8, 0, t, -1, b, bn, NULL, NULL);
                        HANDLE f = CreateFileW(lf, GENERIC_WRITE, 0, NULL, CREATE_ALWAYS, 0, NULL);
                        if (f != INVALID_HANDLE_VALUE) { DWORD w; WriteFile(f, b, (DWORD)strlen(b), &w, NULL); CloseHandle(f); }
                        free(b);
                    }
                    free(t);
                }
            }
            SetTimer(hwnd, 1, 2500, NULL);
        }
        return 0;
    }
    case WM_TIMER:
        KillTimer(hwnd, 1);
        DestroyWindow(hwnd);
        return 0;
    case WM_CLOSE:
        if (g_busy) {
            if (MessageBoxW(hwnd, L"NexaOS is still being written. Quitting now leaves the disk unusable until it is written again.\n\nQuit anyway?",
                            L"Still writing", MB_YESNO | MB_ICONWARNING | MB_DEFBUTTON2) != IDYES) return 0;
            InterlockedExchange(&g_cancelReq, 1);
        }
        DestroyWindow(hwnd);
        return 0;
    case WM_DESTROY:
        PostQuitMessage(g_exitCode);
        return 0;
    }
    return DefWindowProcW(hwnd, msg, wp, lp);
}

int WINAPI WinMain(HINSTANCE hInst, HINSTANCE hPrev, LPSTR cmd, int show) {
    (void)hPrev; (void)cmd;
    g_inst = hInst;
    {
        HDC dc = GetDC(NULL); g_dpi = GetDeviceCaps(dc, LOGPIXELSY); ReleaseDC(NULL, dc);
        if (g_dpi < 96) g_dpi = 96;
    }
    wchar_t aw[8];
    g_autowrite = GetEnvironmentVariableW(L"NEXA_TEST_AUTOWRITE", aw, 8) > 0;

    INITCOMMONCONTROLSEX icc = { sizeof(icc), ICC_LISTVIEW_CLASSES | ICC_PROGRESS_CLASS | ICC_STANDARD_CLASSES };
    InitCommonControlsEx(&icc);
    make_fonts();

    WNDCLASSW wc; ZeroMemory(&wc, sizeof(wc));
    wc.lpfnWndProc = WndProc;
    wc.hInstance = hInst;
    wc.hCursor = LoadCursor(NULL, IDC_ARROW);
    wc.hbrBackground = (HBRUSH)(COLOR_BTNFACE + 1);
    wc.lpszClassName = L"NexaOSInstallerWnd";
    wc.hIcon = LoadIcon(NULL, IDI_APPLICATION);
    RegisterClassW(&wc);

    RECT rc = { 0, 0, S(756), S(622) };
    DWORD style = WS_OVERLAPPED | WS_CAPTION | WS_SYSMENU | WS_MINIMIZEBOX;
    AdjustWindowRect(&rc, style, FALSE);
    HWND h = CreateWindowExW(0, wc.lpszClassName, L"NexaOS Installer", style,
        CW_USEDEFAULT, CW_USEDEFAULT, rc.right - rc.left, rc.bottom - rc.top, NULL, NULL, hInst, NULL);
    if (!h) return 1;
    ShowWindow(h, show); UpdateWindow(h);

    MSG m;
    while (GetMessageW(&m, NULL, 0, 0) > 0) {
        if (!IsDialogMessageW(h, &m)) { TranslateMessage(&m); DispatchMessageW(&m); }
    }
    return (int)m.wParam;
}
