import os
import sys
import yaml
import paramiko
from scp import SCPClient
from typing import Optional, List, Dict, Any
import glob
import fnmatch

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
    from dgx_server.deploy_to_dgx.ssh_util import get_ssh_client
except ImportError:
    try:
        # Try relative import (if run as part of package)
        from ..deploy_to_dgx.ssh_util import get_ssh_client
    except ImportError:
        # Fallback: direct import from same directory
        from ssh_util import get_ssh_client

__all__ = ["scp_transfer", "load_transfer_config", "transfer_files", "transfer_directory"]

def expand_remote_path(path: str) -> str:
    """Expand environment variables in remote paths.
    
    Args:
        path: Remote path that may contain environment variables like ${NR_DIR}
        
    Returns:
        Expanded path string suitable for the remote DGX server.
    """
    # Replace ${NR_DIR} with the remote user's home directory.
    # Use DGX_USER env var (or fallback to 'naren') to construct the home path.
    if "${NR_DIR}" in path:
        dgx_user = os.getenv("DGX_USER", "naren")
        remote_home = f"/home/{dgx_user}"
        path = path.replace("${NR_DIR}", remote_home)
    # Expand any other local environment variables (e.g., ${HOME}) if needed.
    return os.path.expandvars(path)

def load_transfer_config(config_path: Optional[str] = None) -> Dict[str, Any]:
    """Load SCP transfer configuration from YAML file.
    
    Args:
        config_path: Path to config yaml file (default: scp_transfer.yaml in same dir)
        
    Returns:
        Dictionary containing transfer configuration
    """
    if config_path is None:
        config_path = os.path.join(os.path.dirname(__file__), "scp_transfer.yaml")
    
    config_path = os.path.abspath(os.path.expanduser(config_path))
    
    if not os.path.exists(config_path):
        raise FileNotFoundError(
            f"SCP config file not found at {config_path}. Create it with transfer specifications."
        )
    
    with open(config_path, "r") as f:
        config = yaml.safe_load(f) or {}
    
    if not isinstance(config, dict):
        raise ValueError("SCP config file must contain a mapping of keys.")
    
    return config

def transfer_files(ssh_client: paramiko.SSHClient, files: List[str], remote_dir: str, 
                  preserve_times: bool = True, recursive: bool = False) -> None:
    """Transfer individual files to remote server.
    
    Args:
        ssh_client: Active SSH client connection
        files: List of local file paths to transfer
        remote_dir: Remote directory to transfer files to
        preserve_times: Whether to preserve file timestamps
        recursive: Whether to transfer directories recursively
    """
    # Expand remote directory path
    remote_dir = expand_remote_path(remote_dir)

    # Create remote directory if it doesn't exist
    print(f"Creating remote directory: {remote_dir}")
    ssh_client.exec_command(f"mkdir -p {remote_dir}")

    with SCPClient(ssh_client.get_transport()) as scp:
        for file_path in files:
            expanded_path = os.path.expanduser(file_path)
            
            # Handle glob patterns
            if '*' in expanded_path or '?' in expanded_path:
                matched_files = glob.glob(expanded_path)
                if not matched_files:
                    print(f"Warning: No files matched pattern '{file_path}'")
                    continue
                for matched_file in matched_files:
                    print(f"Transferring: {matched_file} -> {remote_dir}")
                    scp.put(matched_file, remote_dir, recursive=recursive, preserve_times=preserve_times)
            else:
                if os.path.exists(expanded_path):
                    print(f"Transferring: {expanded_path} -> {remote_dir}")
                    scp.put(expanded_path, remote_dir, recursive=recursive, preserve_times=preserve_times)
                else:
                    print(f"Warning: File not found: {expanded_path}")

def should_exclude(path: str, base_dir: str, exclude_patterns: List[str]) -> bool:
    """Check if a path should be excluded based on patterns.
    
    Args:
        path: Full path to check
        base_dir: Base directory for relative path calculation
        exclude_patterns: List of glob patterns to exclude
    
    Returns:
        True if path should be excluded
    """
    if not exclude_patterns:
        return False
    
    # Get relative path from base directory
    rel_path = os.path.relpath(path, base_dir)
    
    # Check each component and the full relative path
    path_parts = rel_path.split(os.sep)
    
    for pattern in exclude_patterns:
        # Check full relative path
        if fnmatch.fnmatch(rel_path, pattern):
            return True
        # Check each path component (for directory names like __pycache__)
        for part in path_parts:
            if fnmatch.fnmatch(part, pattern):
                return True
        # Check basename
        if fnmatch.fnmatch(os.path.basename(path), pattern):
            return True
    
    return False


