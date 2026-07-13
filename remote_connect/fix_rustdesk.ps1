# fix_rustdesk.ps1
# Run this from the laptop when RustDesk connects but behaves oddly.
#
# KNOWN ISSUES AND HOW THIS SCRIPT RESOLVES THEM
# -----------------------------------------------
# 1. BLACK SCREEN / "Connected, waiting for image..."
#    Cause:  Multiple zombie rustdesk.exe processes accumulate in the user session
#            from repeated connect/disconnect cycles or service restarts.
#            They hold screen-capture handles and starve the new connection.
#    Fix:    Stop the service, force-kill ALL rustdesk.exe instances, wait for
#            CUDA/handle release, then start the service fresh.
#
# 2. MOUSE MOVES BUT CLICKS / KEYBOARD DO NOTHING (input not injected)
#    Cause:  RustDesk's RuntimeBroker_rustdesk.exe (the process that bridges
#            input from the SYSTEM service session into the user desktop session)
#            fails to spawn, usually after an unclean shutdown.
#    Fix:    A clean service restart (after killing all processes) forces
#            RuntimeBroker to re-launch correctly when the next connection arrives.
#
# 3. PRIVACY MODE BLOCKING INPUT (secondary cause of issue #2)
#    Cause:  privacy_mode = 'Y' in RustDesk_default.toml switches to a virtual
#            display. If the virtual display driver is not loaded correctly, input
#            injection fails silently.
#    Fix:    Ensure privacy_mode = 'N' in the remote config each time we reset.
#
# USAGE (from laptop PowerShell or from Claude Code terminal):
#   powershell -ExecutionPolicy Bypass -File ".\fix_rustdesk.ps1"
# Or trigger remotely (Claude Code already has SSH configured):
#   ssh nus-pc "powershell -ExecutionPolicy Bypass -File C:\p2\remote_connect\fix_rustdesk.ps1"

param(
    [ValidateSet("internal", "extend", "preserve")]
    [string]$DisplayMode = "internal",
    [switch]$HardenService
)

$ErrorActionPreference = "Continue"
$configPath = "C:\Users\e1374512\AppData\Roaming\RustDesk\config\RustDesk_default.toml"
$overlayDisableFlag = "C:\Users\e1374512\AppData\Local\RustDeskOverlay\disable.flag"
$serviceName = "rustdesk"

function Ensure-TomlOption {
    param(
        [string]$Path,
        [string]$Section,
        [string]$Key,
        [string]$Value
    )

    $content = ""
    if (Test-Path $Path) {
        $content = Get-Content $Path -Raw
    }

    if ($content -notmatch "(?m)^\[$([regex]::Escape($Section))\]\s*$") {
        if ($content -and -not $content.EndsWith("`n")) {
            $content += "`n"
        }
        $content += "[$Section]`n"
    }

    $keyPattern = "(?m)^\s*$([regex]::Escape($Key))\s*=\s*'.*?'\s*$"
    $newLine = "$Key = '$Value'"
    if ($content -match $keyPattern) {
        $content = [regex]::Replace($content, $keyPattern, $newLine)
    } else {
        if (-not $content.EndsWith("`n")) {
            $content += "`n"
        }
        $content += "$newLine`n"
    }

    [System.IO.File]::WriteAllText($Path, $content, [System.Text.Encoding]::ASCII)
}

Write-Host "=== RustDesk Fix Script ===" -ForegroundColor Cyan

# Optional hardening so RustDesk auto-recovers after reboot or crashes.
if ($HardenService) {
    Write-Host "`n[0/7] Hardening RustDesk service startup and recovery..." -ForegroundColor Yellow
    try {
        Set-Service -Name $serviceName -StartupType Automatic -ErrorAction Stop
        Write-Host "  Startup type set to Automatic"
    } catch {
        Write-Host "  WARNING: Could not set startup type (need elevated rights?)." -ForegroundColor Yellow
    }

    try {
        & sc.exe failure $serviceName reset= 86400 actions= restart/5000/restart/15000/restart/30000 | Out-Null
        & sc.exe failureflag $serviceName 1 | Out-Null
        Write-Host "  Recovery actions configured (restart on failure)."
    } catch {
        Write-Host "  WARNING: Could not configure service recovery actions." -ForegroundColor Yellow
    }
}

