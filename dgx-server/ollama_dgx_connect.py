#!/usr/bin/env python
"""
Connect to Ollama running on a remote DGX server via SSH tunnel.

Usage
-----
    python dgx-server/ollama_dgx_connect.py          # DGX-1 (default)
    python dgx-server/ollama_dgx_connect.py dgx1     # DGX-1  10.246.80.14:6030
    python dgx-server/ollama_dgx_connect.py dgx2     # DGX-2  10.246.80.2:6030

After tunnel is up, in another terminal:
    $env:OLLAMA_HOST = "http://localhost:11434"
    ollama list

Press Ctrl+C in this terminal to close the tunnel.

Cluster registry is defined in the CLUSTERS dict at the top of this file.
To add a new cluster, add an entry there.
"""
import os
import subprocess
import sys
import time
import requests

# ── Cluster registry ──────────────────────────────────────────────────────────
CLUSTERS = {
    "dgx1": {"host": "10.246.80.14", "user": "naren", "port": "6030"},
    "dgx2": {"host": "10.246.80.2",  "user": "naren", "port": "6030"},
}

# Usage: python ollama_dgx_connect.py [dgx1|dgx2]   (default: dgx1)
cluster_name = sys.argv[1] if len(sys.argv) > 1 else "dgx1"
if cluster_name not in CLUSTERS:
    print(f"[ERROR] Unknown cluster '{cluster_name}'. Choose from: {', '.join(CLUSTERS)}")
    sys.exit(1)

print(f"[INFO] Connecting to: {cluster_name.upper()}")
_cfg = CLUSTERS[cluster_name]

# Configuration
DGX_HOST = os.environ.get('DGX_HOST', _cfg["host"])
DGX_USER = os.environ.get('DGX_USER', _cfg["user"])
DGX_PORT = os.environ.get('DGX_PORT', _cfg["port"])
LOCAL_PORT = 11434
REMOTE_PORT = 11434
OLLAMA_HOST = f"http://localhost:{LOCAL_PORT}"

if not all([DGX_HOST, DGX_USER, DGX_PORT]):
    print("[ERROR] Please set DGX_HOST, DGX_USER, and DGX_PORT in your environment")
    sys.exit(1)

# Start SSH tunnel
ssh_cmd = [
    'ssh',
    '-L', f'{LOCAL_PORT}:localhost:{REMOTE_PORT}',
    f'{DGX_USER}@{DGX_HOST}',
    '-p', str(DGX_PORT),
    '-N',  # Do not execute remote command
    '-o', 'ExitOnForwardFailure=yes',
    '-o', 'ServerAliveInterval=60',
    '-o', 'ServerAliveCountMax=3',
]

print(f"[INFO] Starting SSH tunnel: {' '.join(ssh_cmd)}")
print("[INFO] This terminal will keep the tunnel open. Use Ctrl+C to stop.")
print("[INFO] Establishing connection...")

try:
    # Start SSH tunnel in foreground
    tunnel_proc = subprocess.Popen(
        ssh_cmd, 
        stdout=subprocess.PIPE, 
        stderr=subprocess.PIPE,
        stdin=subprocess.PIPE
    )
    time.sleep(3)  # Wait for tunnel to establish
    
    # Check if process is still running
    if tunnel_proc.poll() is not None:
        # Process has exited
        stdout, stderr = tunnel_proc.communicate()
        print(f"[ERROR] SSH tunnel failed to start!")
        if stderr:
            print(f"[ERROR] SSH Error: {stderr.decode('utf-8', errors='ignore')}")
        if stdout:
            print(f"[INFO] SSH Output: {stdout.decode('utf-8', errors='ignore')}")
        print("\n[HINT] Common issues:")
        print("  1. SSH key not set up - run: ssh-copy-id -p 6030 naren@10.246.80.14")
        print("  2. Password required - set up SSH key authentication first")
        print("  3. Network/firewall issues - check connection to DGX server")
        sys.exit(1)
    
    # Test API connection
    print(f"\n[INFO] Testing connection to {OLLAMA_HOST}...")
    
    max_retries = 3
    for attempt in range(max_retries):
        try:
            resp = requests.get(f"{OLLAMA_HOST}/api/tags", timeout=5)
            if resp.status_code == 200:
                models = resp.json().get('models', [])
                print(f"[SUCCESS] Connected to Ollama API. Found {len(models)} models")
                if models:
                    print(f"[INFO] Sample models: {', '.join([m['name'][:50] for m in models[:3]])}...")
                break
            else:
                print(f"[WARNING] Ollama API returned status {resp.status_code}")
        except Exception as e:
            if attempt < max_retries - 1:
                print(f"[INFO] Connection attempt {attempt + 1} failed, retrying...")
                time.sleep(2)
            else:
                print(f"[ERROR] Could not connect to Ollama API: {e}")
                print("[INFO] But tunnel may still work - try in another terminal")
    
    print("\n" + "="*70)
    print("[SUCCESS] SSH Tunnel is active")
    print("="*70)
    print(f"\nIn another PowerShell terminal, run:")
    print(f"  $env:OLLAMA_HOST = \"{OLLAMA_HOST}\"")
    print(f"  ollama list")
    print(f"\nThis terminal will keep the tunnel open.")
    print("Press Ctrl+C to stop the tunnel when done.")
    print("="*70 + "\n")
    
    # Keep tunnel running - loop to keep process alive
    while tunnel_proc.poll() is None:
        time.sleep(1)
    
    # If we reach here, tunnel died unexpectedly
    print("\n[WARNING] SSH tunnel process terminated unexpectedly!")
    stdout, stderr = tunnel_proc.communicate()
    if stderr:
        print(f"[ERROR] {stderr.decode('utf-8', errors='ignore')}")
    sys.exit(1)
    
except KeyboardInterrupt:
    print("\n[INFO] Stopping SSH tunnel...")
    if 'tunnel_proc' in locals() and tunnel_proc.poll() is None:
        tunnel_proc.terminate()
        try:
            tunnel_proc.wait(timeout=5)
        except:
            tunnel_proc.kill()
    print("[INFO] Tunnel closed. Exiting.")
    sys.exit(0)
except Exception as e:
    print(f"[ERROR] Unexpected error: {e}")
    if 'tunnel_proc' in locals() and tunnel_proc.poll() is None:
        tunnel_proc.terminate()
    sys.exit(1)
