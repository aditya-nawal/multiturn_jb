# watch_and_sync.ps1
# Polls the project folder every 2 seconds and SCPs any changed source files
# to the NUS PC immediately. Works reliably with OneDrive-managed folders.
#
# Usage:
#   .\watch_and_sync.ps1                          # watches Paper_2 project
#   .\watch_and_sync.ps1 -ProjectPath "C:\path"   # watches a different folder
#   .\watch_and_sync.ps1 -DryRun                  # print what would be SCPed, don't SCP
#
# Requirements: Tailscale must be running, ssh nus-pc must be reachable.

param(
    [string]$ProjectPath = "C:\Users\Admin\OneDrive - National University of Singapore\Paper_2_Retrieval_admission",
    [string]$RemoteAlias = "nus-pc",
    [string]$RemoteBase  = "C:/p2",
    [int]$PollIntervalSec = 2,
    [switch]$DryRun
)

# ── Duplicate guard ───────────────────────────────────────────────────────────
$existing = Get-WmiObject Win32_Process |
    Where-Object { $_.ProcessId -ne $PID -and $_.Name -eq 'powershell.exe' -and $_.CommandLine -like "*watch_and_sync.ps1*" }
if ($existing) {
    Write-Host "watch_and_sync already running (PID $($existing.ProcessId)). Nothing to do."
    exit 0
}

# ── Scope: only these extensions get synced ──────────────────────────────────
$SYNC_EXTENSIONS = @(".py", ".yaml", ".yml", ".json")

# ── Exclude: skip files whose path contains any of these substrings ───────────
$EXCLUDE_SUBSTRINGS = @(
    "__pycache__",
    "\.pyc",
    [System.IO.Path]::DirectorySeparatorChar + ".git" + [System.IO.Path]::DirectorySeparatorChar,
    "\outputs\",
    "\output\",
    "\.venv\",
    "\node_modules\"
)

function Should-Sync($fullPath) {
    $ext = [System.IO.Path]::GetExtension($fullPath).ToLower()
    if ($SYNC_EXTENSIONS -notcontains $ext) { return $false }
    foreach ($sub in $EXCLUDE_SUBSTRINGS) {
        if ($fullPath -like "*$sub*") { return $false }
    }
    return $true
}

function Sync-File($fullPath) {
    $relativePath = $fullPath.Substring($ProjectPath.Length).TrimStart("\").Replace("\", "/")
    $remoteTarget = "${RemoteAlias}:${RemoteBase}/${relativePath}"
    $timestamp    = Get-Date -Format "HH:mm:ss"

    if ($DryRun) {
        Write-Host "[$timestamp] DRY-RUN  $relativePath" -ForegroundColor Cyan
        return
    }

    Write-Host "[$timestamp] CHANGED  $relativePath" -ForegroundColor Yellow -NoNewline
    $result = & scp $fullPath $remoteTarget 2>&1
    if ($LASTEXITCODE -eq 0) {
        Write-Host "  -> synced" -ForegroundColor Green
    } else {
        Write-Host "  -> FAILED: $result" -ForegroundColor Red
    }
}

# ── Verify SSH before starting ────────────────────────────────────────────────
Write-Host "Checking SSH connectivity to $RemoteAlias..." -NoNewline
$check = & ssh -o BatchMode=yes -o ConnectTimeout=8 $RemoteAlias "echo OK" 2>&1
if ($check -notmatch "OK") {
    Write-Host " FAILED" -ForegroundColor Red
    Write-Host "Cannot reach $RemoteAlias. Is Tailscale running? Run: tailscale up"
    exit 1
}
Write-Host " OK" -ForegroundColor Green

# ── Build initial snapshot of file modification times ────────────────────────
Write-Host ""
Write-Host "Scanning project folder..."
$snapshot = @{}
Get-ChildItem -Path $ProjectPath -Recurse -File | ForEach-Object {
    if (Should-Sync $_.FullName) {
        $snapshot[$_.FullName] = $_.LastWriteTimeUtc
    }
}
Write-Host "Tracking $($snapshot.Count) files."
Write-Host ""
Write-Host "Watching : $ProjectPath"
Write-Host "Syncing  : $($SYNC_EXTENSIONS -join ', ')  ->  $RemoteAlias`:$RemoteBase"
Write-Host "Excluding: __pycache__, .git, outputs/, .venv/"
Write-Host "Polling  : every ${PollIntervalSec}s"
if ($DryRun) { Write-Host "Mode     : DRY RUN (no actual SCP)" -ForegroundColor Cyan }
Write-Host "Press Ctrl+C to stop."
Write-Host ""

# ── Poll loop ─────────────────────────────────────────────────────────────────
try {
    while ($true) {
        Start-Sleep -Seconds $PollIntervalSec

        Get-ChildItem -Path $ProjectPath -Recurse -File | ForEach-Object {
            if (-not (Should-Sync $_.FullName)) { return }

            $current = $_.LastWriteTimeUtc
            $known   = $snapshot[$_.FullName]

            if ($null -eq $known) {
                # New file appeared
                $snapshot[$_.FullName] = $current
                Sync-File $_.FullName
            } elseif ($current -gt $known) {
                # File was modified
                $snapshot[$_.FullName] = $current
                Sync-File $_.FullName
            }
        }
    }
} finally {
    Write-Host "`nWatcher stopped."
}
