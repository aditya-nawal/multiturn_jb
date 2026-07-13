#!/usr/bin/env python3
"""
Script to SSH into DGX server and run a Python script in a specified conda environment.

This script:
1. Transfers the local test_script.py to the remote server
2. SSH into the server
3. Activates the conda environment specified in ssh_conda.yaml
4. Runs the transferred script
5. Displays the output
"""

import os
import sys
import tempfile
import yaml
from typing import Optional

# Add the current directory and parent directory to sys.path
current_dir = os.path.dirname(os.path.abspath(__file__))
parent_dir = os.path.dirname(current_dir)

if current_dir not in sys.path:
    sys.path.insert(0, current_dir)
if parent_dir not in sys.path:
    sys.path.insert(0, parent_dir)

# Import from local modules
try:
    from ssh_util import get_ssh_client, run_ssh_command, run_ssh_command_streaming
    from scp_transfer import transfer_files
    from ssh_conda import get_conda_env
except ImportError as e:
    print(f"Error: Could not import required modules: {e}")
    print("Make sure ssh_util.py, scp_transfer.py, and ssh_conda.py are in the same directory")
    raise

def expand_remote_path(path: str) -> str:
    """Expand environment variables in remote paths."""
    if "${NR_DIR}" in path:
        dgx_user = os.getenv("DGX_USER", "naren")
        remote_home = f"/home/{dgx_user}"
        path = path.replace("${NR_DIR}", remote_home)
    return os.path.expandvars(path)


def cleanup_old_logs(remote_dir: str, keep_recent: int = 5):
    """
    Clean up old screen logs and wrapper scripts on the remote server.
    Keeps only the most recent N files and archives the rest.
    
    Args:
        remote_dir: Remote base directory
        keep_recent: Number of recent files to keep (default: 5)
    """
    logs_dir = f"{remote_dir}/logs"
    cleanup_cmd = f"""
# Create archived directory
mkdir -p {logs_dir}/archived

# Archive old screen logs (keep {keep_recent} most recent)
cd {logs_dir} 2>/dev/null || exit 0
if ls screen_*.log 1> /dev/null 2>&1; then
    echo "Archiving old screen logs..."
    ls -t screen_*.log | tail -n +{keep_recent + 1} | xargs -I {{}} mv {{}} archived/ 2>/dev/null || true
fi

# Archive old wrapper scripts (keep {keep_recent} most recent)
if ls screen_wrapper_*.sh 1> /dev/null 2>&1; then
    echo "Archiving old wrapper scripts..."
    ls -t screen_wrapper_*.sh | tail -n +{keep_recent + 1} | xargs -I {{}} mv {{}} archived/ 2>/dev/null || true
fi

# Remove very old archived files (older than 30 days)
find {logs_dir}/archived -type f -mtime +30 -delete 2>/dev/null || true

echo "✓ Log cleanup complete"
"""
    try:
        ssh_client = get_ssh_client()
        try:
            _, _, _ = ssh_client.exec_command(cleanup_cmd)
        finally:
            ssh_client.close()
    except Exception as e:
        # Don't fail if cleanup fails
        print(f"⚠ Warning: Could not clean up old logs: {e}")
        pass

