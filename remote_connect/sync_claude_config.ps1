# sync_claude_config.ps1
# Syncs shared Claude Code configuration between NUS PC and Laptop.
# Run from EITHER machine. Detects hostname and pulls/pushes accordingly.
#
# Usage:
#   .\sync_claude_config.ps1              # pull from the other machine (default)
#   .\sync_claude_config.ps1 -Direction push
#   .\sync_claude_config.ps1 -Direction both
#   .\sync_claude_config.ps1 -DryRun     # preview only
#
# What gets synced (user-authored, shared config):
#   - commands/           (slash commands)
#   - CLAUDE.md           (global instructions)
#   - dgx_gpu_rules.md   (GPU rules)
#
# NOT synced (machine-specific / ephemeral):
#   - .credentials.json, settings.json, sessions/, history.jsonl,
#     cache/, plans/, todos/, projects/

param(
    [ValidateSet("pull", "push", "both")]
    [string]$Direction = "pull",
    [switch]$DryRun
)

$hostname = & hostname

# Machine detection
if ($hostname -eq "DESKTOP-8J375JV") {
    $machine = "laptop"
    $localClaude  = "C:/Users/Admin/.claude"
    $remoteClaude = "C:/Users/e1374512/.claude"
    $remoteHost   = "nus-pc"
} elseif ($hostname -eq "nv5997442958781") {
    $machine = "nus-pc"
    $localClaude  = "C:/Users/e1374512/.claude"
    $remoteClaude = "C:/Users/Admin/.claude"
    $remoteHost   = "laptop"
} else {
    Write-Host "Unknown hostname '$hostname'." -ForegroundColor Red
    exit 1
}

Write-Host "Machine : $machine" -ForegroundColor Cyan
Write-Host "Direction: $Direction" -ForegroundColor Cyan
if ($DryRun) { Write-Host "[DRY RUN]" -ForegroundColor Yellow }

# Items to sync — use forward slashes for scp compatibility
$syncItems = @(
    @{ Type = "dir";  Name = "commands" },
    @{ Type = "file"; Name = "CLAUDE.md" },
    @{ Type = "file"; Name = "dgx_gpu_rules.md" }
)

function Run-Scp {
    param([string]$Args)
    $proc = Start-Process -FilePath "scp" -ArgumentList $Args `
        -NoNewWindow -Wait -PassThru -RedirectStandardError "$env:TEMP\scp_err.txt"
    if ($proc.ExitCode -ne 0) {
        $err = Get-Content "$env:TEMP\scp_err.txt" -ErrorAction SilentlyContinue
        Write-Host "    FAILED: $err" -ForegroundColor Red
        return $false
    }
    return $true
}

function Sync-Pull {
    Write-Host "`n--- Pulling from $remoteHost ---" -ForegroundColor Green

    foreach ($item in $syncItems) {
        $name = $item.Name
        $localPath  = "$localClaude/$name"
        $remoteSrc  = "${remoteHost}:${remoteClaude}/${name}"

        if ($item.Type -eq "dir") {
            # Ensure local dir exists
            if (-not $DryRun) {
                New-Item -ItemType Directory -Path $localPath -Force -ErrorAction SilentlyContinue | Out-Null
            }
            Write-Host "  $name/ ..." -NoNewline
            if (-not $DryRun) {
                # scp contents into existing dir: source must end with /*  or use trailing /.
                # Safest: scp -r remote:path/* local/path/  — but * doesn't work on all scp.
                # Instead: scp -r remote:path local_parent — then flatten if nested.
                & scp -r "${remoteSrc}/*" "$localPath/" 2>$null
                if ($LASTEXITCODE -ne 0) {
                    # Fallback: scp the whole dir to parent, then move contents
                    $parent = Split-Path $localPath -Parent
                    & scp -r "$remoteSrc" "$parent/" 2>$null
                }
                $count = (Get-ChildItem $localPath -File -Filter "*.md").Count
                Write-Host " OK ($count files)" -ForegroundColor Green
            } else {
                Write-Host " [dry run]" -ForegroundColor Yellow
            }
        } else {
            Write-Host "  $name ..." -NoNewline
            if (-not $DryRun) {
                & scp "$remoteSrc" "$localPath" 2>$null
                if ($LASTEXITCODE -eq 0) {
                    Write-Host " OK" -ForegroundColor Green
                } else {
                    Write-Host " FAILED" -ForegroundColor Red
                }
            } else {
                Write-Host " [dry run]" -ForegroundColor Yellow
            }
        }
    }
}

function Sync-Push {
    Write-Host "`n--- Pushing to $remoteHost ---" -ForegroundColor Green

    foreach ($item in $syncItems) {
        $name = $item.Name
        $localPath = "$localClaude/$name"
        $remoteDst = "${remoteHost}:${remoteClaude}/${name}"

        if (-not (Test-Path $localPath)) {
            Write-Host "  $name — skipped (not found locally)" -ForegroundColor Yellow
            continue
        }

        Write-Host "  $name ..." -NoNewline
        if (-not $DryRun) {
            if ($item.Type -eq "dir") {
                $remoteParent = "${remoteHost}:${remoteClaude}/"
                & scp -r "$localPath" "$remoteParent" 2>$null
            } else {
                & scp "$localPath" "$remoteDst" 2>$null
            }
            if ($LASTEXITCODE -eq 0) {
                Write-Host " OK" -ForegroundColor Green
            } else {
                Write-Host " FAILED" -ForegroundColor Red
            }
        } else {
            Write-Host " [dry run]" -ForegroundColor Yellow
        }
    }
}

# Execute
switch ($Direction) {
    "pull" { Sync-Pull }
    "push" { Sync-Push }
    "both" { Sync-Pull; Sync-Push }
}

Write-Host "`nDone." -ForegroundColor Cyan
