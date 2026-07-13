#!/usr/bin/env python3
"""
Terminate the vLLM service on the DGX server.
"""
import sys
import os
import argparse
import subprocess

# Add parent directory to path to import utils
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
PARENT_DIR = os.path.dirname(SCRIPT_DIR)
UTILS_DIR = os.path.join(PARENT_DIR, "utils")
sys.path.append(UTILS_DIR)

try:
    import ssh_util
except ImportError:
    # Fallback if run from different location
    sys.path.append(os.path.join(os.path.dirname(__file__), "..", "utils"))
    import ssh_util

def terminate_service(dry_run=False, instance_name="default"):
    screen_name = f"rs_vllm_{instance_name}" if instance_name != "default" else "rs_vllm_server"
    print(f"Stopping vLLM service on DGX (screen: {screen_name})...")

    cmd = f"screen -X -S {screen_name} quit"

    if dry_run:
        print(f"Dry-run: Would execute '{cmd}' on DGX")
        return True

    try:
        stdout, stderr, exit_code = ssh_util.run_ssh_command(cmd)

        if exit_code == 0:
            print(f"✅ vLLM service stopped (screen session '{screen_name}' terminated)")
            return True
        else:
            if "No screen session found" in stdout or "No screen session found" in stderr:
                print(f"⚠️  No running vLLM service found for '{screen_name}'")
                return True
            else:
                print(f"❌ Failed to stop service: {stderr}")
                return False
    except Exception as e:
        print(f"❌ Error connecting to DGX: {e}")
        return False

def main():
    parser = argparse.ArgumentParser(description="Terminate vLLM service on DGX")
    parser.add_argument("--dry-run", action="store_true", help="Print command without executing")
    parser.add_argument(
        "--instance",
        default="default",
        help="Named instance to terminate (e.g. slot_0). Default kills rs_vllm_server.",
    )
    args = parser.parse_args()

    success = terminate_service(args.dry_run, instance_name=args.instance)
    sys.exit(0 if success else 1)

if __name__ == "__main__":
    main()
