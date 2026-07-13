# PowerShell script to start reverse SSH tunnel to DGX server
# Windows equivalent of start_reverse_tunnel_mac.sh

# Start SSH reverse tunnel
# -p 6030: Connect to SSH server on port 6030
# -R 8888:localhost:8888: Forward remote port 8888 to local port 8888
# -N: Don't execute remote command (just forward ports)

$sshCommand = "ssh -p 6030 -R 8888:localhost:8888 naren@10.246.80.14 -N"

Write-Host "Starting reverse SSH tunnel to DGX server..."
Write-Host "Remote port 8888 will be forwarded to localhost:8888"
Write-Host "Press Ctrl+C to stop the tunnel"
Write-Host ""

# Run SSH (note: Windows SSH doesn't support -f for background, so it runs in foreground)
Invoke-Expression $sshCommand
