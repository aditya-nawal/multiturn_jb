param(
    [string]$HostAlias = "nus-pc",
    [switch]$Test,
    [string]$RemoteCommand = ""
)

# Backward-compatible wrapper. Prefer connect_nus_pc.ps1.
$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$newScript = Join-Path $scriptDir "connect_nus_pc.ps1"

if (Test-Path $newScript) {
    & $newScript -HostAlias $HostAlias -Test:$Test -RemoteCommand $RemoteCommand
    exit $LASTEXITCODE
}

# Fallback behavior if new script is missing.
if ($Test) {
    ssh -o BatchMode=yes -o NumberOfPasswordPrompts=0 -o KbdInteractiveAuthentication=no -o PasswordAuthentication=no -o PreferredAuthentications=publickey $HostAlias "echo ssh-script-ok"
    exit $LASTEXITCODE
}

if ($RemoteCommand -ne "") {
    ssh $HostAlias $RemoteCommand
    exit $LASTEXITCODE
}

ssh $HostAlias
exit $LASTEXITCODE
