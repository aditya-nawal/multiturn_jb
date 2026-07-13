<#
.SYNOPSIS
Diagnoses the NUS PC shell/profile state over SSH.

.DESCRIPTION
Run this from the laptop user PowerShell session when `ssh nus-pc` is expected
to work. It forces a no-profile Windows PowerShell bootstrap on the NUS PC and
prints the state that commonly explains slow or broken remote Codex commands.

.EXAMPLE
.\remote_connect\diagnose_nus_pc_shell.ps1

.EXAMPLE
.\remote_connect\diagnose_nus_pc_shell.ps1 -AllowPassword
#>

[CmdletBinding()]
param(
    [string]$HostAlias = "nus-pc",

    [string[]]$RemoteRoots = @(
        "C:\p2\experiment2_retrieval_admission",
        "C:\p2"
    ),

    [int]$ConnectTimeoutSeconds = 10,

    [switch]$AllowPassword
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

$remoteRootsLiteral = "@(" + (($RemoteRoots | ForEach-Object {
    ConvertTo-PowerShellLiteral -Value $_
}) -join ", ") + ")"

$remoteScript = @"
`$ErrorActionPreference = "Continue"
`$ProgressPreference = "SilentlyContinue"

function Emit {
    param([string]`$Name, [object]`$Value)
    "{0}={1}" -f `$Name, `$Value
}

Emit "HOSTNAME" (& hostname)
Emit "WHOAMI" (& whoami)
Emit "PWD" (Get-Location).Path
Emit "COMSPEC" `$env:ComSpec
Emit "WindowsPowerShellVersion" `$PSVersionTable.PSVersion.ToString()

try {
    `$openSsh = Get-ItemProperty -Path HKLM:\SOFTWARE\OpenSSH -ErrorAction Stop
    Emit "OpenSSH.DefaultShell" `$openSsh.DefaultShell
} catch {
    Emit "OpenSSH.DefaultShell" "<not set or unreadable>"
}

`$profiles = @(
    [pscustomobject]@{Name="AllUsersAllHosts"; Path=`$PROFILE.AllUsersAllHosts},
    [pscustomobject]@{Name="AllUsersCurrentHost"; Path=`$PROFILE.AllUsersCurrentHost},
    [pscustomobject]@{Name="CurrentUserAllHosts"; Path=`$PROFILE.CurrentUserAllHosts},
    [pscustomobject]@{Name="CurrentUserCurrentHost"; Path=`$PROFILE.CurrentUserCurrentHost}
)

foreach (`$profileInfo in `$profiles) {
    `$exists = Test-Path -LiteralPath `$profileInfo.Path
    Emit "Profile.`$(`$profileInfo.Name)" "`$(`$profileInfo.Path)|Exists=`$exists"
}

`$pwsh = Get-Command pwsh.exe -ErrorAction SilentlyContinue
Emit "PwshPresent" ([bool]`$pwsh)
if (`$pwsh) {
    Emit "PwshPath" `$pwsh.Source
}

foreach (`$root in $remoteRootsLiteral) {
    Emit "RemoteRoot.`$root" (Test-Path -LiteralPath `$root)
}

`$noProfileMs = (Measure-Command {
    & powershell.exe -NoLogo -NoProfile -NonInteractive -Command "Write-Output ok" | Out-Null
}).TotalMilliseconds
Emit "WindowsPowerShell.NoProfileMs" ([math]::Round(`$noProfileMs, 1))

`$withProfileMs = (Measure-Command {
    & powershell.exe -NoLogo -NonInteractive -Command "Write-Output ok" | Out-Null
}).TotalMilliseconds
Emit "WindowsPowerShell.WithProfileMs" ([math]::Round(`$withProfileMs, 1))
"@

$encoded = ConvertTo-EncodedCommand -Script $remoteScript
$remoteCommand = "powershell.exe -NoLogo -NoProfile -NonInteractive -OutputFormat Text -ExecutionPolicy Bypass -EncodedCommand $encoded"

$sshArgs = @(
    "-o", "ConnectTimeout=$ConnectTimeoutSeconds",
    "-o", "ServerAliveInterval=15",
    "-o", "ServerAliveCountMax=2"
)

if (-not $AllowPassword) {
    $sshArgs += @("-o", "BatchMode=yes", "-o", "NumberOfPasswordPrompts=0")
}

& ssh @sshArgs $HostAlias $remoteCommand
exit $LASTEXITCODE
