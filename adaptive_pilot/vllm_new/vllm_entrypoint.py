#!/usr/bin/env python3
"""
Remote entrypoint: Serve a model using vLLM on DGX.

This script:
1. Reads the vllm_model.yaml file
2. Constructs the vLLM command
3. Executes the vLLM server
"""
import os
import sys
import yaml
import argparse
import subprocess
from pathlib import Path
from typing import Optional, List, Tuple

# DGX unsloth-env currently has flashinfer 0.6.4 with flashinfer-cubin 0.6.12.
# vLLM works with the check disabled; keep this before importing vLLM.
os.environ.setdefault("FLASHINFER_DISABLE_VERSION_CHECK", "1")

def _read_yaml(p: str) -> Optional[dict]:
    try:
        with open(p, "r") as f:
            return yaml.safe_load(f) or {}
    except FileNotFoundError:
        return None

def _find_project_root(start: Path) -> Path:
    """Search upwards for the project root that contains configs."""
    for candidate in [start] + list(start.parents):
        if (candidate / "configs" / "vllm_model.yaml").exists():
            return candidate
    return start

def _get_gpu_memory_info() -> List[Tuple[int, int, int]]:
    """
    Query GPU memory information using nvidia-smi.
    
    Returns:
        List of tuples (gpu_id, free_memory_mb, total_memory_mb)
    """
    try:
        result = subprocess.run(
            ["nvidia-smi", "--query-gpu=index,memory.free,memory.total", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            check=True
        )
        
        gpu_info = []
        for line in result.stdout.strip().split('\n'):
            parts = line.split(',')
            if len(parts) == 3:
                gpu_id = int(parts[0].strip())
                free_mem = int(parts[1].strip())
                total_mem = int(parts[2].strip())
                gpu_info.append((gpu_id, free_mem, total_mem))
        
        return gpu_info
    except (subprocess.CalledProcessError, FileNotFoundError, ValueError) as e:
        print(f"Warning: Could not query GPU info: {e}")
        return []

def _auto_select_gpus(tensor_parallel_size: int = 1, min_memory_mb: int = 10000) -> str:
    """
    Automatically select GPU(s) with sufficient memory.
    
    Args:
        tensor_parallel_size: Number of GPUs needed for tensor parallelism
        min_memory_mb: Minimum free memory required per GPU (in MB)
    
    Returns:
        Comma-separated GPU IDs (e.g., "0,1,2")
    """
    gpu_info = _get_gpu_memory_info()
    
    if not gpu_info:
        print("Warning: Could not detect GPUs, using default GPU 0")
        return "0"
    
    # Sort GPUs by free memory (descending)
    gpu_info.sort(key=lambda x: x[1], reverse=True)
    
    # Print GPU status
    print("\n=== GPU Memory Status ===")
    for gpu_id, free_mem, total_mem in gpu_info:
        used_mem = total_mem - free_mem
        usage_pct = (used_mem / total_mem * 100) if total_mem > 0 else 0
        print(f"GPU {gpu_id}: {free_mem:,} MB free / {total_mem:,} MB total ({usage_pct:.1f}% used)")
    
    # Select GPUs with sufficient memory
    selected_gpus = []
    for gpu_id, free_mem, total_mem in gpu_info:
        if free_mem >= min_memory_mb:
            selected_gpus.append(gpu_id)
            if len(selected_gpus) >= tensor_parallel_size:
                break
    
    if len(selected_gpus) < tensor_parallel_size:
        print(f"\nWarning: Only found {len(selected_gpus)} GPU(s) with >= {min_memory_mb} MB free memory")
        print(f"Required: {tensor_parallel_size} GPU(s)")
        if selected_gpus:
            print(f"Proceeding with available GPU(s): {selected_gpus}")
        else:
            print("No GPUs meet memory requirement, using GPU with most free memory")
            selected_gpus = [gpu_info[0][0]]
    
    gpu_ids_str = ",".join(map(str, selected_gpus))
    # ANSI color codes: Bold Green
    bold_green = "\033[1;32m"
    reset = "\033[0m"
    print(f"\n✓ Auto-selected GPU(s): {bold_green}{gpu_ids_str}{reset}")
    print("=" * 50)
    
    return gpu_ids_str

def main() -> int:
    # Find project root and config
    script_dir = Path(__file__).resolve().parent
    project_dir = _find_project_root(script_dir)
    
    # Try configs/vllm_model.yaml first, then fallback to root vllm_model.yaml
    config_path = project_dir / "configs" / "vllm_model.yaml"
    if not config_path.exists():
        config_path = script_dir / "vllm_model.yaml"
    
    if not config_path.exists():
        print(f"Error: Config file not found at {config_path}")
        return 1
        
    print(f"Loading config from: {config_path}")
    config = _read_yaml(str(config_path)) or {}
    print(f"DEBUG: Loaded config keys: {list(config.keys())}")
    print(f"DEBUG: vllm_args: {config.get('vllm_args', {})}")
    
    # Extract configuration
    model_cfg = config.get("model", {})
    server_cfg = config.get("server", {})
    vllm_args = config.get("vllm_args", {})
    
    # Resolve model path
    model_path = model_cfg.get("path")
    if not model_path:
        print("Error: model.path not specified in config")
        return 1
        
    # If path is relative, make it absolute relative to project root
    if not model_path.startswith("/"):
        model_path = str(project_dir / model_path)
        
    if not os.path.exists(model_path):
        print(f"Error: Model path does not exist: {model_path}")
        return 1
        
    print(f"Model path: {model_path}")
    
    # GPU Selection (Moved up to support memory calculation)
    gpu_ids_config = vllm_args.get("gpu_ids")
    selected_gpu_ids = None
    if gpu_ids_config:
        # Support automatic GPU selection
        if str(gpu_ids_config).lower() == "auto":
            tensor_parallel = vllm_args.get("tensor_parallel_size", 1)
            selected_gpu_ids = _auto_select_gpus(tensor_parallel_size=tensor_parallel, min_memory_mb=10000)
        else:
            selected_gpu_ids = str(gpu_ids_config)
            print(f"Using configured GPUs: {selected_gpu_ids}")
        
        os.environ["CUDA_VISIBLE_DEVICES"] = selected_gpu_ids

    # Construct command
    cmd = [
        sys.executable, "-m", "vllm.entrypoints.openai.api_server",
        "--model", model_path,
        "--served-model-name", model_cfg.get("name", "vllm-model"),
        "--host", server_cfg.get("host", "0.0.0.0"),
        "--port", str(server_cfg.get("port", 8080)),
    ]
    
    # Add vLLM args
    if vllm_args.get("trust_remote_code"):
        cmd.append("--trust-remote-code")
        
    if vllm_args.get("dtype"):
        cmd.extend(["--dtype", str(vllm_args.get("dtype"))])
        
    if vllm_args.get("max_model_len"):
        cmd.extend(["--max-model-len", str(vllm_args.get("max_model_len"))])
        
    # Handle gpu_memory_utilization
    mem_util = vllm_args.get("gpu_memory_utilization")
    if str(mem_util).lower() in ["max", "auto"]:
        # Calculate based on available memory
        gpu_infos = _get_gpu_memory_info()
        target_gpus = []
        
        if selected_gpu_ids:
             ids = [int(x.strip()) for x in selected_gpu_ids.split(",")]
             target_gpus = [info for info in gpu_infos if info[0] in ids]
        else:
             # If no explicit GPU config, use all found GPUs
             target_gpus = gpu_infos
        
        if target_gpus:
            ratios = []
            for _, free, total in target_gpus:
                if total > 0:
                    ratios.append(free / total)
            
            if ratios:
                # Use min ratio to be safe across all GPUs, minus 5% buffer
                # Cap at 0.95 to leave some room
                safe_ratio = min(min(ratios) * 0.95, 0.95)
                print(f"Computed max memory utilization: {safe_ratio:.2f} (based on available memory)")
                cmd.extend(["--gpu-memory-utilization", f"{safe_ratio:.2f}"])
            else:
                print("Warning: Could not calculate memory ratio, skipping arg")
        else:
             print("Warning: No GPUs found for memory calc, skipping arg")
    elif mem_util:
        cmd.extend(["--gpu-memory-utilization", str(mem_util)])
        
    if vllm_args.get("tensor_parallel_size"):
        cmd.extend(["--tensor-parallel-size", str(vllm_args.get("tensor_parallel_size"))])
        
    if vllm_args.get("enforce_eager"):
        cmd.append("--enforce-eager")
        
    if vllm_args.get("quantization"):
        cmd.extend(["--quantization", str(vllm_args.get("quantization"))])
        
    # Tool calling support
    if vllm_args.get("enable_auto_tool_choice"):
        cmd.append("--enable-auto-tool-choice")
        
    if vllm_args.get("tool_call_parser"):
        cmd.extend(["--tool-call-parser", str(vllm_args.get("tool_call_parser"))])
        
    # Print command
    print("\nStarting vLLM server with command:")
    print(" ".join(cmd))
    print("-" * 50)
    
    # Execute
    try:
        # Replace current process with vLLM server
        os.execv(sys.executable, cmd)
    except Exception as e:
        print(f"Error starting vLLM: {e}")
        return 1

if __name__ == "__main__":
    sys.exit(main())
