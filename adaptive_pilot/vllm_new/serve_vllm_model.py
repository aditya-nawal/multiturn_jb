#!/usr/bin/env python3
"""
Serve a HuggingFace model using vLLM on DGX.

This script:
1. Transfers necessary files to DGX (including vllm_model.yaml)
2. Runs vllm_entrypoint.py on DGX to start the server
3. Streams logs continuously
4. Terminates screen session on Ctrl+C
"""
import os
import sys
import argparse
from pathlib import Path
import yaml
import signal


# Keep cluster shortcuts consistent with vllm_new/ssh_util.py.
_CLUSTERS = {
    "dgx1": "10.246.80.14",
    "dgx2": "10.246.80.2",
}

def _utils_dir() -> str:
    """Get path to DGX utility scripts."""
    here = Path(__file__).resolve().parent
    # All utility scripts are in the vllm_new directory
    return str(here)

def _get_remote_base_directory() -> str:
    """Read the remote base directory from transfer.yaml"""
    transfer_cfg = os.path.join(os.path.dirname(os.path.abspath(__file__)), "transfer.yaml")
    if not os.path.exists(transfer_cfg):
        raise FileNotFoundError(f"Missing transfer config: {transfer_cfg}")

    with open(transfer_cfg, "r") as f:
        config = yaml.safe_load(f) or {}

    remote_base = config.get("remote_base_directory")
    if not remote_base:
        # Fallback default
        remote_base = "~/rs_reserach/vllm_new"

    return remote_base.rstrip('/')

