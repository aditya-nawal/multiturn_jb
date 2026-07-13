param(
    [string]$HostAlias = "nus-pc",
    [switch]$Test,
    [string]$RemoteCommand = "",
    [ValidateSet("cmd", "powershell", "default")]
    [string]$Shell = "cmd",
    [string]$RemoteRoot = "C:\p2"
)

function Get-HostNameFromAlias {
    param([string]$Alias)

    $configPath = Join-Path $HOME ".ssh\config"
    if (-not (Test-Path $configPath)) {
        return $null
    }

    $lines = Get-Content $configPath
    $inBlock = $false
    foreach ($line in $lines) {
        if ($line -match '^\s*Host\s+(.+)$') {
            $hostName = $Matches[1].Trim()
            $inBlock = ($hostName -eq $Alias)
            continue
        }
        if ($inBlock -and $line -match '^\s*HostName\s+(.+)$') {
            return $Matches[1].Trim()
        }
    }

    return $null
}

function Assert-TailscaleReady {
    # Quick local health check so we fail fast with a clear reason.
    $null = tailscale ip -4 2>$null
    if ($LASTEXITCODE -ne 0) {
        Write-Error "Tailscale is not ready on this laptop. Open Tailscale app and wait until connected, then retry."
        exit 2
    }

    $target = Get-HostNameFromAlias -Alias $HostAlias
    if (-not $target) {
        return
    }

    $tcp = Test-NetConnection $target -Port 22 -WarningAction SilentlyContinue
    if (-not $tcp.TcpTestSucceeded) {
        Write-Error "Target '$HostAlias' ($target) is reachable on Tailnet but SSH port 22 is not responding. Remote PC may be asleep/offline or SSH service may be down."
        exit 3
    }
}

function New-RemoteInvocation {
    param(
        [ValidateSet("cmd", "powershell", "default")]
        [string]$ShellMode,
        [string]$WorkingDir,
        [string]$CommandText,
        [switch]$Interactive
    )

    switch ($ShellMode) {
        "cmd" {
            $escapedDir = $WorkingDir.Replace('"', '""')
            if ($Interactive) {
                return "cmd /k ""cd /d $escapedDir"""
            }

            $escapedCommand = $CommandText.Replace('"', '""')
            return "cmd /c ""cd /d $escapedDir && $escapedCommand"""
        }

        "powershell" {
            $escapedDir = $WorkingDir.Replace("'", "''")
            if ($Interactive) {
                return "powershell -NoLogo -NoProfile -NoExit -Command ""Set-Location '$escapedDir'"""
            }

            $escapedCommand = $CommandText.Replace('"', '""')
            return "powershell -NoLogo -NoProfile -Command ""Set-Location '$escapedDir'; $escapedCommand"""
        }

        default {
            if ($Interactive) {
                return $null
            }

            return $CommandText
        }
    }
}

Assert-TailscaleReady

# In test mode, force key-only auth and run a quick non-interactive check.
if ($Test) {
    $testCommand = New-RemoteInvocation -ShellMode $Shell -WorkingDir $RemoteRoot -CommandText "echo ssh-script-ok"
    if ($null -eq $testCommand) {
        $testCommand = "echo ssh-script-ok"
    }

    ssh -o BatchMode=yes -o NumberOfPasswordPrompts=0 -o KbdInteractiveAuthentication=no -o PasswordAuthentication=no -o PreferredAuthentications=publickey $HostAlias $testCommand
    exit $LASTEXITCODE
}

if ($RemoteCommand -ne "") {
    $remoteInvocation = New-RemoteInvocation -ShellMode $Shell -WorkingDir $RemoteRoot -CommandText $RemoteCommand
    ssh $HostAlias $remoteInvocation
    exit $LASTEXITCODE
}

# Default behavior: open an interactive SSH session in the requested shell.
$interactiveInvocation = New-RemoteInvocation -ShellMode $Shell -WorkingDir $RemoteRoot -Interactive
if ($null -eq $interactiveInvocation) {
    ssh $HostAlias
} else {
    ssh -t $HostAlias $interactiveInvocation
}
exit $LASTEXITCODE
