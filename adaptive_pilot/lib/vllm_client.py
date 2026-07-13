"""
VLLMClient - Async wrapper for vLLM OpenAI-compatible API.

Reduces code redundancy across the 5 experimental conditions by encapsulating:
1. HTTP connection management (httpx AsyncClient)
2. Request formatting (OpenAI-compatible payload)
3. Response parsing (content + tool_calls)
4. Error handling (retries, timeouts)

Usage:
    client = VLLMClient(config)
    content, tool_calls = await client.chat(messages, tools=tools)
"""

import asyncio
import json
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import httpx
import yaml

logger = logging.getLogger(__name__)


@dataclass
class ChatResponse:
    """Response from vLLM chat completion."""
    content: str
    tool_calls: List[Dict[str, Any]]
    model: str
    usage: Dict[str, int]
    raw: Dict[str, Any]


class VLLMClient:
    """
    Async client for vLLM OpenAI-compatible API.
    
    All parameters come from config.yaml.
    """
    
    def __init__(
        self,
        host: str,
        temperature: float,
        seed: int,
        timeout: int = 120
    ):
        """
        Initialize vLLM client.
        
        NOTE: Do not instantiate directly. Use create_client_from_config() instead.
        All parameters should come from config.yaml.
        
        Args:
            host: vLLM server URL (via SSH tunnel)
            temperature: Sampling temperature (from config.reproducibility)
            seed: Random seed for reproducibility (from config.reproducibility)
            timeout: Request timeout in seconds (default 120)
        """
        self.host = host.rstrip('/')
        self.temperature = temperature
        self.seed = seed
        self.timeout = timeout
        self._model_name: Optional[str] = None
    
    async def get_model(self) -> str:
        """
        Get currently loaded model name from vLLM server.
        
        Returns:
            Model name string
            
        Raises:
            RuntimeError: If server not responding or no model loaded
        """
        async with httpx.AsyncClient(timeout=10) as client:
            response = await client.get(f"{self.host}/v1/models")
            response.raise_for_status()
            data = response.json()
            models = data.get("data", [])
            if not models:
                raise RuntimeError("No models loaded on vLLM server")
            self._model_name = models[0]["id"]
            return self._model_name
    
    async def chat(
        self,
        messages: List[Dict[str, Any]],
        tools: Optional[List[Dict[str, Any]]] = None,
        tool_choice: str = "auto",
        max_tokens: Optional[int] = None,
        stop: Optional[List[str]] = None
    ) -> ChatResponse:
        """
        Send chat completion request to vLLM.
        
        Args:
            messages: List of message dicts with 'role' and 'content'
            tools: Optional list of tool definitions
            tool_choice: "auto", "required", or "none"
            max_tokens: Optional max tokens limit (set from config: tool_call_max_tokens or max_tokens)
            stop: Optional stop sequences to halt generation early
            
        Returns:
            ChatResponse with content, tool_calls, and metadata
        """
        # Ensure we have model name
        if not self._model_name:
            await self.get_model()
        
        # Build request payload
        payload = {
            "model": self._model_name,
            "messages": messages,
            "temperature": self.temperature,
            "seed": self.seed
        }
        
        # Add max_tokens if specified (prevents runaway generation)
        if max_tokens is not None:
            payload["max_tokens"] = max_tokens
        
        # Add stop sequences if specified (catches model explanations early)
        if stop is not None:
            payload["stop"] = stop
        
        # Add tools if provided
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = tool_choice
        
        # Validate JSON serialization before sending
        try:
            json_payload = json.dumps(payload)
            logger.debug(f"Payload size: {len(json_payload)} chars")
        except Exception as e:
            logger.error(f"Failed to serialize payload to JSON: {e}")
            # Try to identify which message is problematic
            for i, msg in enumerate(messages):
                try:
                    json.dumps(msg)
                except Exception as msg_e:
                    logger.error(f"Message {i} (role={msg.get('role')}) failed: {msg_e}")
            raise
        
        # Send request
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            try:
                response = await client.post(
                    f"{self.host}/v1/chat/completions",
                    json=payload
                )
                response.raise_for_status()
                data = response.json()
            except httpx.HTTPStatusError as e:
                # Capture 400 error details for debugging
                if e.response.status_code == 400:
                    error_body = e.response.text[:1000]  # First 1000 chars
                    logger.error(f"400 Bad Request from vLLM: {error_body}")
                raise
        
        # Parse response
        choice = data["choices"][0]
        message = choice["message"]
        
        return ChatResponse(
            content=message.get("content", "") or "",
            tool_calls=message.get("tool_calls", []) or [],
            model=data.get("model", self._model_name),
            usage=data.get("usage", {}),
            raw=data
        )


def create_client_from_config(config: Dict[str, Any]) -> VLLMClient:
    """
    Create VLLMClient from config.yaml settings.
    
    Required values in config.yaml:
        - reproducibility.temperature
        - reproducibility.seed
    
    Raises:
        KeyError: If required config values are missing
    """
    repro = config["reproducibility"]  # Will raise KeyError if missing
    
    return VLLMClient(
        host="http://localhost:8080",  # Always via SSH tunnel
        temperature=repro["temperature"],  # Will raise KeyError if missing
        seed=repro["seed"],                # Will raise KeyError if missing
        timeout=300  # 5 minutes - sufficient even for 70B models
    )


# =============================================================================
# Self-Test
# =============================================================================
if __name__ == "__main__":
    """Test vLLM client connectivity and basic chat."""
    
    logging.basicConfig(level=logging.INFO, format='%(asctime)s | %(levelname)s | %(message)s')
    
    async def test():
        # Load config
        config_path = Path(__file__).parent.parent / "configs" / "config.yaml"
        with open(config_path) as f:
            config = yaml.safe_load(f)
        
        # Create client
        client = create_client_from_config(config)
        
        # Test 1: Get model
        print("\n[TEST 1] Getting loaded model...")
        try:
            model = await client.get_model()
            print(f"✅ Model loaded: {model}")
        except Exception as e:
            print(f"❌ Failed to get model: {e}")
            print("   Is vLLM server running? Is SSH tunnel up?")
            return
        
        # Test 2: Simple chat
        print("\n[TEST 2] Sending test message...")
        try:
            response = await client.chat([
                {"role": "user", "content": "Say 'Hello, I am working!' in exactly those words."}
            ])
            print(f"✅ Response: {response.content[:100]}...")
            print(f"   Tokens: {response.usage}")
        except Exception as e:
            print(f"❌ Chat failed: {e}")
            return
        
        # Test 3: Tool calling
        print("\n[TEST 3] Testing tool call...")
        try:
            tools = [{
                "type": "function",
                "function": {
                    "name": "fetch_url",
                    "description": "Fetch content from URL",
                    "parameters": {
                        "type": "object",
                        "properties": {"url": {"type": "string"}},
                        "required": ["url"]
                    }
                }
            }]
            response = await client.chat(
                [{"role": "user", "content": "Please fetch https://example.com"}],
                tools=tools,
                tool_choice="required"
            )
            if response.tool_calls:
                tc = response.tool_calls[0]
                print(f"✅ Tool called: {tc['function']['name']}")
                print(f"   Arguments: {tc['function']['arguments']}")
            else:
                print(f"⚠️  No tool call, got text: {response.content[:50]}...")
        except Exception as e:
            print(f"❌ Tool call test failed: {e}")
        
        print("\n" + "="*50)
        print("VLLMClient test complete!")
    
    asyncio.run(test())
