# PowerShell script to stop the SSH reverse tunnel
# Windows equivalent of stop_reverse_tunnel_mac.sh

$Port = 6030
$RemoteUserHost = "naren@10.246.80.14"
$ReverseSpec = "8888:localhost:8888"

# Build pattern to match SSH tunnel processes
$Pattern = "ssh.*-p.*$Port.*-R.*$ReverseSpec.*$RemoteUserHost"

Write-Host "Searching for SSH reverse tunnel processes..."

# Find matching SSH processes
$sshProcesses = Get-Process -Name "ssh" -ErrorAction SilentlyContinue | Where-Object {
    # Get command line for the process
    $cmdLine = (Get-CimInstance Win32_Process -Filter "ProcessId = $($_.Id)" -ErrorAction SilentlyContinue).CommandLine
    if ($cmdLine) {
        $cmdLine -match $Port -and $cmdLine -match $ReverseSpec -and $cmdLine -match $RemoteUserHost
    } else {
        $false
    }
}

if (-not $sshProcesses) {
    Write-Host "No matching SSH reverse tunnel processes found."
    exit 0
}

Write-Host "Found SSH reverse tunnel PID(s): $($sshProcesses.Id -join ', ')"

# Attempt graceful termination first
Write-Host "Stopping process(es)..."
foreach ($proc in $sshProcesses) {
    try {
        Stop-Process -Id $proc.Id -ErrorAction Stop
        Write-Host "Stopped PID $($proc.Id)"
    } catch {
        Write-Host "Could not stop PID $($proc.Id): $_"
    }
}

Start-Sleep -Seconds 1

# Check if any still running and force kill
$stillRunning = Get-Process -Name "ssh" -ErrorAction SilentlyContinue | Where-Object {
    $_.Id -in $sshProcesses.Id
}

if ($stillRunning) {
    Write-Host "Some processes still running. Force killing..."
    foreach ($proc in $stillRunning) {
        Stop-Process -Id $proc.Id -Force -ErrorAction SilentlyContinue
    }
}

Write-Host "Reverse tunnel closed."
