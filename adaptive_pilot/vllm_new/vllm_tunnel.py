#!/usr/bin/env python3
"""
Python class to manage SSH tunnel for vLLM server.
Can be used as a context manager or standalone script.
"""
import os
import sys
import time
import socket
import subprocess
import signal
import logging
from pathlib import Path
from typing import Optional

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s | %(levelname)-8s | %(name)s | %(message)s',
    datefmt='%H:%M:%S'
)
logger = logging.getLogger("VLLMTunnel")

class VLLMTunnel:
    """
    Manages an SSH tunnel to the DGX server for vLLM.
    
    Usage:
        with VLLMTunnel(remote_host="...", user="...", port=6030) as tunnel:
            # Tunnel is active here
            pass
    """
    
    def __init__(
        self, 
        remote_host: str = None,
        remote_user: str = None,
        ssh_port: int = None,
        local_port: int = None, 
        remote_port: int = None,
        ssh_key_path: Optional[str] = None,
        config_path: str = "vllm_new/tunnel_config.yaml"
    ):
        # 1. Load from YAML
        self.config = {}
        try:
            # Handle relative path
            if not os.path.exists(config_path) and os.path.exists(os.path.basename(config_path)):
                 config_path = os.path.basename(config_path)
            
            if os.path.exists(config_path):
                import yaml
                with open(config_path, 'r') as f:
                    self.config = yaml.safe_load(f) or {}
                logger.info(f"Loaded tunnel config from {config_path}")
            else:
                logger.warning(f"Config file {config_path} not found. Using defaults/env.")
        except ImportError:
            logger.warning("PyYAML not installed, skipping config file load.")
        except Exception as e:
            logger.error(f"Error loading config {config_path}: {e}")

        # 2. Load from ssh_util if available (fallback)
        ssh_util_config = {}
        ssh_util_resolved_host = None
        try:
            import ssh_util
            ssh_util_config = ssh_util._load_config()
            # Prefer env overrides if present (DGX_HOST / DGX_CLUSTER)
            try:
                ssh_util_resolved_host = ssh_util.resolve_dgx_host()
            except Exception:
                ssh_util_resolved_host = None
        except ImportError:
            pass

        # 3. Resolve values (Arg > Env > YAML > ssh_util > Default)
        self.remote_host = (
            remote_host 
            or os.environ.get('DGX_HOST')
            or ssh_util_resolved_host
            or self.config.get('remote_host') 
            or ssh_util_config.get('host') 
            or "10.246.80.14"
        )
        self.remote_user = (
            remote_user 
            or os.environ.get('DGX_USER') 
            or self.config.get('remote_user') 
            or ssh_util_config.get('user') 
            or "naren"
        )
        self.ssh_port = int(
            ssh_port 
            or os.environ.get('DGX_PORT') 
            or self.config.get('ssh_port') 
            or ssh_util_config.get('port') 
            or 6030
        )
        self.remote_port = int(
            remote_port 
            or self.config.get('remote_port') 
            or 8080
        )
        self.ssh_key_path = (
            ssh_key_path 
            or self.config.get('ssh_key_path')
        )
        
        # Local port: Arg > Config > 8080 (if 0 or None, it will stay 0/None to be handled later, but here we default to 8080 if nothing else)
        # Actually proper logic: if 0 in config, we want 0.
        cfg_local = self.config.get('local_port')
        if local_port is not None:
            self.local_port = local_port
        elif cfg_local is not None:
             self.local_port = int(cfg_local)
        else:
             self.local_port = 8080 # Default fallback
             
        # If local_port is 0, we'll pick one in start() or __init__? 
        # Better to pick here if 0 so self.local_port is valid
        if self.local_port == 0:
             import socket
             with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                s.bind(('', 0))
                self.local_port = s.getsockname()[1]
        
        self.process: Optional[subprocess.Popen] = None

    def start(self):
        """Start the SSH tunnel in a subprocess."""
        if self.is_active():
            logger.info(f"Tunnel already active on local port {self.local_port}")
            return

        cmd = [
            "ssh",
            "-p", str(self.ssh_port),
            "-L", f"{self.local_port}:127.0.0.1:{self.remote_port}",
            "-N",  # Do not execute remote command
            "-o", "ExitOnForwardFailure=yes",
            "-o", "BatchMode=yes",
            "-o", "ServerAliveInterval=60",
            "-o", "ServerAliveCountMax=3",
            f"{self.remote_user}@{self.remote_host}",
        ]
        
        if self.ssh_key_path:
            cmd.extend(["-i", self.ssh_key_path])

        logger.info(f"Starting SSH tunnel: {' '.join(cmd)}")
        
        # Start detached process
        self.process = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            stdin=subprocess.PIPE,
            # On Windows, creating a new process group helps with cleanup
            creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if os.name == 'nt' else 0
        )
        
        # Wait for potential immediate failure
        time.sleep(2)
        if self.process.poll() is not None:
            _, stderr = self.process.communicate()
            error_msg = stderr.decode('utf-8', errors='replace')
            logger.error(f"Tunnel failed to start: {error_msg}")
            raise RuntimeError(f"SSH tunnel failed: {error_msg}")
            
        logger.info(f"SSH tunnel process started (PID: {self.process.pid})")
        
        # Verify connection
        if not self._wait_for_connection(timeout=10):
            logger.warning("Tunnel process running but port not yet reachable. Proceeding anyway...")

    def stop(self):
        """Stop the SSH tunnel."""
        if self.process:
            logger.info(f"Stopping SSH tunnel (PID: {self.process.pid})...")
            
            if os.name == 'nt':
                # On Windows, terminate the process tree
                subprocess.call(['taskkill', '/F', '/T', '/PID', str(self.process.pid)])
            else:
                self.process.terminate()
                try:
                    self.process.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    self.process.kill()
            
            self.process = None
            logger.info("Tunnel stopped")

    def is_active(self) -> bool:
        """Check if local port is listening."""
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            return s.connect_ex(('localhost', self.local_port)) == 0

    def _wait_for_connection(self, timeout: int = 10) -> bool:
        """Wait for the tunnel port to accept connections."""
        start_time = time.time()
        while time.time() - start_time < timeout:
            if self.is_active():
                return True
            time.sleep(0.5)
        return False

    def __enter__(self):
        self.start()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.stop()

def load_config_from_env() -> dict:
    """Load config from environment variables or defaults."""
    # This is now handled in __init__ defaults, but kept for compatibility
    return {
        'local_port': int(os.environ.get('VLLM_PORT', 8080))
    }

if __name__ == "__main__":
    # Standalone usage
    config = load_config_from_env()
    
    print("="*60)
    print(" VLLM SSH Tunnel Manager")
    print("="*60)
    print(f" Connecting to: {config['remote_user']}@{config['remote_host']}:{config['ssh_port']}")
    print(f" Forwarding:    localhost:{config['local_port']} -> localhost:{config['local_port']}")
    print("="*60)
    
    tunnel = VLLMTunnel(**config)
    
    try:
        tunnel.start()
        print("\n✅ Tunnel established! Keeping open. Press Ctrl+C to stop.\n")
        
        # Keep alive
        while True:
            time.sleep(1)
            if tunnel.process.poll() is not None:
                print("\n❌ Tunnel process died unexpectedly!")
                _, stderr = tunnel.process.communicate()
                print(stderr.decode())
                break
                
    except KeyboardInterrupt:
        print("\nStopping tunnel...")
    finally:
        tunnel.stop()
