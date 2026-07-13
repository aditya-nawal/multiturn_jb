# DGX Ollama Setup via Laptop Proxy

This directory contains scripts and documentation for setting up Ollama on a DGX server that has restricted internet access, using a laptop as a proxy gateway.

## Overview

The DGX server cannot directly access the internet to download Ollama or pull models. We solve this by:

1. **Laptop**: Runs Tinyproxy to provide HTTP/HTTPS proxy services
2. **SSH Tunnel**: Creates a reverse tunnel so DGX can access the laptop's proxy as `localhost:8888`
3. **DGX**: Uses the tunneled proxy to install Ollama and download models

## Architecture

```
DGX server ──► SSH tunnel ──► Laptop (Tinyproxy) ──► Internet
```

- **DGX**: `localhost:8888` (via SSH tunnel)
- **Laptop**: Tinyproxy listening on `0.0.0.0:8888`
- **Internet**: Ollama downloads, model pulls, etc.

## Prerequisites

### Environment Variables (already in your .bashrc)
```bash
export DGX_HOST="10.246.80.14"
export DGX_USER="naren"
export DGX_PORT="6030"
```

### Laptop Requirements
- Tinyproxy installed and configured
- SSH access to DGX server
- Internet connectivity

### DGX Requirements
- SSH server running
- SSH key-based authentication configured

## Files

- `setup_laptop_proxy.sh` - Full automated setup (one-time use)
- `start_tunnel.sh` - Minimal script to start SSH tunnel (regular use)
- `dgx_ollama_setup.sh` - Generated script for DGX-side setup
- `ollama_proxy_setup_on_dgx_summary.md` - Original detailed guide

## Quick Start (Regular Use)

### 1. Start Tunnel (on laptop)
```bash
cd dgx-server/
./start_tunnel.sh
```

### 2. Use Proxy (on DGX)
```bash
ssh -p 6030 naren@10.246.80.14

# Set proxy environment
export http_proxy="http://localhost:8888"
export https_proxy="$http_proxy"

# Test connectivity
curl -x "$http_proxy" -I https://example.com

# Use with Ollama
ollama pull llama3.3:70b
```

## First-Time Setup

If Tinyproxy is not yet configured on your laptop, run the full setup:

```bash
cd dgx-server/
./setup_laptop_proxy.sh
```

This will:
- Install and configure Tinyproxy
- Set up firewall rules
- Create SSH tunnel
- Generate DGX setup script
- Test connectivity

## Tinyproxy Configuration

The proxy is configured with these key settings:

```
Port 8888
Listen 0.0.0.0
Timeout 0                    # Unlimited timeout
ConnectPort 443              # HTTPS support
ConnectPort 563              # HTTPS support
Allow 127.0.0.1             # Localhost access
Allow ::1                   # IPv6 localhost
Allow 10.246.80.14          # DGX server IP
```

## SSH Tunnel Details

The tunnel command:
```bash
ssh -p 6030 -R 8888:localhost:8888 naren@10.246.80.14 -N -f
```

- `-R 8888:localhost:8888`: Reverse tunnel (DGX port 8888 → laptop port 8888)
- `-N`: No command execution
- `-f`: Background process

## Ollama Service Configuration

On DGX, the Ollama systemd service needs proxy environment variables:

```bash
sudo systemctl edit ollama.service
```

Add:
```
[Service]
Environment="HTTPS_PROXY=http://localhost:8888"
Environment="https_proxy=http://localhost:8888"
```

Then:
```bash
sudo systemctl daemon-reload
sudo systemctl restart ollama
```

## Troubleshooting

### Check Tunnel Status
```bash
# On laptop - check if tunnel process is running
ps aux | grep "ssh.*-R 8888"

# On DGX - test proxy connectivity
curl -x http://localhost:8888 -I https://example.com
```

### Common Issues

1. **Tunnel fails to establish**
   - Check SSH key authentication
   - Verify DGX SSH server is running
   - Check network connectivity

2. **Proxy connection refused**
   - Ensure Tinyproxy is running: `sudo systemctl status tinyproxy`
   - Check if port 8888 is listening: `ss -lntp | grep 8888`

3. **HTTPS CONNECT fails**
   - Verify `ConnectPort 443` is enabled in `/etc/tinyproxy/tinyproxy.conf`
   - Check Allow rules include localhost and DGX IP

4. **Ollama downloads fail**
   - Confirm Ollama service has proxy environment variables
   - Check systemd service config: `systemctl show -p Environment ollama`

### Restart Services

```bash
# Restart Tinyproxy (laptop)
sudo systemctl restart tinyproxy

# Restart tunnel (laptop)
pkill -f "ssh.*-R 8888:localhost:8888.*naren@10.246.80.14"
./start_tunnel.sh

# Restart Ollama (DGX)
sudo systemctl restart ollama
```

## Usage Examples

### Install Ollama on DGX
```bash
# On DGX with tunnel active
export http_proxy="http://localhost:8888"
export https_proxy="$http_proxy"

# Install
env http_proxy=$http_proxy https_proxy=$https_proxy bash <(curl -fsSL https://ollama.com/install.sh)
```

### Pull Models
```bash
# On DGX
ollama pull llama3.3:70b
ollama pull codellama:13b
ollama pull mistral:7b
```

### Monitor Downloads
```bash
# On DGX - watch Ollama logs
journalctl -u ollama -f

# On laptop - watch Tinyproxy logs
sudo journalctl -u tinyproxy -f
```

## Security Notes

- The SSH tunnel only forwards proxy traffic, not general network access
- Tinyproxy is configured to only allow specific IPs (localhost + DGX)
- All traffic is encrypted via SSH tunnel
- No direct internet access is granted to DGX

## Performance

- Large model downloads (40GB+) may take time depending on internet speed
- Downloads are resumable if interrupted
- SSH tunnel adds minimal latency overhead
- Tinyproxy has unlimited timeout for large transfers

## Alternative: Direct Transfer

If proxy method is too slow, you can download on laptop and transfer:

```bash
# On laptop
ollama pull llama3.3:70b
ollama export llama3.3:70b > model.gguf
scp -P 6030 model.gguf naren@10.246.80.14:~/

# On DGX
ollama import < model.gguf
```