def main():
    ap = argparse.ArgumentParser(
        description="Serve HuggingFace model with vLLM on DGX",
        epilog="""
Examples:
  # Deploy with default settings from vllm_model.yaml
  python3 serve_vllm_model.py
  
  # Skip file transfer (if files are already on DGX)
  python3 serve_vllm_model.py --skip-transfer
        """
    )
    ap.add_argument(
        "--cluster",
        choices=sorted(_CLUSTERS.keys()),
        help="Named DGX target (sets DGX_CLUSTER for this run)",
    )
    ap.add_argument("--dgx-host", help="Override DGX_HOST for this run")
    ap.add_argument("--dgx-user", help="Override DGX_USER for this run")
    ap.add_argument("--dgx-port", help="Override DGX_PORT for this run")
    ap.add_argument("--dry-run", "-n", action="store_true", help="Show what would be done without executing")
    ap.add_argument("--skip-transfer", action="store_true", help="Skip file transfer to DGX")
    ap.add_argument("--detach", action="store_true", help="Start server and exit after health check (non-blocking mode)")
    ap.add_argument("--remote-dir", help="Remote directory on DGX (overrides config)")
    ap.add_argument(
        "--conda-config",
        default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "ssh.yaml"),
        help="Path to ssh.yaml for DGX connection details",
    )
    ap.add_argument(
        "--instance",
        default="default",
        help="Named instance to serve (e.g. slot_0). Reads from instances/<name>.yaml "
             "and uses screen session rs_vllm_<name>. Default uses vllm_model.yaml.",
    )
    args = ap.parse_args()

    # Per-run cluster selection: env vars override YAML after the ssh_util.py change.
    # This keeps the switch localized to the current process invocation.
    if args.cluster:
        os.environ["DGX_CLUSTER"] = args.cluster
        # Also set DGX_HOST for maximal compatibility with scripts that don't yet consult DGX_CLUSTER.
        os.environ.setdefault("DGX_HOST", _CLUSTERS[args.cluster])
    if args.dgx_host:
        os.environ["DGX_HOST"] = args.dgx_host
    if args.dgx_user:
        os.environ["DGX_USER"] = args.dgx_user
    if args.dgx_port:
        os.environ["DGX_PORT"] = str(args.dgx_port)

    # Add DGX utilities to path
    utils_dir = _utils_dir()
    if utils_dir not in sys.path:
        sys.path.insert(0, utils_dir)

    import scp_transfer as scp
    import run_remote_script as rrs
    from ssh_util import run_ssh_command_streaming, get_ssh_client

    # Get transfer config
    transfer_cfg = os.path.join(os.path.dirname(os.path.abspath(__file__)), "transfer.yaml")
    if not os.path.exists(transfer_cfg):
        raise FileNotFoundError(f"Missing transfer config: {transfer_cfg}")

    # Get remote directory (project root on DGX)
    remote_base_dir = args.remote_dir or _get_remote_base_directory()

    # Resolve instance-specific paths
    here = os.path.dirname(os.path.abspath(__file__))
    instance_name = args.instance if args.instance else "default"
    if instance_name != "default":
        local_config = os.path.join(here, "instances", f"{instance_name}.yaml")
        screen_name = f"rs_vllm_{instance_name}"
        remote_dir_tag = f"deploy-to-dgx-{instance_name}"
    else:
        local_config = os.path.join(here, "vllm_model.yaml")
        screen_name = "rs_vllm_server"
        remote_dir_tag = "deploy-to-dgx"

    # Read port from chosen config so health check uses the right port
    try:
        with open(local_config, 'r') as f:
            _ic = yaml.safe_load(f)
        instance_port = _ic.get('server', {}).get('port', 8080)
    except Exception:
        instance_port = 8080

    # Transfer phase
    if not args.skip_transfer:
        print("=== Transfer phase ===", flush=True)

        # Load config to show which model we're deploying
        try:
            with open(local_config, 'r') as f:
                config_data = yaml.safe_load(f)
                model_name = config_data.get('model', {}).get('name', 'unknown')
                model_path = config_data.get('model', {}).get('path', 'unknown')
                print(f"[INFO] Deploying model: {model_name}", flush=True)
                print(f"       Path: {model_path}", flush=True)
        except Exception as e:
            print(f"Warning: Could not read model config: {e}", flush=True)

        # Optimized transfer: Only transfer the config file
        # We don't need to sync the whole directory which takes time

        # 1. Get SSH client
        if not args.dry_run:
            ssh_client = scp.get_ssh_client()
        else:
            ssh_client = None

        # 2. Define paths
        # Use forward slashes for remote paths regardless of local OS
        remote_config_dir = f"{remote_base_dir}/{remote_dir_tag}/configs"

        local_check_script = os.path.join(utils_dir, "check_vllm_service.py")
        remote_utils_dir = f"{remote_base_dir}/{remote_dir_tag}/utils"
        
        print(f"Transferring config: {local_config} -> {remote_config_dir}")
        print(f"Transferring check script: {local_check_script} -> {remote_utils_dir}")
        
        if args.dry_run:
            print("Dry-run: Would transfer config and check script")
            return
        else:
            import tempfile, shutil
            tmp_dir = None
            try:
                # Create remote directories in case this is a new slot (mkdir -p is idempotent)
                _, stdout, _ = ssh_client.exec_command(
                    f"mkdir -p {remote_config_dir} {remote_utils_dir}"
                )
                stdout.channel.recv_exit_status()

                # vllm_entrypoint.py always looks for configs/vllm_model.yaml.
                # For named instances (slot_0.yaml etc.) we must rename before transfer.
                if instance_name != "default":
                    tmp_dir = tempfile.mkdtemp()
                    config_to_transfer = os.path.join(tmp_dir, "vllm_model.yaml")
                    shutil.copy2(local_config, config_to_transfer)
                else:
                    config_to_transfer = local_config

                scp.transfer_files(ssh_client, [config_to_transfer], remote_config_dir)
                scp.transfer_files(ssh_client, [local_check_script], remote_utils_dir)
                print("[OK] Files transferred successfully")
            finally:
                if tmp_dir:
                    shutil.rmtree(tmp_dir, ignore_errors=True)
                if ssh_client:
                    ssh_client.close()
    else:
        print("✅ Config transferred", flush=True)

    # Run phase
    print("=== Run phase ===", flush=True)

    # Construct command to run on DGX
    remote_script = "vllm_entrypoint.py"  # This is the script ON THE REMOTE SIDE

    # Remote utils dir where the script will be executed/located
    remote_utils_dir = f"{remote_base_dir}/{remote_dir_tag}/utils"
    
    # Set up signal handler for graceful termination
    def signal_handler(sig, frame):
        print("\n\n[WARN] Interrupt received! Terminating vLLM server...")
        try:
            # Kill the screen session
            kill_cmd = f"screen -S {screen_name} -X quit"
            print(f"Executing: {kill_cmd}")
            _, _, exit_code = run_ssh_command_streaming(kill_cmd, timeout=10)
            if exit_code == 0:
                print("[OK] vLLM server terminated successfully")
            else:
                print("[WARN] Screen session may have already been terminated")
        except Exception as e:
            print(f"[ERROR] Error terminating screen session: {e}")
        sys.exit(0)
    
    signal.signal(signal.SIGINT, signal_handler)

    try:
        # Run the remote script using screen so it persists
        code = rrs.run_remote_script(
            os.path.join(utils_dir, remote_script), # Use local path to the script for transfer
            conda_config_path=args.conda_config,
            remote_dir=remote_utils_dir,
            cleanup=False,
            use_screen=True,  # Use screen for long-running server
            screen_name=screen_name
        )
        
        if code != 0:
            raise SystemExit(code)

        print("\n" + "=" * 80)
        print("[OK] vLLM server launched in screen session 'rs_vllm_server'")
        print("=" * 80)
        
        # Define log file path
        logs_dir = f"{remote_base_dir}/deploy-to-dgx/utils/logs"
        log_file = f"{logs_dir}/screen_{screen_name}.log"
        
        # Detach mode: Wait for server to be healthy and exit
        if args.detach:
            print("\n=== Detach mode: Waiting for vLLM server to be healthy ===\n")
            import time
            
            # Wait a moment for server to start
            time.sleep(3)
            
            # Health check using check_vllm_service.py logic
            max_wait = 3000  # 3000 seconds (50 minutes) max wait for models up to 32B
            check_interval = 5  # Check every 5 seconds
            elapsed = 0
            healthy = False
            
            while elapsed < max_wait:
                try:
                    # Run health check on remote DGX
                    check_script = f"{remote_utils_dir}/check_vllm_service.py"
                    health_cmd = f"cd {remote_utils_dir} && python3 check_vllm_service.py --local --port {instance_port}"

                    print(f"[{elapsed}s] Checking vLLM health...")
                    stdout, stderr, exit_code = run_ssh_command_streaming(health_cmd, timeout=10)
                    
                    if exit_code == 0:
                        print("\n" + "=" * 80)
                        print("[OK] vLLM server is healthy and ready to accept requests")
                        print("=" * 80)
                        print(f"\n[INFO] Server endpoint: http://localhost:{instance_port}/v1")
                        print(f"[INFO] Screen session: {screen_name}")
                        print(f"[INFO] View logs: ssh to DGX and run 'screen -r {screen_name}'")
                        print(f"\n[NOTE] Important: The client script will verify the model name matches expectations.")
                        healthy = True
                        break
                    else:
                        elapsed += check_interval
                        if elapsed < max_wait:
                            time.sleep(check_interval)
                except Exception as e:
                    print(f"Health check attempt failed: {e}")
                    elapsed += check_interval
                    if elapsed < max_wait:
                        time.sleep(check_interval)
            
            if not healthy:
                print("\n" + "=" * 80)
                print("[WARN] Warning: Server did not become healthy within timeout")
                print("=" * 80)
                print(f"\n[INFO] The server may still be starting up. Check logs:")
                print(f"    ssh to DGX and run: screen -r {screen_name}")
                print(f"    or tail -f {log_file}")
                raise SystemExit(1)
        else:
            # Interactive mode: Stream logs continuously
            print("\n=== Streaming vLLM server logs (Ctrl+C to stop and terminate server) ===\n")
            
            # Wait a moment for log file to be created
            import time
            time.sleep(2)
            
            # Continuously tail the log file
            tail_cmd = f"tail -f {log_file}"
            try:
                run_ssh_command_streaming(tail_cmd, timeout=None)
            except KeyboardInterrupt:
                # Signal handler will handle this
                pass
            
    except KeyboardInterrupt:
        # Signal handler will handle this
        pass

if __name__ == "__main__":
    main()
