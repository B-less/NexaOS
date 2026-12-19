#Requires -Version 5.1
<#
.SYNOPSIS
    Writes a NexaOS ISO onto a selected disk (normally a USB stick) so it can
    be booted on a real PC. The booted live system then installs NexaOS onto
    an internal disk with Nexa's own installer.

.DESCRIPTION
    This is a raw image writer (like Rufus / balenaEtcher) specialised for the
    NexaOS hybrid ISO. It is built to fail safely: it refuses the system disk,
    only offers removable disks unless you force otherwise, checks the ISO and
    the target before touching anything, and verifies the write afterwards by
    reading the disk back and comparing SHA-256.

    Run it as Administrator. The easiest way is to double-click
    Write-NexaOS-USB.cmd, which asks for elevation for you.

.PARAMETER IsoPath
    Path to NexaOS-*.iso. If omitted, the script looks next to itself and in
    your Downloads folder and, if it finds exactly one, uses it.

.PARAMETER DiskNumber
    The target disk number (as shown by this script or by `Get-Disk`). If
    omitted you are shown the disks and asked to choose.

.PARAMETER Sha256
    Expected SHA-256 of the ISO. If omitted, the script looks for a
    SHA256SUMS file next to the ISO and uses the line for this file name.
    If neither is available it warns and continues.

.PARAMETER AllowFixedDisk
    Permit choosing a non-removable (fixed) disk. This still never allows the
    disk Windows is running from. Use with great care: it erases that disk.

.PARAMETER SkipVerify
    Skip the read-back verification step. Not recommended.

.PARAMETER Yes
    Do not ask for the typed confirmation. The system disk is still refused.
    Intended for scripted use; be certain of -DiskNumber.

.EXAMPLE
    .\Write-NexaOS-USB.ps1
    Pick the ISO and disk interactively.

.EXAMPLE
    .\Write-NexaOS-USB.ps1 -IsoPath C:\Users\me\Downloads\NexaOS-3.2.0.iso -DiskNumber 2