def transfer_directory(ssh_client: paramiko.SSHClient, local_dir: str, remote_dir: str,
                      preserve_times: bool = True, exclude_patterns: Optional[List[str]] = None) -> None:
    """Transfer entire directory to remote server with exclusion support.
    
    Args:
        ssh_client: Active SSH client connection
        local_dir: Local directory to transfer
        remote_dir: Remote directory to transfer to
        preserve_times: Whether to preserve file timestamps
        exclude_patterns: List of patterns to exclude (e.g., ['*.pyc', '__pycache__', 'training_runs'])
    """
    local_dir = os.path.expanduser(local_dir)
    remote_dir = expand_remote_path(remote_dir)
    
    if not os.path.exists(local_dir):
        raise FileNotFoundError(f"Local directory not found: {local_dir}")
    
    if not os.path.isdir(local_dir):
        raise ValueError(f"Path is not a directory: {local_dir}")
    
    exclude_patterns = exclude_patterns or []
    
    print(f"Transferring directory: {local_dir} -> {remote_dir}")
    if exclude_patterns:
        print(f"Excluding patterns: {', '.join(exclude_patterns)}")
    
    # Collect files to transfer (excluding matched patterns)
    files_to_transfer = []
    dirs_to_create = set()
    skipped_count = 0
    
    for root, dirs, files in os.walk(local_dir):
        # Filter out excluded directories to prevent walking into them
        dirs[:] = [d for d in dirs if not should_exclude(os.path.join(root, d), local_dir, exclude_patterns)]
        
        # Calculate relative directory path
        rel_dir = os.path.relpath(root, local_dir)
        if rel_dir == '.':
            rel_dir = ''
        
        # Track directory creation
        if rel_dir:
            dirs_to_create.add(rel_dir)
        
        # Add files that aren't excluded
        for file in files:
            local_file = os.path.join(root, file)
            if should_exclude(local_file, local_dir, exclude_patterns):
                skipped_count += 1
                continue
            
            remote_file = os.path.join(remote_dir, rel_dir, file) if rel_dir else os.path.join(remote_dir, file)
            files_to_transfer.append((local_file, remote_file))
    
    print(f"Files to transfer: {len(files_to_transfer)}, skipped: {skipped_count}")
    
    with SCPClient(ssh_client.get_transport()) as scp:
        # Create base remote directory
        ssh_client.exec_command(f"mkdir -p {remote_dir}")
        
        # Create subdirectories
        for dir_path in sorted(dirs_to_create):
            remote_subdir = os.path.join(remote_dir, dir_path)
            ssh_client.exec_command(f"mkdir -p {remote_subdir}")
        
        # Transfer files
        for local_file, remote_file in files_to_transfer:
            try:
                scp.put(local_file, remote_file, preserve_times=preserve_times)
            except Exception as e:
                print(f"Warning: Failed to transfer {local_file}: {e}")

def scp_transfer(config_path: Optional[str] = None, dry_run: bool = False) -> None:
    """Perform SCP transfers based on configuration file.
    
    Args:
        config_path: Path to transfer configuration file
        dry_run: If True, only print what would be transferred without actually doing it
    """
    config = load_transfer_config(config_path)
    
    # Get SSH client
    if not dry_run:
        ssh_client = get_ssh_client()
    
    try:
        # Process file transfers
        if 'files' in config:
            files_config = config['files']
            files_list = files_config.get('list', [])
            remote_dir = files_config.get('remote_directory', '/tmp')
            preserve_times = files_config.get('preserve_times', True)
            
            if files_list:
                print(f"\n=== File Transfers ===")
                print(f"Remote directory: {expand_remote_path(remote_dir)}")
                print(f"Files to transfer: {len(files_list)}")
                
                if dry_run:
                    for file_path in files_list:
                        expanded_path = os.path.expanduser(file_path)
                        print(f"Would transfer: {expanded_path} -> {expand_remote_path(remote_dir)}")
                else:
                    transfer_files(ssh_client, files_list, remote_dir, preserve_times)
        
        # Process directory transfers
        if 'directories' in config:
            dirs_config = config['directories']
            
            if isinstance(dirs_config, list):
                # Multiple directory transfers
                for dir_config in dirs_config:
                    local_dir = dir_config.get('local_directory')
                    remote_dir = dir_config.get('remote_directory')
                    preserve_times = dir_config.get('preserve_times', True)
                    exclude_patterns = dir_config.get('exclude_patterns', [])
                    
                    if local_dir and remote_dir:
                        print(f"\n=== Directory Transfer ===")
                        print(f"Local: {local_dir}")
                        print(f"Remote: {expand_remote_path(remote_dir)}")
                        
                        if dry_run:
                            print(f"Would transfer directory: {local_dir} -> {expand_remote_path(remote_dir)}")
                        else:
                            transfer_directory(ssh_client, local_dir, remote_dir, preserve_times, exclude_patterns)
            else:
                # Single directory transfer
                local_dir = dirs_config.get('local_directory')
                remote_dir = dirs_config.get('remote_directory')
                preserve_times = dirs_config.get('preserve_times', True)
                exclude_patterns = dirs_config.get('exclude_patterns', [])
                
                if local_dir and remote_dir:
                    print(f"\n=== Directory Transfer ===")
                    print(f"Local: {local_dir}")
                    print(f"Remote: {expand_remote_path(remote_dir)}")
                    
                    if dry_run:
                        print(f"Would transfer directory: {local_dir} -> {expand_remote_path(remote_dir)}")
                    else:
                        transfer_directory(ssh_client, local_dir, remote_dir, preserve_times, exclude_patterns)
        
        if not dry_run:
            print("\n=== Transfer Complete ===")
        else:
            print("\n=== Dry Run Complete ===")
            
    finally:
        if not dry_run:
            ssh_client.close()

if __name__ == "__main__":
    import argparse
    
    parser = argparse.ArgumentParser(description="Transfer files/directories to DGX server via SCP")
    parser.add_argument("--config", "-c", help="Path to transfer configuration file")
    parser.add_argument("--dry-run", "-n", action="store_true", help="Show what would be transferred without doing it")
    
    args = parser.parse_args()
    
    try:
        scp_transfer(args.config, args.dry_run)
    except KeyboardInterrupt:
        print("\nTransfer cancelled.")
    except Exception as e:
        print(f"Error: {e}")
        sys.exit(1)
