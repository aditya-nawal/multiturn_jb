import os
import sys
import yaml
import paramiko
import select
from typing import Optional, Union

# Platform-specific imports (Unix only)
try:
    import tty
    import termios
    HAS_TTY = True
except ImportError:
    # Windows doesn't have tty/termios modules
    HAS_TTY = False

# Add the current directory and parent directory to sys.path
current_dir = os.path.dirname(os.path.abspath(__file__))
parent_dir = os.path.dirname(current_dir)

if current_dir not in sys.path:
    sys.path.insert(0, current_dir)
if parent_dir not in sys.path:
    sys.path.insert(0, parent_dir)

# Import from ssh_util
try:
    # Try to import as a module (if installed)
    from dgx_server.deploy_to_dgx.ssh_util import get_ssh_client, run_ssh_command
except ImportError:
    try:
        # Try relative import (if run as part of package)
        from ..deploy_to_dgx.ssh_util import get_ssh_client, run_ssh_command
    except ImportError:
        # Fallback: direct import from same directory
        from ssh_util import get_ssh_client, run_ssh_command

__all__ = ["ssh_conda_terminal", "get_conda_env"]

def get_conda_env(config_path: Optional[str] = None, env_name: Optional[str] = None) -> str:
    """Get conda environment name from config file or argument.

    Args:
        config_path: Path to config yaml file (default: ssh_conda.yaml in same dir)
        env_name: Override environment name from command line

    Returns:
        The conda environment name to use
    """
    if env_name:
        return env_name

    # Load from config file
    if config_path is None:
        config_path = os.path.join(os.path.dirname(__file__), "ssh_conda.yaml")

    if os.path.exists(config_path):
        with open(config_path, "r") as f:
            config = yaml.safe_load(f) or {}
        env = config.get("conda_environment")
        if env:
            return env

    # Fallback to default
    return "base"

def ssh_conda_terminal(env_name: Optional[str] = None, config_path: Optional[str] = None):
    """SSH into DGX server and activate conda environment with interactive terminal.

    Args:
        env_name: Name of conda environment (overrides config file)
        config_path: Path to config file (default: ssh_conda.yaml in same dir)
    """
    if not HAS_TTY:
        print("Error: Interactive terminal mode requires Unix/Linux/Mac (tty module not available on Windows)")
        print("Use run_remote_script.py for non-interactive script execution instead.")
        return
        
    # Get conda environment name
    conda_env = get_conda_env(config_path, env_name)

    # Get SSH client
    client = get_ssh_client()

    try:
        # Start interactive shell
        channel = client.invoke_shell()
        print(f"Connected to DGX server. Activating conda environment: {conda_env}")
        print("Type 'exit' or Ctrl+D to disconnect.")
        print("-" * 50)

        # Send conda activation commands
        channel.send(f"conda activate {conda_env}\n")
        # Wait a bit for activation
        import time
        time.sleep(1)
        # Clear the activation messages
        channel.send("clear\n")
        time.sleep(0.5)

        # Set up terminal for interactive mode
        oldtty = termios.tcgetattr(sys.stdin)
        try:
            tty.setraw(sys.stdin.fileno())
            tty.setcbreak(sys.stdin.fileno())
            channel.settimeout(0.0)

            while True:
                # Check for input from user or data from server
                if channel.recv_ready():
                    data = channel.recv(1024)
                    if len(data) == 0:
                        print("\r\n*** Connection closed by remote host ***")
                        break
                    sys.stdout.write(data.decode('utf-8', errors='replace'))
                    sys.stdout.flush()

                if channel.send_ready():
                    # Check if user has input
                    if select.select([sys.stdin], [], [], 0) == ([sys.stdin], [], []):
                        x = sys.stdin.read(1)
                        if x == '\x04':  # Ctrl+D
                            break
                        channel.send(x)

        finally:
            termios.tcsetattr(sys.stdin, termios.TCSADRAIN, oldtty)

    finally:
        client.close()

if __name__ == "__main__":
    # Simple command line interface
    if len(sys.argv) > 1:
        env_name = sys.argv[1]
    else:
        env_name = None

    try:
        ssh_conda_terminal(env_name)
    except KeyboardInterrupt:
        print("\r\nDisconnected.")
    except Exception as e:
        print(f"Error: {e}")
        sys.exit(1)
