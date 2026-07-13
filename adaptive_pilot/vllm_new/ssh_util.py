import os
import paramiko
import yaml
from typing import Tuple, Optional, Union
import sys
import select
import time

__all__ = ["get_ssh_client", "run_ssh_command", "run_ssh_command_streaming"]

# Cluster shortcuts used across the repo. You can set DGX_CLUSTER=dgx1|dgx2
# instead of editing YAML files. DGX_HOST (if set) always wins.
_CLUSTER_HOSTS = {
    "dgx1": "10.246.80.14",
    "dgx2": "10.246.80.2",
    "1": "10.246.80.14",
    "2": "10.246.80.2",
}


def resolve_dgx_host() -> Optional[str]:
    """Resolve host from env vars.

    Precedence: DGX_HOST > DGX_CLUSTER mapping > None.
    """
    env_host = os.getenv("DGX_HOST")
    if env_host:
        return env_host

    cluster = (os.getenv("DGX_CLUSTER") or "").strip().lower()
    if not cluster:
        return None
    return _CLUSTER_HOSTS.get(cluster)


def get_dgx_ssh_target(config_path: Optional[str] = None) -> Tuple[str, str, int]:
    """Return (host, user, port) using CLI/env/YAML precedence.

    This is a lightweight helper so non-Paramiko callers (health checks, tunnel managers)
    can share the same resolution logic.
    """
    cfg = _load_config(config_path)

    # Env vars override YAML to make it easy to switch clusters per run.
    user = os.getenv("DGX_USER") or cfg.get("user")
    host = resolve_dgx_host() or cfg.get("host")

    # Port can come from env or YAML. If neither exists, default to 22.
    port_raw = os.getenv("DGX_PORT") or cfg.get("port") or "22"
    try:
        port = int(port_raw)
    except Exception as e:
        raise ValueError(f"Invalid DGX_PORT/port value: {port_raw!r}") from e

    if not user:
        raise EnvironmentError("DGX_USER not set and 'user' missing in ssh.yaml")
    if not host:
        raise EnvironmentError(
            "DGX_HOST not set (and DGX_CLUSTER not recognized) and 'host' missing in ssh.yaml"
        )

    return host, user, port

def _load_config(config_path: Optional[str] = None) -> dict:
    """Load DGX connection settings from a yaml file.

    By default, the function looks for `ssh_util.yaml` in the same directory as this
    module.  If `config_path` is provided, it can be an absolute or relative path to a
    different location.  The path is expanded (`~`) and made absolute before the
    existence check.
    """
    # Determine which path to use
    if config_path is None:
        # Default: look in same directory as script
        config_path = os.path.join(os.path.dirname(__file__), "ssh.yaml")
    else:
        # Expand user/home and make absolute for robustness
        config_path = os.path.abspath(os.path.expanduser(config_path))

    if not os.path.exists(config_path):
        raise FileNotFoundError(
            f"SSH config file not found at {config_path}. Create it with host, user, and optional port."
        )
    with open(config_path, "r") as f:
        data = yaml.safe_load(f) or {}
    if not isinstance(data, dict):
        raise ValueError("SSH config file must contain a mapping of keys.")
    return data

def _get_env_var(name: str) -> str:
    """Retrieve required environment variable or raise a clear error."""
    value = os.getenv(name)
    if not value:
        raise EnvironmentError(
            f"Environment variable {name} is not set. Please define it in your .zshrc or environment."
        )
    return value

def get_ssh_client() -> paramiko.SSHClient:
    """Create and return a configured Paramiko SSHClient.

    Reads connection parameters from ssh_util.yaml. If the yaml file is missing, the function will raise an error.
    """
    # NOTE: env vars intentionally override YAML so you can switch clusters per run
    # without modifying tracked config files.
    host, user, port = get_dgx_ssh_target()

    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    client.connect(hostname=host, port=port, username=user)
    return client

def run_ssh_command(command: str, timeout: Optional[float] = None) -> Tuple[str, str, int]:
    """Execute a command on the remote DGX server via SSH.

    Returns a tuple of (stdout, stderr, exit_status).
    """
    client = get_ssh_client()
    try:
        stdin, stdout, stderr = client.exec_command(command, timeout=timeout)
        exit_status = stdout.channel.recv_exit_status()
        out = stdout.read().decode()
        err = stderr.read().decode()
        return out, err, exit_status
    finally:
        client.close()

def run_ssh_command_streaming(command: str, get_pty: bool = True, timeout: Optional[float] = None) -> Tuple[str, str, int]:
    """Execute a command on the remote DGX server via SSH and stream output live.

    Prints stdout/stderr as they arrive and also returns a tuple of
    (stdout_text, stderr_text, exit_status) aggregated over the session.
    """
    client = get_ssh_client()
    try:
        stdin, stdout, stderr = client.exec_command(command, get_pty=get_pty, timeout=timeout)
        channel = stdout.channel

        out_chunks = []
        err_chunks = []

        # Non-blocking read loop
        while True:
            # Read from stdout if available
            while channel.recv_ready():
                data = channel.recv(4096)
                if not data:
                    break
                text = data.decode("utf-8", errors="replace")
                out_chunks.append(text)
                sys.stdout.write(text)
                sys.stdout.flush()

            # Read from stderr if available
            while channel.recv_stderr_ready():
                data = channel.recv_stderr(4096)
                if not data:
                    break
                text = data.decode("utf-8", errors="replace")
                err_chunks.append(text)
                sys.stderr.write(text)
                sys.stderr.flush()

            # If command finished and no more data pending, break
            if channel.exit_status_ready() and not channel.recv_ready() and not channel.recv_stderr_ready():
                break

            time.sleep(0.05)

        exit_status = channel.recv_exit_status()
        out = "".join(out_chunks)
        err = "".join(err_chunks)
        return out, err, exit_status
    finally:
        client.close()

if __name__ == "__main__":
    import sys
    if len(sys.argv) < 2:
        print("Usage: python ssh_util.py '<command>'")
        sys.exit(1)
    cmd = sys.argv[1]
    out, err, code = run_ssh_command(cmd)
    print("--- STDOUT ---")
    print(out)
    print("--- STDERR ---")
    print(err)
    print(f"Exit code: {code}")