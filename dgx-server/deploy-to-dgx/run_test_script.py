#!/usr/bin/env python3
"""
Simple wrapper script to run test_script.py on the DGX server.

This is a convenience script that uses run_remote_script.py to execute
the test_script.py file in the conda environment specified in ssh_conda.yaml.
"""

import os
import sys
from run_remote_script import run_remote_script

def main():
    """Run test_script.py on the remote DGX server."""
    # Get the directory where this script is located
    script_dir = os.path.dirname(os.path.abspath(__file__))
    
    # Path to test_script.py
    test_script_path = os.path.join(script_dir, "test_script.py")
    
    # Check if test_script.py exists
    if not os.path.exists(test_script_path):
        print(f"❌ Error: test_script.py not found at {test_script_path}")
        sys.exit(1)
    
    print("🚀 Running test_script.py on DGX server...")
    print(f"Script location: {test_script_path}")
    
    try:
        # Run the remote script
        exit_code = run_remote_script(
            script_path=test_script_path,
            conda_config_path=None,  # Use default ssh_conda.yaml
            remote_dir=None,         # Use default remote directory
            cleanup=True             # Clean up after execution
        )
        
        if exit_code == 0:
            print("\n🎉 test_script.py executed successfully on DGX server!")
        else:
            print(f"\n❌ test_script.py execution failed with exit code {exit_code}")
        
        sys.exit(exit_code)
        
    except KeyboardInterrupt:
        print("\n❌ Operation cancelled by user.")
        sys.exit(1)
    except Exception as e:
        print(f"❌ Error: {e}")
        sys.exit(1)

if __name__ == "__main__":
    main()
