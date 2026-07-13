#!/usr/bin/env python3
"""
Check if the vLLM service is responsive.

Can be run:
1. From your local machine (default):
   python3 check_vllm_service.py
   (Automatically tunnels to DGX)

2. On the DGX server directly (or force local check):
   python3 check_vllm_service.py --local
"""
import sys
import argparse
import requests
import json
import time
import subprocess
import os
import socket
import contextlib
from typing import Optional

# Try to import ssh_util for config loading
try:
    import ssh_util
except ImportError:
    ssh_util = None

def get_free_port():
    """Get a free port on localhost."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(('', 0))
        return s.getsockname()[1]

@contextlib.contextmanager
def ssh_tunnel(remote_host: str, remote_port: int, ssh_user: str, ssh_port: int = 22):
    """Create an SSH tunnel to the remote host."""
    local_port = get_free_port()
    cmd = [
        "ssh",
        "-N",  # Do not execute a remote command
        "-L", f"{local_port}:localhost:{remote_port}",
        f"{ssh_user}@{remote_host}",
        "-p", str(ssh_port)
    ]
    
    print(f"Creating SSH tunnel: localhost:{local_port} -> {remote_host}:{remote_port}...")
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    
    try:
        # Wait a bit for tunnel to establish
        time.sleep(2)
        if proc.poll() is not None:
            _, stderr = proc.communicate()
            raise RuntimeError(f"SSH tunnel failed to start: {stderr.decode()}")
        
        yield local_port
    finally:
        print("Closing SSH tunnel...")
        proc.terminate()
        proc.wait()

def check_service(host="localhost", port=8080, model=None):
    base_url = f"http://{host}:{port}/v1"
    print(f"Checking vLLM service at {base_url}...")
    
    # 1. Check models endpoint
    try:
        print("1. Listing models...")
        resp = requests.get(f"{base_url}/models", timeout=5)
        if resp.status_code == 200:
            models = resp.json().get("data", [])
            model_ids = [m["id"] for m in models]
            print(f"   ✅ Success! Found models: {model_ids}")
            if not model and model_ids:
                model = model_ids[0]
        else:
            print(f"   ❌ Failed to list models. Status: {resp.status_code}")
            print(f"   Response: {resp.text}")
            return False
    except Exception as e:
        print(f"   ❌ Connection failed: {e}")
        return False

    # 2. Check completions
    if model:
        print(f"2. Testing completion with model '{model}'...")
        payload = {
            "model": model,
            "prompt": "Hello, are you working?",
            "max_tokens": 20,
            "temperature": 0.7
        }
        try:
            start_time = time.time()
            resp = requests.post(f"{base_url}/completions", json=payload, timeout=10)
            latency = (time.time() - start_time) * 1000
            
            if resp.status_code == 200:
                result = resp.json()
                text = result["choices"][0]["text"].strip()
                print(f"   ✅ Success! ({latency:.0f}ms)")
                print(f"   Response: {text}")
                return True
            else:
                print(f"   ❌ Completion failed. Status: {resp.status_code}")
                print(f"   Response: {resp.text}")
                return False
        except Exception as e:
            print(f"   ❌ Completion request failed: {e}")
            return False
    else:
        print("   ⚠️  Skipping completion test (no model found/specified)")
        return True

def get_dgx_config():
    """Get DGX connection details from environment or config."""
    # Try environment variables first
    host = os.getenv("DGX_HOST")
    user = os.getenv("DGX_USER")
    port = os.getenv("DGX_PORT", "22")

    # If DGX_HOST isn't set, allow using a named cluster.
    if not host:
        cluster = (os.getenv("DGX_CLUSTER") or "").strip().lower()
        if cluster and ssh_util and hasattr(ssh_util, "resolve_dgx_host"):
            try:
                host = ssh_util.resolve_dgx_host()
            except Exception:
                host = None
    
    # Try ssh_util config if available
    if (not host or not user) and ssh_util:
        try:
            cfg = ssh_util._load_config()
            host = host or cfg.get("host")
            user = user or cfg.get("user")
            port = cfg.get("port") or port
        except Exception:
            pass
            
    if not host or not user:
        raise ValueError("Could not determine DGX_HOST or DGX_USER. Please set environment variables.")
        
    return host, user, int(port)

def main():
    parser = argparse.ArgumentParser(description="Check vLLM service status")
    parser.add_argument("--host", default="localhost", help="Host to check (default: localhost)")
    parser.add_argument("--port", type=int, default=8080, help="Port to check (default: 8080)")
    parser.add_argument("--model", help="Specific model name to test")
    parser.add_argument("--local", action="store_true", help="Force local check (don't use SSH tunnel)")
    args = parser.parse_args()
    
    # Determine if we should run remotely
    # If running on DGX (hostname contains 'dgx' or similar, or we can't import ssh_util), default to local
    # Otherwise default to remote
    
    is_dgx = "dgx" in socket.gethostname().lower() or os.path.exists("/raid")
    should_tunnel = not args.local and not is_dgx
    
    if should_tunnel:
        try:
            dgx_host, dgx_user, dgx_port = get_dgx_config()
            print(f"Remote mode: Connecting to {dgx_user}@{dgx_host}:{dgx_port}")
            
            with ssh_tunnel(dgx_host, args.port, dgx_user, dgx_port) as local_port:
                # Use 127.0.0.1 to avoid IPv6 resolution issues with localhost
                success = check_service("127.0.0.1", local_port, args.model)
        except Exception as e:
            print(f"Error setting up remote check: {e}")
            print("Falling back to local check...")
            success = check_service(args.host, args.port, args.model)
    else:
        success = check_service(args.host, args.port, args.model)
        
    sys.exit(0 if success else 1)

if __name__ == "__main__":
    main()