# Step 1: Stop the service gracefully
Write-Host "`n[1/7] Stopping RustDesk service..." -ForegroundColor Yellow
& net stop $serviceName 2>&1 | Out-Null
Start-Sleep -Seconds 2

# Step 2: Force-kill any remaining processes (zombie cleanup)
Write-Host "[2/7] Killing all rustdesk.exe processes..." -ForegroundColor Yellow
$procs = Get-Process -Name "rustdesk" -ErrorAction SilentlyContinue
if ($procs) {
    $procs | ForEach-Object {
        Write-Host "  Killing PID $($_.Id) (Session $($_.SessionId))"
        Stop-Process -Id $_.Id -Force -ErrorAction SilentlyContinue
    }
} else {
    Write-Host "  No processes found."
}

$bridge = Get-Process -Name "RuntimeBroker_rustdesk" -ErrorAction SilentlyContinue
if ($bridge) {
    $bridge | ForEach-Object {
        Write-Host "  Killing input bridge PID $($_.Id)"
        Stop-Process -Id $_.Id -Force -ErrorAction SilentlyContinue
    }
}

Start-Sleep -Seconds 3  # Allow handles to release

# Step 3: Ensure privacy_mode is off in config
Write-Host "[3/7] Ensuring privacy_mode = N in remote config..." -ForegroundColor Yellow
New-Item -ItemType Directory -Path (Split-Path $configPath -Parent) -Force | Out-Null
Ensure-TomlOption -Path $configPath -Section "options" -Key "privacy_mode" -Value "N"
Ensure-TomlOption -Path $configPath -Section "options" -Key "show_quality_monitor" -Value "Y"
Write-Host "  Config updated."

# Step 4: Keep overlay-disable flag in place to avoid old right-most-screen hook.
Write-Host "[4/7] Ensuring overlay disable flag exists..." -ForegroundColor Yellow
New-Item -ItemType Directory -Path (Split-Path $overlayDisableFlag -Parent) -Force | Out-Null
if (-not (Test-Path $overlayDisableFlag)) {
    New-Item -ItemType File -Path $overlayDisableFlag -Force | Out-Null
    Write-Host "  Created disable flag."
} else {
    Write-Host "  Disable flag already present."
}

# Step 5: Apply display mode based on desired profile.
Write-Host "[5/7] Applying display mode profile: $DisplayMode" -ForegroundColor Yellow
if ($DisplayMode -eq "internal") {
    Start-Process "$env:WINDIR\System32\DisplaySwitch.exe" -ArgumentList "/internal" -WindowStyle Hidden
    Start-Sleep -Seconds 2
} elseif ($DisplayMode -eq "extend") {
    Start-Process "$env:WINDIR\System32\DisplaySwitch.exe" -ArgumentList "/extend" -WindowStyle Hidden
    Start-Sleep -Seconds 2
} else {
    Write-Host "  Preserving current display mode."
}

# Step 6: Start the service clean
Write-Host "[6/7] Starting RustDesk service..." -ForegroundColor Yellow
& net start $serviceName 2>&1 | Out-Null
Start-Sleep -Seconds 2

# Step 7: Verify
Write-Host "[7/7] Verifying status..." -ForegroundColor Yellow
$procs = Get-Process -Name "rustdesk" -ErrorAction SilentlyContinue
$svc = (Get-Service -Name $serviceName -ErrorAction SilentlyContinue).Status
$screenCount = "unknown"
try {
    Add-Type -AssemblyName System.Windows.Forms -ErrorAction SilentlyContinue
    $screenCount = [System.Windows.Forms.Screen]::AllScreens.Count
} catch {
    $screenCount = "unavailable"
}

Write-Host "`n=== Result ===" -ForegroundColor Cyan
Write-Host "Service status : $svc"
Write-Host "Display profile: $DisplayMode"
Write-Host "Display count  : $screenCount"
Write-Host "Processes      :"
if ($procs) {
    $procs | ForEach-Object {
        $sessionLabel = if ($_.SessionId -eq 0) { "service" } else { "user-desktop" }
        Write-Host "  PID $($_.Id) - Session $($_.SessionId) ($sessionLabel)"
    }
} else {
    Write-Host "  WARNING: No rustdesk.exe running after restart!" -ForegroundColor Red
}

Write-Host "`nDone. Reconnect RustDesk on the laptop now." -ForegroundColor Green