def run_remote_script(script_path: str, conda_config_path: Optional[str] = None, 
                     remote_dir: Optional[str] = None, cleanup: bool = True, 
                     use_screen: bool = False, screen_name: Optional[str] = None) -> int:
    """
    Transfer and run a Python script on the remote DGX server in a conda environment,
    streaming the remote process output live to your terminal. Returns the remote
    process exit code as an int.
    
    Args:
        script_path: Path to the local Python script to run
        conda_config_path: Path to conda config file (default: ssh_conda.yaml in same dir)
        remote_dir: Remote directory to transfer script to (default: /tmp/remote_scripts)
        cleanup: Whether to clean up the transferred script after execution
        use_screen: Whether to run the script in a detached screen session (default: False)
        screen_name: Name for the screen session (default: auto-generated from script name)
    """
    # Validate local script exists
    script_path = os.path.abspath(os.path.expanduser(script_path))
    if not os.path.exists(script_path):
        raise FileNotFoundError(f"Local script not found: {script_path}")
    
    if not script_path.endswith('.py'):
        raise ValueError(f"Script must be a Python file (.py): {script_path}")
    
    # Set default remote directory
    if remote_dir is None:
        remote_dir = "${NR_DIR}/tmp/remote_scripts"
    
    # Expand remote directory path
    remote_dir = expand_remote_path(remote_dir)
    
    # Get conda environment name
    conda_env = get_conda_env(conda_config_path)
    
    # Get script filename for remote execution
    script_filename = os.path.basename(script_path)
    
    # Place entrypoint scripts in scripts/ subdirectory for cleaner organization
    # Check if this is an entrypoint script
    if script_filename.endswith('_entrypoint.py') or script_filename == 'train_sft.py':
        remote_script_dir = f"{remote_dir}/scripts"
        remote_script_path = f"{remote_script_dir}/{script_filename}"
    else:
        remote_script_dir = remote_dir
        remote_script_path = f"{remote_dir}/{script_filename}"
    
    print(f"=== Remote Script Execution ===")
    print(f"Local script: {script_path}")
    print(f"Remote directory: {remote_dir}")
    print(f"Conda environment: {conda_env}")
    print(f"Remote script path: {remote_script_path}")
    print("-" * 50)
    
    # Get SSH client for file transfer
    ssh_client = get_ssh_client()
    
    try:
        # Create remote directory if it doesn't exist
        print("Creating remote directory...")
        ssh_client.exec_command(f"mkdir -p {remote_script_dir}")
        
        # Transfer the script file
        print("Transferring script to remote server...")
        transfer_files(ssh_client, [script_path], remote_script_dir, preserve_times=True)
        
        # Make the script executable (just in case)
        ssh_client.exec_command(f"chmod +x {remote_script_path}")
        
        print("Script transferred successfully!")
        
    finally:
        ssh_client.close()
    
    # Generate screen name if using screen
    if use_screen and screen_name is None:
        script_basename = os.path.splitext(script_filename)[0]
        import time
        screen_name = f"{script_basename}_{int(time.time())}"
    
    # Execute the script in the conda environment
    if use_screen:
        print(f"\nExecuting script in screen session '{screen_name}'...")
        print(f"  Mode: Detached (will persist after SSH disconnection)")
        print(f"  To reconnect: ssh to DGX and run: screen -r {screen_name}")
        print(f"  To list sessions: screen -ls")
    else:
        print(f"\nExecuting script in conda environment '{conda_env}'...")
    print("-" * 50)
    
    # Construct the command to run the script in the conda environment
    # First, we need to find conda and activate the environment, then run the script
    conda_init_script = f"""
    # Try to find conda in various locations
    if [ -f /raid/software/anaconda/anaconda3/etc/profile.d/conda.sh ]; then
        echo "Found conda at /raid/software/anaconda/anaconda3"
        source /raid/software/anaconda/anaconda3/etc/profile.d/conda.sh
    elif [ -f ~/miniconda3/etc/profile.d/conda.sh ]; then
        echo "Found conda at ~/miniconda3"
        source ~/miniconda3/etc/profile.d/conda.sh
    elif [ -f ~/anaconda3/etc/profile.d/conda.sh ]; then
        echo "Found conda at ~/anaconda3"
        source ~/anaconda3/etc/profile.d/conda.sh
    elif [ -f /opt/conda/etc/profile.d/conda.sh ]; then
        echo "Found conda at /opt/conda"
        source /opt/conda/etc/profile.d/conda.sh
    else
        echo "Error: Could not find conda installation"
        echo "Searched locations:"
        echo "  /raid/software/anaconda/anaconda3/etc/profile.d/conda.sh"
        echo "  ~/miniconda3/etc/profile.d/conda.sh"
        echo "  ~/anaconda3/etc/profile.d/conda.sh"
        echo "  /opt/conda/etc/profile.d/conda.sh"
        exit 1
    fi
    
    # Activate the environment
    echo "Activating conda environment: {conda_env}"
    conda activate {conda_env}
    
    # Verify environment activation
    echo "Current conda environment: $CONDA_DEFAULT_ENV"
    echo "Python path: $(which python)"
    
    # Run the script
    echo "Running script: {remote_script_path}"
    python -u {remote_script_path}
    """
    
    if use_screen:
        # Clean up old logs first (keep only 5 most recent)
        cleanup_old_logs(remote_dir, keep_recent=5)
        
        # Get SSH connection details for display
        dgx_host = os.environ.get("DGX_HOST", "DGX_HOST_NOT_SET")
        dgx_user = os.environ.get("DGX_USER", "DGX_USER_NOT_SET")
        dgx_port = os.environ.get("DGX_PORT", "22")
        
        # Create logs directory and wrapper script for screen execution
        logs_dir = f"{remote_dir}/logs"
        wrapper_script = f"{logs_dir}/screen_wrapper_{screen_name}.sh"
        create_wrapper_cmd = f"""mkdir -p {logs_dir}
cat > {wrapper_script} << 'WRAPPER_EOF'
#!/bin/bash
{conda_init_script}
WRAPPER_EOF
chmod +x {wrapper_script}
"""
        # Create the wrapper script on remote
        ssh_client = get_ssh_client()
        try:
            ssh_client.exec_command(create_wrapper_cmd)
        finally:
            ssh_client.close()
        
        # Command to start screen session and then attach to it for monitoring
        command = f"""
    # Check if screen is installed
    if ! command -v screen &> /dev/null; then
        echo "Error: screen is not installed on the remote server"
        echo "Install it with: sudo apt-get install screen (Ubuntu) or sudo yum install screen (CentOS)"
        exit 1
    fi
    
    # Kill any existing session with the same name
    screen -S {screen_name} -X quit 2>/dev/null || true
    
    # Start the screen session in detached mode with logging
    screen -dmS {screen_name} -L -Logfile {logs_dir}/screen_{screen_name}.log bash {wrapper_script}
    
    echo "Screen session '{screen_name}' started successfully!"
    echo "Log file: {logs_dir}/screen_{screen_name}.log"
    echo ""
    echo "To monitor the session:"
    echo "  1. SSH to DGX: ssh -p {dgx_port} {dgx_user}@{dgx_host}"
    echo "  2. Attach to screen: screen -r {screen_name}"
    echo "  3. Detach without stopping: Press Ctrl+A then D"
    echo ""
    echo "To view logs: tail -f {logs_dir}/screen_{screen_name}.log"
    echo ""
    
    # Wait a moment for screen to start
    sleep 2
    
    # Follow the log file to show initial output
    echo "=== Initial Output ==="
    timeout 5 tail -f {logs_dir}/screen_{screen_name}.log 2>/dev/null || echo "Log file not yet available"
    echo ""
    echo "=== Session is running in background ==="
    """
    else:
        command = conda_init_script
    
    try:
        # Execute the command
        stdout, stderr, exit_code = run_ssh_command_streaming(command, timeout=None)
        
        # Streaming already printed remote output live
        print("=== End of Remote Output ===")
        
        print(f"Exit code: {exit_code}")
        
        if exit_code == 0:
            if use_screen:
                print("✅ Screen session launched; remote script is running in the background.")
                print("   Reattach with 'screen -r {name}' or tail the log to view progress.".format(name=screen_name))
            else:
                print("✅ Script executed successfully!")
        else:
            print("❌ Script execution failed!")
            
    except Exception as e:
        print(f"Error executing remote script: {e}")
        exit_code = 1
    
    # Cleanup if requested
    if cleanup:
        print(f"\nCleaning up remote script...")
        try:
            cleanup_stdout, cleanup_stderr, cleanup_exit = run_ssh_command(f"rm -f {remote_script_path}")
            if cleanup_exit == 0:
                print("✅ Remote script cleaned up successfully!")
            else:
                print(f"⚠️  Warning: Could not clean up remote script: {cleanup_stderr}")
        except Exception as e:
            print(f"⚠️  Warning: Error during cleanup: {e}")
    
    return exit_code

