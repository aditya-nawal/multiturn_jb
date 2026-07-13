#!/usr/bin/env python3
"""
Simple script to check if vLLM is working by sending a dummy prompt.
Usage: python vllm_check.py [--url http://localhost:8080/v1] [--model model_name]
"""
import argparse
import requests
import sys
import json
import yaml
import os
import socket
import subprocess
import time
import contextlib


# Try to import ssh_util for config loading
try:
    import ssh_util
except ImportError:
    ssh_util = None

def check_vllm(base_url, prompt_file=None, model=None, prompt_text=None):
    # 0. Load prompt from YAML (if not provided directly)
    if prompt_text is None:
        try:
            # Handle relative path if run from root or vllm_new
            if not os.path.exists(prompt_file) and os.path.exists(os.path.basename(prompt_file)):
                 prompt_file = os.path.basename(prompt_file)

            with open(prompt_file, 'r') as f:
                config = yaml.safe_load(f)
                prompt_text = config.get('prompt', "Hello, are you working?")
                print(f"Loaded prompt from {prompt_file}: '{prompt_text}'")
        except Exception as e:
            print(f"⚠️  Could not load prompt from {prompt_file}: {e}")
            print("Using default prompt.")
            prompt_text = "Hello, are you working?"

    print(f"Checking vLLM at {base_url}...")

    # 1. Get model name if not provided
    model_name = model
    if not model_name:
        try:
            print("Fetching available models...")
            resp = requests.get(f"{base_url}/models")
            resp.raise_for_status()
            data = resp.json()
            models = data.get("data", [])
            if not models:
                print("❌ No models found on server.")
                return False
            model_name = models[0]["id"]
            print(f"✅ Found model: {model_name}")
        except Exception as e:
            print(f"❌ Failed to fetch models: {e}")
            return False
    
    # 2. Send chat completion request
    print(f"Sending query to model '{model_name}'...")
    
    headers = {"Content-Type": "application/json"}
    payload = {
        "model": model_name,
        "messages": [
            {"role": "user", "content": prompt_text}
        ],
        "max_tokens": 50,
        "temperature": 0.7
    }

    try:
        resp = requests.post(
            f"{base_url}/chat/completions",
            headers=headers,
            json=payload,
            timeout=30
        )
        resp.raise_for_status()
        result = resp.json()
        
        # Extract response
        if "choices" in result and len(result["choices"]) > 0:
            content = result["choices"][0]["message"]["content"]
            print("\n" + "="*40)
            print("✅ Model Response:")
            print("="*40)
            print(content)
            print("="*40 + "\n")
            print("vLLM is working correctly!")
            return True
        else:
            print("❌ Unexpected response format:")
            print(json.dumps(result, indent=2))
            return False

    except requests.exceptions.ConnectionError:
        print(f"❌ Could not connect to {base_url}. Is the server running?")
        return False
    except Exception as e:
        print(f"❌ Error during query: {e}")
        if 'resp' in locals():
            print(f"Response status: {resp.status_code}")
            print(f"Response text: {resp.text}")
        return False

def main():
    parser = argparse.ArgumentParser(description="Check vLLM model status")
    parser.add_argument("--url", default="http://localhost:8080/v1", help="vLLM API base URL")
    parser.add_argument("--model", help="Model name to use (optional, will fetch from server if not provided)")
    parser.add_argument("--prompt-file", default="vllm_new/dummy_prompt.yaml", help="Path to YAML file containing the prompt")
    parser.add_argument("--local", action="store_true", help="Force local check (don't use SSH tunnel)")
    args = parser.parse_args()

    # Determine connection details
    from urllib.parse import urlparse
    parsed_url = urlparse(args.url)
    host = parsed_url.hostname
    port = parsed_url.port or 8080
    
    
    # Determine if we should run remotely
    is_dgx = "dgx" in socket.gethostname().lower() or os.path.exists("/raid")
    should_tunnel = not args.local and not is_dgx and (host in ["localhost", "127.0.0.1", "0.0.0.0"])
    
    if should_tunnel:
        try:
            from vllm_tunnel import VLLMTunnel
            print(f"Remote mode: Tunneling to DGX...")
            
            # Create tunnel (will auto-load config from vllm_new/tunnel_config.yaml)
            # We pass remote_port from the URL args, but let VLLMTunnel decide local_port 
            # (either from config or auto-select if configured as 0)
            tunnel = VLLMTunnel(remote_port=port)
            tunnel.start()
            
            print(f"Tunnel established on localhost:{tunnel.local_port}")
            
            try:
                # Update URL to point to tunnel
                tunnel_url = f"http://127.0.0.1:{tunnel.local_port}/v1"
                if not check_vllm(tunnel_url, args.prompt_file, args.model, prompt_text=prompt_content if 'prompt_content' in locals() else None):
                    sys.exit(1)
            finally:
                tunnel.stop()

        except ImportError:
            print("⚠️  Could not import vllm_tunnel. Running directly.")
            if not check_vllm(args.url.rstrip('/'), args.prompt_file, args.model, prompt_text=prompt_content if 'prompt_content' in locals() else None):
                sys.exit(1)
        except Exception as e:
            print(f"Error setting up remote check: {e}")
            print("Falling back to direct local check...")
            if not check_vllm(args.url.rstrip('/'), args.prompt_file, args.model, prompt_text=prompt_content if 'prompt_content' in locals() else None):
                sys.exit(1)
    else:
        if not check_vllm(args.url.rstrip('/'), args.prompt_file, args.model, prompt_text=prompt_content if 'prompt_content' in locals() else None):
            sys.exit(1)

if __name__ == "__main__":
    main()
