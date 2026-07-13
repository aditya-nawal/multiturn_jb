#!/usr/bin/env python3
"""
Sync vLLM model configuration from agent-config.yaml to vllm_model.yaml.

This script reads the vLLM deployment settings from the experiment's agent-config.yaml
and updates the vllm_model.yaml file used by the DGX deployment scripts.

Usage:
    python3 sync_vllm_config.py [--agent-config PATH]
"""

import argparse
from pathlib import Path
from ruamel.yaml import YAML


def load_yaml(file_path: Path):
    """Load YAML file preserving comments and formatting."""
    yaml = YAML()
    yaml.preserve_quotes = True
    yaml.default_flow_style = False
    with open(file_path, 'r') as f:
        return yaml.load(f) or {}


def save_yaml(data, file_path: Path) -> None:
    """Save YAML file preserving comments and formatting."""
    yaml = YAML()
    yaml.preserve_quotes = True
    yaml.default_flow_style = False
    yaml.width = 4096  # Prevent line wrapping for long strings
    with open(file_path, 'w') as f:
        yaml.dump(data, f)


def sync_vllm_config(agent_config_path: Path, vllm_config_path: Path) -> None:
    """
    Sync vLLM configuration from agent-config.yaml to vllm_model.yaml.
    
    Args:
        agent_config_path: Path to agent-config.yaml
        vllm_config_path: Path to vllm_model.yaml
    """
    # Load agent config
    agent_config = load_yaml(agent_config_path)
    
    # Extract context window from llm_config
    context_window = agent_config.get('agent', {}).get('llm_config', {}).get('context_window')

    
    # Extract vLLM deployment settings
    agent_model = agent_config.get('agent', {}).get('model', '')
    
    # 1. Check for standard notation: vllm/model-name
    if agent_model.startswith('vllm/'):
        # Look for model path in agent.model_path (new standard)
        model_path = agent_config.get('agent', {}).get('model_path')
        
        # Fallback to agent.vllm_deployment.model_path (backward compatibility)
        if not model_path:
            vllm_deployment = agent_config.get('agent', {}).get('vllm_deployment', {})
            model_path = vllm_deployment.get('model_path')
            
        if not model_path:
            print(f"⚠️  Warning: vllm provider specified but missing model_path")
            return


            
    # 2. Check for explicit vllm_deployment section (backward compatibility)
    elif agent_config.get('agent', {}).get('vllm_deployment'):
        vllm_deployment = agent_config.get('agent', {}).get('vllm_deployment', {})
        model_path = vllm_deployment.get('model_path')
        if not model_path:
            print(f"⚠️  Warning: vllm_deployment section found but missing model_path")
            return
            
    # 3. Check if agent.model is a path (legacy)
    else:
        # Heuristic: if it contains '/' and doesn't look like a standard provider string
        # (unless it starts with / or .. or ./)
        is_path = (
            agent_model.startswith('/') or 
            agent_model.startswith('.') or 
            ('/' in agent_model and not agent_model.startswith('openai/') and not agent_model.startswith('anthropic/') and not agent_model.startswith('ollama/'))
        )
        
        if is_path:
            model_path = agent_model
        else:
            print(f"ℹ️  Info: agent.model '{agent_model}' does not look like a vLLM model path or vllm/ provider.")
            print("   Skipping vLLM config sync")
            return

    # Extract model name from path (last component of the path)
    # Remove trailing slash if present
    model_path = str(model_path).rstrip('/')
    model_name = Path(model_path).name
    
    print(f"📝 Syncing vLLM configuration:")
    print(f"   Model path: {model_path}")
    print(f"   Model name: {model_name} (extracted from path)")
    
    # Load current vLLM config
    vllm_config = load_yaml(vllm_config_path)
    
    # Update model path and name
    if 'model' not in vllm_config:
        vllm_config['model'] = {}
    
    vllm_config['model']['path'] = model_path
    vllm_config['model']['name'] = model_name
    
    # Update context window if available
    if context_window:
        if 'vllm_args' not in vllm_config:
            vllm_config['vllm_args'] = {}
        vllm_config['vllm_args']['max_model_len'] = context_window
        print(f"   vllm_args.max_model_len: {context_window}")
    
    # Save updated config
    save_yaml(vllm_config, vllm_config_path)
    
    print(f"✅ Updated {vllm_config_path}")
    print(f"   model.path: {model_path}")
    print(f"   model.name: {model_name}")




def main():
    parser = argparse.ArgumentParser(
        description='Sync vLLM model configuration from agent-config.yaml'
    )
    parser.add_argument(
        '--agent-config',
        type=Path,
        help='Path to agent-config.yaml (default: auto-detect)'
    )
    args = parser.parse_args()
    
    # Auto-detect paths if not provided
    script_dir = Path(__file__).resolve().parent
    
    if args.agent_config:
        agent_config_path = args.agent_config
    else:
        # Default: look for agent-config.yaml in the experiment configs directory
        agent_config_path = script_dir.parent / "configs" / "agent-config.yaml"
    
    # vLLM config is in the deploy-to-dgx directory  
    # Use absolute path to avoid path calculation issues
    vllm_config_path = Path(
        "C:\Users\e1374512\OneDrive - National University of Singapore\Authority_mediated_jailbreak\vllm_new\vllm_model.yaml"
    )
    
    
    
    # Verify files exist
    if not agent_config_path.exists():
        print(f"❌ Error: Agent config not found: {agent_config_path}")
        return 1
    
    if not vllm_config_path.exists():
        print(f"❌ Error: vLLM config not found: {vllm_config_path}")
        return 1
    
    # Sync configuration
    try:
        sync_vllm_config(agent_config_path, vllm_config_path)
        return 0
    except Exception as e:
        print(f"❌ Error syncing config: {e}")
        import traceback
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    exit(main())