def main():
    """Main function with command line interface."""
    import argparse
    
    parser = argparse.ArgumentParser(
        description="Transfer and run a Python script on DGX server in conda environment",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  %(prog)s test_script.py
  %(prog)s test_script.py --conda-config custom_conda.yaml
  %(prog)s test_script.py --remote-dir /home/user/scripts --no-cleanup
        """
    )
    
    parser.add_argument("script", help="Path to the Python script to run remotely")
    parser.add_argument("--conda-config", "-c", help="Path to conda config file (default: ssh_conda.yaml)")
    parser.add_argument("--remote-dir", "-d", help="Remote directory to transfer script to (default: ${NR_DIR}/tmp/remote_scripts)")
    parser.add_argument("--no-cleanup", action="store_true", help="Don't clean up the transferred script after execution")
    
    args = parser.parse_args()
    
    try:
        exit_code = run_remote_script(
            script_path=args.script,
            conda_config_path=args.conda_config,
            remote_dir=args.remote_dir,
            cleanup=not args.no_cleanup
        )
        sys.exit(exit_code)
        
    except KeyboardInterrupt:
        print("\n❌ Operation cancelled by user.")
        sys.exit(1)
    except Exception as e:
        print(f"❌ Error: {e}")
        sys.exit(1)

if __name__ == "__main__":
    main()