#>
[CmdletBinding()]
param(
    [string]$IsoPath,
    [int]$DiskNumber = -1,
    [string]$Sha256,
    [switch]$AllowFixedDisk,
    [switch]$SkipVerify,
    [switch]$Yes,
    [switch]$ListLines,   # machine-readable disk list for the GUI, then exit
    [switch]$Porcelain    # emit STATUS/PROGRESS/LOG/DONE/ERR lines for the GUI
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$script:Porcelain = [bool]$Porcelain

function PStat([string]$s) { if ($script:Porcelain) { Write-Host "STATUS $s" } }
function PProg([int]$p)    { if ($script:Porcelain) { Write-Host ("PROGRESS {0}" -f [Math]::Min([Math]::Max($p,0),100)) } }

# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------
function Write-Head([string]$t) { Write-Host ""; Write-Host "== $t ==" -ForegroundColor Cyan }
function Write-Ok  ([string]$t) { Write-Host "  [ok] $t" -ForegroundColor Green }
function Write-Warn2([string]$t) { Write-Host "  [!]  $t" -ForegroundColor Yellow }
function Fail([string]$t) {
    if ($script:Porcelain) { Write-Host "ERR $t" }
    Write-Host ""
    Write-Host "ERROR: $t" -ForegroundColor Red
    Write-Host ""
    exit 1
}
function Format-Size([double]$bytes) {
    if ($bytes -ge 1PB) { return ("{0:N2} PB" -f ($bytes / 1PB)) }
    if ($bytes -ge 1TB) { return ("{0:N2} TB" -f ($bytes / 1TB)) }
    if ($bytes -ge 1GB) { return ("{0:N2} GB" -f ($bytes / 1GB)) }
    if ($bytes -ge 1MB) { return ("{0:N2} MB" -f ($bytes / 1MB)) }
    if ($bytes -ge 1KB) { return ("{0:N2} KB" -f ($bytes / 1KB)) }
    return ("{0} B" -f [int64]$bytes)
}

# ---------------------------------------------------------------------------
# Environment checks
# ---------------------------------------------------------------------------
function Assert-Windows {
    # On PowerShell 5.1 $IsWindows does not exist and the platform is Windows.
    $isWin = $true
    if (Get-Variable -Name IsWindows -Scope Global -ErrorAction SilentlyContinue) { $isWin = $IsWindows }
    if (-not $isWin) { Fail "This script runs on Windows only (it uses Windows disk management)." }
}

function Assert-Admin {
    $id = [System.Security.Principal.WindowsIdentity]::GetCurrent()
    $principal = New-Object System.Security.Principal.WindowsPrincipal($id)
    if (-not $principal.IsInRole([System.Security.Principal.WindowsBuiltInRole]::Administrator)) {
        Fail "Administrator rights are required. Right-click Write-NexaOS-USB.cmd and pick 'Run as administrator', or run this in an elevated PowerShell."
    }
}

function Assert-StorageModule {
    if (-not (Get-Command Get-Disk -ErrorAction SilentlyContinue)) {
        try { Import-Module Storage -ErrorAction Stop } catch {
            Fail "The Windows 'Storage' module is not available, so disks cannot be managed. This needs Windows 8/10/11 or Server 2012+."
        }
    }
}

# ---------------------------------------------------------------------------
# ISO resolution and checksum
# ---------------------------------------------------------------------------
function Resolve-Iso([string]$path) {
    if ($path) {
        if (-not (Test-Path -LiteralPath $path)) { Fail "ISO not found: $path" }
        $item = Get-Item -LiteralPath $path
    } else {
        $here = Split-Path -Parent $PSCommandPath
        $dirs = @($here, (Join-Path $env:USERPROFILE 'Downloads')) | Where-Object { $_ -and (Test-Path $_) } | Select-Object -Unique
        $found = @()
        foreach ($d in $dirs) {
            $found += Get-ChildItem -LiteralPath $d -Filter 'NexaOS-*.iso' -File -ErrorAction SilentlyContinue
        }
        $found = $found | Sort-Object LastWriteTime -Descending
        if ($found.Count -eq 0) {
            $xz = @()
            foreach ($d in $dirs) { $xz += Get-ChildItem -LiteralPath $d -Filter 'NexaOS-*.iso.xz' -File -ErrorAction SilentlyContinue }
            if ($xz.Count -gt 0) {
                Fail ("Found a compressed image ({0}) but not an .iso. Decompress it first (e.g. 7-Zip: right-click > 7-Zip > Extract Here), then run this again." -f $xz[0].Name)
            }
            Fail "No NexaOS-*.iso found next to this script or in Downloads. Pass -IsoPath <file>."
        }
        $item = $found[0]
        if ($found.Count -gt 1) { Write-Warn2 ("Several ISOs found; using the newest: {0}" -f $item.Name) }
    }

    if ($item.Extension -ieq '.xz') {
        Fail "That is a compressed .xz file. Decompress it to a plain .iso first (7-Zip, or `tar -xf` is not enough for .xz), then run this again."
    }
    if ($item.Length -lt 100MB) {
        Fail ("'{0}' is only {1} - that is too small to be a NexaOS ISO. Is it the right file (and fully downloaded)?" -f $item.Name, (Format-Size $item.Length))
    }
    try {
        $fs = [System.IO.File]::Open($item.FullName, 'Open', 'Read', 'Read')
        $fs.Close()
    } catch {
        Fail ("Cannot read '{0}': {1}. Close any program using it and try again." -f $item.Name, $_.Exception.Message)
    }
    return $item
}

function Get-ExpectedHash([System.IO.FileInfo]$iso, [string]$explicit) {
    if ($explicit) { return $explicit.Trim().ToLower() }
    $sumsFile = Join-Path $iso.DirectoryName 'SHA256SUMS'
    if (Test-Path -LiteralPath $sumsFile) {
        foreach ($line in Get-Content -LiteralPath $sumsFile) {
            # Lines look like: <hex>  NexaOS-3.2.0.iso
            if ($line -match ('^([0-9a-fA-F]{64})\s+\*?(.+?)\s*$')) {
                $name = Split-Path -Leaf ($matches[2].Trim())
                if ($name -ieq $iso.Name) { return $matches[1].ToLower() }
            }
        }
    }
    return $null
}

function Test-IsoHash([System.IO.FileInfo]$iso, [string]$expected) {
    if (-not $expected) {
        Write-Warn2 "No expected SHA-256 given and no SHA256SUMS file found - skipping checksum. The write will still be verified byte-for-byte against this file afterwards."
        return
    }
    Write-Host "  hashing the ISO (this takes a moment)..." -ForegroundColor DarkGray
    $actual = (Get-FileHash -LiteralPath $iso.FullName -Algorithm SHA256).Hash.ToLower()
    if ($actual -ne $expected) {
        Write-Host "    expected: $expected" -ForegroundColor Red
        Write-Host "    actual:   $actual" -ForegroundColor Red
        Fail "The ISO's checksum does not match. The file is corrupt or not the expected build - do not write it. Download it again."
    }
    Write-Ok "ISO checksum matches ($expected)"
}

# ---------------------------------------------------------------------------
# Disk discovery and selection
# ---------------------------------------------------------------------------
function Get-DiskRows {
    $disks = Get-Disk | Sort-Object Number
    $rows = @()
    foreach ($d in $disks) {
        $removable = ($d.BusType -eq 'USB' -or $d.BusType -eq 'SD' -or $d.BusType -eq 'MMC')
        $protected = ($d.IsSystem -or $d.IsBoot)
        $rows += [PSCustomObject]@{
            Number    = $d.Number
            Name      = $d.FriendlyName
            Size      = [double]$d.Size
            Bus       = $d.BusType
            Removable = $removable
            System    = [bool]$d.IsSystem
            Boot      = [bool]$d.IsBoot
            ReadOnly  = [bool]$d.IsReadOnly
            Offline   = ($d.OperationalStatus -ne 'Online')
            Protected = $protected
            Style     = $d.PartitionStyle
            Raw       = $d
        }
    }
    return $rows
}

function Get-DiskVolumes([int]$number) {
    # Returns a readable list of the volumes on a disk so the user can
    # recognise it: drive letter, label, filesystem and size.
    $out = @()
    try {
        $parts = Get-Partition -DiskNumber $number -ErrorAction SilentlyContinue
        foreach ($p in $parts) {
            $vol = $null
            try { $vol = Get-Volume -Partition $p -ErrorAction SilentlyContinue } catch { }
            $letter = if ($p.DriveLetter) { "$($p.DriveLetter):" } else { '(no letter)' }
            $label  = if ($vol -and $vol.FileSystemLabel) { $vol.FileSystemLabel } else { '' }
            $fs     = if ($vol -and $vol.FileSystem) { $vol.FileSystem } else { $p.Type }
            $sz     = Format-Size ([double]$p.Size)
            $desc   = ("{0}  {1}  {2}" -f $letter, $sz, $fs)
            if ($label) { $desc += "  `"$label`"" }
            $out += $desc
        }
    } catch { }
    return $out
}

function Show-Disks($rows) {
    Write-Host ""
    Write-Host ("  {0,-3} {1,-26} {2,-10} {3,-7} {4,-10} {5}" -f '#','Model','Size','Bus','Kind','Note') -ForegroundColor White
    Write-Host ("  " + ('-' * 74)) -ForegroundColor DarkGray
    foreach ($r in $rows) {
        $kind = if ($r.Removable) { 'removable' } else { 'fixed' }
        $note = ''
        if ($r.System -or $r.Boot) { $note = 'WINDOWS DISK - blocked' }
        elseif ($r.ReadOnly)       { $note = 'read-only / write-protected' }
        $color = if ($r.Protected) { 'Red' } elseif ($r.Removable) { 'Green' } else { 'Yellow' }
        Write-Host ("  {0,-3} {1,-26} {2,-10} {3,-7} {4,-10} {5}" -f `
            $r.Number, ($r.Name.Substring(0, [Math]::Min(26, $r.Name.Length))), (Format-Size $r.Size), $r.Bus, $kind, $note) -ForegroundColor $color
        # Show the volumes on this disk so you can confirm which one it is.
        $vols = Get-DiskVolumes $r.Number
        if ($vols.Count -eq 0) {
            Write-Host "        volumes: (none - empty/uninitialized disk)" -ForegroundColor DarkGray
        } else {
            foreach ($v in $vols) { Write-Host ("        volume: {0}" -f $v) -ForegroundColor DarkGray }
        }
    }
    Write-Host ""
}

function Select-TargetDisk($rows, [int]$preset, [bool]$allowFixed) {
    $eligible = $rows | Where-Object { -not $_.Protected -and ($allowFixed -or $_.Removable) }
    if (-not $eligible -or @($eligible).Count -eq 0) {
        if (-not $allowFixed) {
            Fail "No removable (USB/SD) disk was found. Plug in a USB stick and try again, or re-run with -AllowFixedDisk to target a fixed disk (dangerous)."
        }
        Fail "No eligible target disk found (every disk is the Windows system/boot disk, which is never allowed)."
    }

    if ($preset -ge 0) {
        $match = $rows | Where-Object { $_.Number -eq $preset }
        if (-not $match) { Fail "There is no disk number $preset. See the list above." }
        if ($match.Protected) { Fail "Disk $preset is the Windows system/boot disk and can never be the target." }
        if (-not $match.Removable -and -not $allowFixed) { Fail "Disk $preset is a fixed disk. Re-run with -AllowFixedDisk if you are certain." }
        return $match
    }

    while ($true) {
        $answer = Read-Host "Enter the disk number to WRITE TO (or 'q' to quit)"
        if ($answer -ieq 'q') { Write-Host "Cancelled."; exit 0 }
        $n = 0
        if (-not [int]::TryParse($answer, [ref]$n)) { Write-Warn2 "Type a disk number from the '#' column."; continue }
        $match = $rows | Where-Object { $_.Number -eq $n }
        if (-not $match) { Write-Warn2 "No disk number $n. Try again."; continue }
        if ($match.Protected) { Write-Warn2 "Disk $n is the Windows disk - not allowed. Choose another."; continue }
        if (-not $match.Removable -and -not $allowFixed) { Write-Warn2 "Disk $n is a fixed disk. Re-run with -AllowFixedDisk to allow it."; continue }
        return $match
    }
}

function Confirm-Destroy($target, [System.IO.FileInfo]$iso, [bool]$auto) {
    Write-Head "About to ERASE a disk"
    Write-Host ("  Target disk : #{0}  {1}" -f $target.Number, $target.Name)
    Write-Host ("  Capacity    : {0}" -f (Format-Size $target.Size))
    Write-Host ("  Kind        : {0} ({1})" -f ($(if ($target.Removable) {'removable'} else {'FIXED'}), $target.Bus))
    Write-Host ("  Writing     : {0} ({1})" -f $iso.Name, (Format-Size $iso.Length))
    Write-Host ""
    try {
        $vols = Get-Partition -DiskNumber $target.Number -ErrorAction SilentlyContinue |
                Get-Volume -ErrorAction SilentlyContinue |
                Where-Object { $_.DriveLetter }
        if ($vols) {
            $letters = ($vols | ForEach-Object { "$($_.DriveLetter): $($_.FileSystemLabel)" }) -join ', '
            Write-Host ("  Current volumes on it: {0}" -f $letters) -ForegroundColor Yellow
        }
    } catch { }
    Write-Host ""
    Write-Host "  EVERYTHING on this disk will be permanently erased." -ForegroundColor Red
    if ($auto) { Write-Warn2 "-Yes given: skipping typed confirmation."; return }

    $phrase = "ERASE $($target.Number)"
    Write-Host ("  To continue, type exactly:  {0}" -f $phrase) -ForegroundColor White
    $typed = Read-Host "  Confirmation"
    if ($typed -ne $phrase) { Write-Host "Confirmation did not match. Nothing was changed."; exit 0 }
}

# ---------------------------------------------------------------------------
# Prepare, write, verify, restore
# ---------------------------------------------------------------------------
function Prepare-Disk($target) {
    Write-Head "Preparing the disk"
    PStat "Preparing the disk"
    $n = $target.Number
    if ($target.ReadOnly) {
        try { Set-Disk -Number $n -IsReadOnly $false -ErrorAction Stop } catch {
            Fail "Disk $n is write-protected and it could not be cleared. If it has a physical lock switch, unlock it."
        }
    }
    # Remove partitions/volumes so nothing holds a lock on the sectors, then
    # take the disk offline for exclusive raw access.
    try {
        Clear-Disk -Number $n -RemoveData -RemoveOEM -Confirm:$false -ErrorAction Stop
        Write-Ok "cleared existing partitions"
    } catch {
        # A fresh/RAW disk may have nothing to clear - that is fine.
        if ($_.Exception.Message -match 'There is no partition|not initialized|no media') {
            Write-Ok "disk already has no partitions"
        } else {
            Write-Warn2 ("Clear-Disk said: {0}" -f $_.Exception.Message)
            Write-Warn2 "Trying to continue by taking the disk offline."
        }
    }
    try { Set-Disk -Number $n -IsOffline $true -ErrorAction Stop; Write-Ok "disk offline (exclusive access)" }
    catch { Fail ("Could not take disk $n offline for writing: {0}. Close Explorer windows or other tools using it." -f $_.Exception.Message) }
    Start-Sleep -Milliseconds 500
}

function Get-SectorSize($target) {
    $s = 512
    try { if ($target.Raw.LogicalSectorSize -gt 0) { $s = [int]$target.Raw.LogicalSectorSize } } catch { }
    return $s
}

function Write-Image([System.IO.FileInfo]$iso, $target) {
    Write-Head "Writing"
    PStat "Writing the image to disk"
    PProg 0
    $n = $target.Number
    $devPath = "\\.\PhysicalDrive$n"
    $sector = Get-SectorSize $target
    $bufSize = 4MB
    $total = $iso.Length
    if ($total -gt $target.Size) {
        Fail ("The ISO ({0}) is larger than disk $n ({1})." -f (Format-Size $total), (Format-Size $target.Size))
    }

    $src = $null; $dst = $null
    $written = [int64]0
    $sw = [System.Diagnostics.Stopwatch]::StartNew()
    try {
        $src = [System.IO.File]::Open($iso.FullName, 'Open', 'Read', 'Read')
        try {
            $dst = New-Object System.IO.FileStream($devPath,
                [System.IO.FileMode]::Open,
                [System.IO.FileAccess]::ReadWrite,
                [System.IO.FileShare]::ReadWrite)
        } catch {
            Fail ("Could not open $devPath for writing: {0}. The disk may be in use; unplug/replug it and retry." -f $_.Exception.Message)
        }

        $buffer = New-Object byte[] $bufSize
        while ($true) {
            $read = $src.Read($buffer, 0, $bufSize)
            if ($read -le 0) { break }

            # Raw device writes must be a whole number of sectors; pad the
            # final short chunk up to the next sector boundary with zeros.
            $toWrite = $read
            $rem = $read % $sector
            if ($rem -ne 0) {
                $pad = $sector - $rem
                [Array]::Clear($buffer, $read, $pad)
                $toWrite = $read + $pad
            }
            try {
                $dst.Write($buffer, 0, $toWrite)
            } catch {
                Fail ("Write failed at {0} of {1}: {2}. The disk may have been removed or has failed." -f (Format-Size $written), (Format-Size $total), $_.Exception.Message)
            }
            $written += $read
            $pct = [int](($written / $total) * 100)
            PProg $pct
            $secs = [Math]::Max($sw.Elapsed.TotalSeconds, 0.001)
            $rate = $written / $secs
            $eta = if ($rate -gt 0) { [int](($total - $written) / $rate) } else { 0 }
            Write-Progress -Activity "Writing $($iso.Name) to disk $n" `
                -Status ("{0} / {1}  ({2}/s)  ETA {3}s" -f (Format-Size $written), (Format-Size $total), (Format-Size $rate), $eta) `
                -PercentComplete ([Math]::Min($pct,100))
        }

        Write-Progress -Activity "Writing" -Completed
        try { $dst.Flush($true) } catch { $dst.Flush() }
        Write-Ok ("wrote {0} in {1:N0}s" -f (Format-Size $written), $sw.Elapsed.TotalSeconds)
    }
    finally {
        if ($dst) { $dst.Dispose() }
        if ($src) { $src.Dispose() }
    }
    return @{ Bytes = $written; Sector = $sector }
}

function Verify-Write([System.IO.FileInfo]$iso, $target, [int64]$bytes) {
    Write-Head "Verifying"
    PStat "Verifying the written data"
    PProg 0
    $n = $target.Number
    $devPath = "\\.\PhysicalDrive$n"
    $bufSize = 4MB

    $sha = [System.Security.Cryptography.SHA256]::Create()
    $isoSha = [System.Security.Cryptography.SHA256]::Create()
    $dev = $null; $isoFs = $null
    $read = [int64]0
    try {
        try {
            $dev = New-Object System.IO.FileStream($devPath,
                [System.IO.FileMode]::Open, [System.IO.FileAccess]::Read, [System.IO.FileShare]::ReadWrite)
        } catch {
            Write-Warn2 ("Could not reopen $devPath to verify: {0}. Skipping verification." -f $_.Exception.Message)
            return $true
        }
        $isoFs = [System.IO.File]::Open($iso.FullName, 'Open', 'Read', 'Read')
        $bufD = New-Object byte[] $bufSize
        $bufI = New-Object byte[] $bufSize
        $sw = [System.Diagnostics.Stopwatch]::StartNew()
        while ($read -lt $bytes) {
            $want = [int][Math]::Min([int64]$bufSize, $bytes - $read)
            $gotI = $isoFs.Read($bufI, 0, $want)
            if ($gotI -le 0) { break }
            # Read the same count from the device (device reads are sector sized;
            # we only hash the first $gotI bytes to match the ISO length).
            $off = 0
            while ($off -lt $gotI) {
                $g = $dev.Read($bufD, $off, $gotI - $off)
                if ($g -le 0) { break }
                $off += $g
            }
            $sha.TransformBlock($bufD, 0, $gotI, $null, 0) | Out-Null
            $isoSha.TransformBlock($bufI, 0, $gotI, $null, 0) | Out-Null
            $read += $gotI
            $pct = [int](($read / $bytes) * 100)
            PProg $pct
            Write-Progress -Activity "Verifying disk $n against the ISO" `
                -Status ("{0} / {1}" -f (Format-Size $read), (Format-Size $bytes)) -PercentComplete ([Math]::Min($pct,100))
        }
        Write-Progress -Activity "Verifying" -Completed
        $sha.TransformFinalBlock((New-Object byte[] 0), 0, 0) | Out-Null
        $isoSha.TransformFinalBlock((New-Object byte[] 0), 0, 0) | Out-Null
        $devHash = ([BitConverter]::ToString($sha.Hash) -replace '-', '').ToLower()
        $isoHash = ([BitConverter]::ToString($isoSha.Hash) -replace '-', '').ToLower()
        if ($devHash -eq $isoHash) {
            Write-Ok "verification passed - the disk matches the ISO byte-for-byte"
            return $true
        } else {
            Write-Host "    disk: $devHash" -ForegroundColor Red
            Write-Host "    iso:  $isoHash" -ForegroundColor Red
            Fail "Verification FAILED - the disk does not match the ISO. Do not boot it. The USB stick may be failing; try another."
        }
    }
    finally {
        if ($dev) { $dev.Dispose() }
        if ($isoFs) { $isoFs.Dispose() }
        $sha.Dispose(); $isoSha.Dispose()
    }
}

function Restore-Disk($target) {
    # Bring the disk back so Windows can see/eject it. Windows will not know the
    # hybrid-ISO filesystem and may offer to format it - that is normal; the
    # stick is bootable. We warn the user rather than format.
    try { Set-Disk -Number $target.Number -IsOffline $false -ErrorAction SilentlyContinue } catch { }
}

# ===========================================================================
# Main
# ===========================================================================
try {
    Write-Host ""
    Write-Host "  NexaOS USB writer" -ForegroundColor Cyan
    Write-Host "  Makes a bootable NexaOS disk. This ERASES the disk you pick." -ForegroundColor DarkGray

    Assert-Windows
    Assert-Admin
    Assert-StorageModule

    if ($ListLines) {
        foreach ($r in (Get-DiskRows)) {
            $vols = (Get-DiskVolumes $r.Number) -join ' ; '
            $rem  = if ($r.Removable) { 1 } else { 0 }
            $prot = if ($r.Protected) { 1 } else { 0 }
            $ro   = if ($r.ReadOnly)   { 1 } else { 0 }
            Write-Host ("DISK|{0}|{1}|{2}|{3}|{4}|{5}|{6}|{7}" -f `
                $r.Number, $r.Name, [int64]$r.Size, $r.Bus, $rem, $prot, $ro, $vols)
        }
        exit 0
    }

    if ($Porcelain) { $Yes = $true }

    Write-Head "ISO"
    PStat "Checking the ISO"
    $iso = Resolve-Iso $IsoPath
    Write-Ok ("using {0} ({1})" -f $iso.FullName, (Format-Size $iso.Length))
    $expected = Get-ExpectedHash $iso $Sha256
    Test-IsoHash $iso $expected

    Write-Head "Disks"
    $rows = Get-DiskRows
    Show-Disks $rows
    Write-Host "  Green = removable (safe to pick).  Red = Windows disk (blocked)." -ForegroundColor DarkGray
    $target = Select-TargetDisk $rows $DiskNumber ([bool]$AllowFixedDisk)

    # Re-read the chosen disk's live state right before the destructive step.
    $live = Get-Disk -Number $target.Number
    if ($live.IsSystem -or $live.IsBoot) { Fail "The chosen disk is the Windows system/boot disk. Refusing." }

    Confirm-Destroy $target $iso ([bool]$Yes)

    Prepare-Disk $target
    $result = Write-Image $iso $target
    if (-not $SkipVerify) {
        Verify-Write $iso $target $result.Bytes | Out-Null
    } else {
        Write-Warn2 "-SkipVerify given: not checking the written data."
    }
    Restore-Disk $target

    Write-Head "Done"
    Write-Ok "NexaOS has been written to disk $($target.Number) ($($target.Name))."
    Write-Host ""
    Write-Host "  Next steps:" -ForegroundColor White
    Write-Host "   1. If Windows pops up 'You need to format the disk', click Cancel." -ForegroundColor Gray
    Write-Host "      That is expected - the stick is bootable; Windows just can't read it." -ForegroundColor Gray
    Write-Host "   2. Safely eject the USB stick." -ForegroundColor Gray
    Write-Host "   3. Boot the target PC from it (often F12/F9/Esc at power-on for the" -ForegroundColor Gray
    Write-Host "      boot menu). On the lock screen press Enter (the live system has no" -ForegroundColor Gray
    Write-Host "      password), then open the Installer to put NexaOS on an internal disk." -ForegroundColor Gray
    Write-Host "   4. Wrote it to a spare internal disk instead? Boot that disk the same way," -ForegroundColor Gray
    Write-Host "      then use Settings > System > Keep my files on this disk." -ForegroundColor Gray
    Write-Host ""
    PStat "Done"
    PProg 100
    if ($script:Porcelain) { Write-Host "DONE" }
    exit 0
}
catch {
    if ($script:Porcelain) { Write-Host ("ERR {0}" -f $_.Exception.Message) }
    Write-Host ""
    Write-Host "UNEXPECTED ERROR: $($_.Exception.Message)" -ForegroundColor Red
    if ($_.ScriptStackTrace) { Write-Host $_.ScriptStackTrace -ForegroundColor DarkGray }
    # Best effort: try not to leave the disk offline.
    try { if ($target) { Set-Disk -Number $target.Number -IsOffline $false -ErrorAction SilentlyContinue } } catch { }
    exit 1
}
