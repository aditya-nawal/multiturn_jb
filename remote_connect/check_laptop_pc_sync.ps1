param(
    [string]$HostAlias = "nus-pc",
    [string]$RemoteRoot = "C:\p2",
    [int]$ConnectTimeoutSeconds = 10,
    [switch]$AllowPassword
)

$ErrorActionPreference = "Stop"

function Get-StatusCounts {
    param([string[]]$StatusLines)

    $total = ($StatusLines | Measure-Object).Count
    $untracked = ($StatusLines | Where-Object { $_ -match '^\?\?' } | Measure-Object).Count
    $tracked = $total - $untracked

    return [PSCustomObject]@{
        Total = $total
        Tracked = $tracked
        Untracked = $untracked
    }
}

Write-Host "=== Laptop vs NUS PC Sync Check ===" -ForegroundColor Cyan

$localHead = (git rev-parse HEAD).Trim()
$localStatus = git status --porcelain
$localStatusOk = ($LASTEXITCODE -eq 0)
$localCounts = if ($localStatusOk) {
    Get-StatusCounts -StatusLines $localStatus
} else {
    [PSCustomObject]@{
        Total = -1
        Tracked = -1
        Untracked = -1
    }
}

$remoteScript = @"
`$ProgressPreference = 'SilentlyContinue'
Set-Location '$($RemoteRoot.Replace("'", "''"))'
`$head = (git rev-parse HEAD).Trim()
`$status = git status --porcelain
`$statusOk = (`$LASTEXITCODE -eq 0)
if (`$statusOk) {
    `$total = (`$status | Measure-Object).Count
    `$untracked = (`$status | Where-Object { `$_ -match '^\?\?' } | Measure-Object).Count
    `$tracked = `$total - `$untracked
} else {
    `$total = -1
    `$untracked = -1
    `$tracked = -1
}
Write-Output "HEAD=`$head"
Write-Output "STATUS_OK=`$statusOk"
Write-Output "TOTAL=`$total"
Write-Output "TRACKED=`$tracked"
Write-Output "UNTRACKED=`$untracked"
"@

$enc = [Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes($remoteScript))
$sshArgs = @(
    "-o", "ConnectTimeout=$ConnectTimeoutSeconds",
    "-o", "ServerAliveInterval=15",
    "-o", "ServerAliveCountMax=2"
)
if (-not $AllowPassword) {
    $sshArgs += @("-o", "BatchMode=yes", "-o", "NumberOfPasswordPrompts=0")
}

$remoteCommand = "powershell.exe -NoLogo -NoProfile -NonInteractive -OutputFormat Text -ExecutionPolicy Bypass -EncodedCommand $enc"
$remoteRaw = & ssh @sshArgs $HostAlias $remoteCommand
if ($LASTEXITCODE -ne 0) {
    throw "SSH check failed for '$HostAlias'."
}

$remoteMap = @{}
foreach ($line in $remoteRaw) {
    if ($line -match '^(HEAD|STATUS_OK|TOTAL|TRACKED|UNTRACKED)=(.*)$') {
        $remoteMap[$Matches[1]] = $Matches[2]
    }
}

Write-Host "Laptop HEAD : $localHead"
Write-Host "Remote HEAD : $($remoteMap['HEAD'])"
if ($localStatusOk) {
    Write-Host "Laptop status: total=$($localCounts.Total), tracked=$($localCounts.Tracked), untracked=$($localCounts.Untracked)"
} else {
    Write-Host "Laptop status: ERROR reading git status (index map/read issue)." -ForegroundColor Yellow
}

if ($remoteMap['STATUS_OK'] -eq 'True') {
    Write-Host "Remote status: total=$($remoteMap['TOTAL']), tracked=$($remoteMap['TRACKED']), untracked=$($remoteMap['UNTRACKED'])"
} else {
    Write-Host "Remote status: ERROR reading git status." -ForegroundColor Yellow
}

$headMatch = ($localHead -eq $remoteMap['HEAD'])
$countMatch = (
    $localStatusOk -and
    $remoteMap['STATUS_OK'] -eq 'True' -and
    "$($localCounts.Total)" -eq "$($remoteMap['TOTAL'])" -and
    "$($localCounts.Tracked)" -eq "$($remoteMap['TRACKED'])" -and
    "$($localCounts.Untracked)" -eq "$($remoteMap['UNTRACKED'])"
)

if ($headMatch -and $countMatch) {
    Write-Host "Result: likely in sync (at least by HEAD and status counts)." -ForegroundColor Green
    exit 0
}

Write-Host "Result: mismatch detected. Let OneDrive finish sync, then re-run this check." -ForegroundColor Yellow
exit 2
