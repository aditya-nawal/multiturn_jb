param(
    [string]$HostAlias = "nus-pc",
    [switch]$Test,
    [string]$RemoteCommand = ""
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

Assert-TailscaleReady

# In test mode, force key-only auth and run a quick non-interactive check.
if ($Test) {
    ssh -o BatchMode=yes -o NumberOfPasswordPrompts=0 -o KbdInteractiveAuthentication=no -o PasswordAuthentication=no -o PreferredAuthentications=publickey $HostAlias "echo ssh-script-ok"
    exit $LASTEXITCODE
}

if ($RemoteCommand -ne "") {
    ssh $HostAlias $RemoteCommand
    exit $LASTEXITCODE
}

# Default behavior: open an interactive SSH session.
ssh $HostAlias
exit $LASTEXITCODE
