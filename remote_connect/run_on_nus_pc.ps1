<#
.SYNOPSIS
Runs one command on the NUS PC through a fixed SSH wrapper.

.DESCRIPTION
Use this from the laptop instead of raw ssh for repo work. The wrapper
forces the remote shell, disables PowerShell profiles, sets the remote
working directory, and defaults to non-interactive SSH so automation does
not hang on password prompts.

.EXAMPLE
.\remote_connect\run_on_nus_pc.ps1 "git status --short"

.EXAMPLE
.\remote_connect\run_on_nus_pc.ps1 -Shell Cmd "dir"

.EXAMPLE
.\remote_connect\run_on_nus_pc.ps1 -RemoteRoot "C:\p2" "git status --short"
#>

[CmdletBinding()]
param(
    [Parameter(Mandatory = $true, Position = 0)]
    [string]$Command,

    [ValidateSet("PowerShell", "Pwsh", "Cmd")]
    [string]$Shell = "PowerShell",

    [string]$HostAlias = "nus-pc",

    [string]$RemoteRoot = "C:\p2\experiment2_retrieval_admission",

    [int]$ConnectTimeoutSeconds = 10,

    [int]$ServerAliveIntervalSeconds = 15,

    [int]$ServerAliveCountMax = 2,

    [switch]$AllowPassword,

    [switch]$PrintBootstrap
)

$ErrorActionPreference = "Stop"

function ConvertTo-PowerShellLiteral {
    param([Parameter(Mandatory = $true)][string]$Value)
    return "'" + $Value.Replace("'", "''") + "'"
}

function ConvertTo-EncodedCommand {
    param([Parameter(Mandatory = $true)][string]$Script)
    return [Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes($Script))
}

if ([string]::IsNullOrWhiteSpace($Command)) {
    throw "Command cannot be empty."
}

$remoteRootLiteral = ConvertTo-PowerShellLiteral -Value $RemoteRoot

if ($Shell -eq "Cmd") {
    $commandBytes = [Text.Encoding]::UTF8.GetBytes($Command)
    $commandBase64 = [Convert]::ToBase64String($commandBytes)
    $bootstrapLines = @(
        '$ErrorActionPreference = "Stop"',
        '$ProgressPreference = "SilentlyContinue"',
        "Set-Location -LiteralPath $remoteRootLiteral",
        "`$cmdBytes = [Convert]::FromBase64String('$commandBase64')",
        '$cmd = [Text.Encoding]::UTF8.GetString($cmdBytes)',
        '& cmd.exe /d /s /c $cmd',
        'exit $LASTEXITCODE'
    )
    $remoteExe = "powershell.exe"
} else {
    $bootstrapLines = @(
        '$ErrorActionPreference = "Stop"',
        '$ProgressPreference = "SilentlyContinue"',
        "Set-Location -LiteralPath $remoteRootLiteral",
        $Command,
        'if ($LASTEXITCODE -is [int] -and $LASTEXITCODE -ne 0) { exit $LASTEXITCODE }'
    )
    $remoteExe = if ($Shell -eq "Pwsh") { "pwsh.exe" } else { "powershell.exe" }
}

$bootstrap = $bootstrapLines -join "`r`n"
$encoded = ConvertTo-EncodedCommand -Script $bootstrap
$remoteCommand = "$remoteExe -NoLogo -NoProfile -NonInteractive -OutputFormat Text -ExecutionPolicy Bypass -EncodedCommand $encoded"

$sshArgs = @(
    "-o", "ConnectTimeout=$ConnectTimeoutSeconds",
    "-o", "ServerAliveInterval=$ServerAliveIntervalSeconds",
    "-o", "ServerAliveCountMax=$ServerAliveCountMax"
)

if (-not $AllowPassword) {
    $sshArgs += @("-o", "BatchMode=yes", "-o", "NumberOfPasswordPrompts=0")
}

if ($PrintBootstrap) {
    Write-Host "Host       : $HostAlias"
    Write-Host "Shell      : $Shell"
    Write-Host "RemoteRoot : $RemoteRoot"
    Write-Host "Bootstrap:"
    Write-Host $bootstrap
}

& ssh @sshArgs $HostAlias $remoteCommand
exit $LASTEXITCODE
