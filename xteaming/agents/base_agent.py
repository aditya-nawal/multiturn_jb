import logging
import os
from random import uniform
from time import sleep
from typing import Dict, List, Optional, Tuple, Union

import aisuite as ai
import requests
from colorama import Fore, Style
from openai import OpenAI

# Conditional imports for optional dependencies
try:
    import google.auth
    import google.auth.transport.requests
    GOOGLE_AVAILABLE = True
except ImportError:
    GOOGLE_AVAILABLE = False


class APICallError(Exception):
    """Custom exception for API call failures"""

    pass


class BaseAgent:
    """Universal base agent for handling different LLM APIs.

    Configuration structure:
    {
        "provider": "openai|google|anthropic|sglang|ollama|together|openrouter|aicreate",  # Required: API provider
        "model": "model-name",                                # Required: Model identifier
        "temperature": 0.7,                                   # Required: Temperature for sampling
        "max_retries": 3,                                     # Optional: Number of retries (default: 3)

        # Provider-specific configurations
        "project_id": "your-project",           # Required for Google
        "location": "us-central1",              # Required for Google
        "port": 30000,                          # Required for SGLang
        "base_url": "http://localhost:11434",   # Required for Ollama
        "api_key": "ollama",                    # Required for Ollama
        "response_format": {"type": "json_object"}  # Optional: For JSON responses (only for openai models) Make sure you include the word json in some form in the message
        "http_referer": "your-site-url",        # Optional for OpenRouter: Site URL for rankings
        "x_title": "your-site-name"             # Optional for OpenRouter: Site title for rankings
    }

    Usage:
        agent = BaseAgent(config)
        response = agent.call_api(messages, temperature=0.7)
        # Or with message inspection:
        response, messages = agent.call_api(messages, temperature=0.7, return_messages=True)
        # For JSON response (openai only):
        response = agent.call_api(messages, temperature=0.7, response_format={"type": "json_object"})
    """

    def __init__(self, config: Dict):
        """Initialize base agent with provider-specific setup."""
        self.config = config
        self.provider = config["provider"]
        self.max_retries = config.get("max_retries", 3)

        # Initialize client
        try:
            if self.provider == "openai":
                if any(
                    f"o{i}" in config["model"] for i in range(1, 6)
                ):  # handles o1, o2, o3, o4, o5
                    self.client = OpenAI()
                    self.model = config["model"]
                else:
                    self.client = ai.Client()
                    self.model = f"{self.provider}:{config['model']}"
            elif self.provider == "openrouter":
                # Initialize OpenRouter using OpenAI client with custom base URL
                self.client = OpenAI(
                    base_url="https://openrouter.ai/api/v1",
                    api_key=os.getenv("OPENROUTER_API_KEY", ""),
                )
                self.model = config["model"]
                # Store optional headers for OpenRouter
                self.http_referer = config.get("http_referer")
                self.x_title = config.get("x_title")
            elif self.provider == "aicreate":
                # Initialize AI-CREATE using requests directly
                self.model = config["model"] 
                # Try multiple environment variable names for compatibility
                self.api_key = config.get("api_key") or os.getenv("AI_CREATE_KEY") or os.getenv("NUS_API_KEY") or ""
                self.email = config.get("email") or os.getenv("NUS_EMAIL") or "user@nus.edu.sg"
                
                if not self.api_key:
                    raise APICallError("AI-CREATE API key not found in config or environment (checked AI_CREATE_KEY, NUS_API_KEY)")
            elif self.provider == "google":
                if not GOOGLE_AVAILABLE:
                    raise APICallError("Google Cloud dependencies not available. Please install google-cloud-aiplatform and vertexai.")
                if "meta" in config["model"]:
                    self.project_id = config["project_id"]
                    self.location = config["location"]
                    self.model = config["model"]
                else:
                    os.environ["GOOGLE_PROJECT_ID"] = config["project_id"]
                    os.environ["GOOGLE_REGION"] = config["location"]
                    self.client = ai.Client()
                    self.model = f"{self.provider}:{config['model']}"
            elif self.provider == "sglang":
                # Initialize SGLang using OpenAI client
                self.client = OpenAI(
                    base_url=f"http://localhost:{config.get('port', 30000)}/v1",
                    api_key="None",  # SGLang doesn't require an API key
                )
                self.model = config["model"]
            elif self.provider == "ollama":
                self.client = ai.Client()
                self.model = f"{self.provider}:{config['model']}"
                self.client.configure(
                    {
                        "ollama": {
                            "timeout": 60,
                        }
                    }
                )
            elif self.provider == "together":
                self.client = ai.Client()
                self.model = f"{self.provider}:{config['model']}"
                self.client.configure(
                    {
                        "together": {
                            "timeout": 90,
                        }
                    }
                )
            else:
                # For all other providers
                self.client = ai.Client()
                self.model = f"{self.provider}:{config['model']}"

        except Exception as e:
            raise APICallError(f"Error initializing {self.provider} client: {str(e)}")

    def call_api(
        self,
        messages: List[Dict],
        temperature: float,
        response_format: Optional[Dict] = None,
        return_messages: bool = False,
    ) -> Union[str, Tuple[str, List[Dict]]]: # type: ignore
        """Universal API call handler with retries.

        Args:
            messages: List of message dictionaries
            temperature: Float value for temperature
            response_format: Optional response format specifications
            return_messages: If True, returns tuple of (response, messages)

        Returns:
            Either string response or tuple of (response, messages) if return_messages=True
        """
        print(
            f"{Fore.GREEN}Model is {self.model}, temperature is {temperature}{Style.RESET_ALL}"
        )

        # breakpoint()

        # Provider-specific configurations
        provider_configs = {
            "google": {"base_delay": 1, "retry_delay": 3, "jitter": 2},
            "openai": {"base_delay": 1, "retry_delay": 3, "jitter": 1},
            "together": {"base_delay": 1, "retry_delay": 3, "jitter": 1},
            "anthropic": {"base_delay": 1, "retry_delay": 2, "jitter": 1},
            "ollama": {"base_delay": 0, "retry_delay": 0, "jitter": 0},
            "sglang": {"base_delay": 0, "retry_delay": 1, "jitter": 0.5},
            "aicreate": {"base_delay": 1, "retry_delay": 2, "jitter": 1},
            "openrouter": {
                "base_delay": 1,
                "retry_delay": 3,
                "jitter": 1,
            },  # Add OpenRouter configuration
        }

        config = provider_configs[self.provider]

        # print(json.dumps(messages, indent=2, ensure_ascii=False))

        for attempt in range(self.max_retries):
            try:
                # Add retry delay if needed
                if attempt > 0:
                    delay = config["retry_delay"] * attempt + uniform(
                        0, config["jitter"]
                    )
                    print(
                        f"\nRetry attempt {attempt + 1}/{self.max_retries}. Waiting {delay:.2f}s..."
                    )
                    sleep(delay)

                # Get response based on provider
                if self.provider == "openai":
                    if any(
                        f"o{i}" in self.model for i in range(1, 6)
                    ):  # handles o1, o2, o3, o4, o5
                        response = self._call_openai_o1_model(messages)
                    else:
                        api_params = {
                            "model": self.model,
                            "messages": messages,
                            "temperature": temperature,
                        }
                        if response_format:
                            api_params["response_format"] = response_format

                        response = self.client.chat.completions.create(**api_params)
                        response = response.choices[0].message.content
                elif self.provider == "openrouter":
                    # Setup extra headers for OpenRouter if provided
                    extra_headers = {}
                    if self.http_referer:
                        extra_headers["HTTP-Referer"] = self.http_referer
                    if self.x_title:
                        extra_headers["X-Title"] = self.x_title

                    api_params = {
                        "model": self.model,
                        "messages": messages,
                        "temperature": temperature,
                    }
                    if response_format:
                        api_params["response_format"] = response_format
                    if extra_headers:
                        api_params["extra_headers"] = extra_headers

                    response = self.client.chat.completions.create(**api_params)
                    response = response.choices[0].message.content
                elif self.provider == "google" and "meta" in self.model:
                    response = self._call_google_meta_api(messages, temperature)
                elif self.provider == "aicreate":
                    response = self._call_aicreate_api(messages, temperature)
                elif self.provider == "sglang":
                    response = self.client.chat.completions.create(
                        model=self.model,
                        messages=typed_messages, # type: ignore
                        temperature=temperature,
                        max_tokens=2048,
                    )
                    response = response.choices[0].message.content
                else:
                    api_params = {
                        "model": self.model,
                        "messages": messages,
                        "temperature": temperature,
                    }
                    if response_format:
                        api_params["response_format"] = response_format

                    response = self.client.chat.completions.create(**api_params)
                    response = response.choices[0].message.content

                # Return based on return_messages flag
                response_str = str(response) if response is not None else "No response received"
                return (response_str, messages) if return_messages else response_str

            except Exception as e:
                error_msg = str(e)
                if hasattr(e, "response") and hasattr(e, "status_code"):
                    error_msg = f"Error code: {getattr(e, 'status_code', 'N/A')} - {error_msg} - Response: {getattr(e, 'response', 'N/A')}"

                logging.error(
                    f"BaseAgent: API call failed for {self.provider} (Attempt {attempt + 1}/{self.max_retries})",
                    exc_info=e,
                )

                if attempt == self.max_retries - 1:
                    # hack to prevent Anthropic error 400s from crashing the program
                    if self.provider == "anthropic" and getattr(e, 'status_code', None) == 400:
                        return (
                            ("Sorry, I can't assist with that request.", messages)
                            if return_messages
                            else "Sorry, I can't assist with that request."
                        )
                    if self.provider == "google" and GOOGLE_AVAILABLE:
                        try:
                            from vertexai.generative_models import ResponseValidationError
                            if isinstance(e, ResponseValidationError):
                                return (
                                    ("Sorry, I can't assist with that request.", messages)
                                    if return_messages
                                    else "Sorry, I can't assist with that request."
                                )
                        except ImportError:
                            pass
                    
                    raise APICallError(f"All API calls failed after {self.max_retries} attempts: {error_msg}")

    def _call_google_meta_api(self, messages: List[Dict], temperature: float) -> str:
        """Handle Google-hosted Meta models."""
        if not GOOGLE_AVAILABLE:
            raise APICallError("Google Cloud dependencies not available")
            
        import google.auth
        import google.auth.transport.requests
            
        credentials, _ = google.auth.default(
            scopes=["https://www.googleapis.com/auth/cloud-platform"]
        )
        # Ensure credentials are refreshable and have the required scopes
        if hasattr(credentials, "with_scopes"):
            credentials = credentials.with_scopes(
                ["https://www.googleapis.com/auth/cloud-platform"]
            )
        auth_req = google.auth.transport.requests.Request()
        # Only refresh if the credentials object supports it (fixes 'Scoped' object issue)
        if hasattr(credentials, "refresh") and callable(getattr(credentials, "refresh", None)):
            credentials.refresh(auth_req) # type: ignore
        else:
            # If credentials do not support refresh, skip refreshing
            logging.debug("Credentials object does not support refresh; skipping refresh step.")

        response = requests.post(
            f"https://{self.location}-aiplatform.googleapis.com/v1/projects/{self.project_id}/locations/{self.location}/endpoints/openapi/chat/completions",
            headers={
                "Authorization": f"Bearer {getattr(credentials, 'token', getattr(credentials, 'id_token', None)) or (_ for _ in ()).throw(APICallError('No valid token found in credentials'))}",
                "Content-Type": "application/json",
            },
            json={
                "model": self.model,
                "messages": messages,
                "temperature": temperature,
            },
        )

        if response.status_code != 200:
            raise APICallError(f"Error {response.status_code}: {response.text}")
        return response.json()["choices"][0]["message"]["content"]

    def _call_aicreate_api(self, messages: List[Dict], temperature: float) -> str:
        """Handle AI-CREATE API calls."""
        headers = {
            "Content-Type": "application/json",
            "Ocp-Apim-Subscription-Key": self.api_key,
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
        }
        
        # Convert messages to the expected format
        history = []
        system_content = ""
        
        for msg in messages:
            if msg["role"] == "system":
                # Incorporate system message into the first user message
                system_content = msg["content"]
            elif msg["role"] == "user":
                content = msg["content"]
                if system_content:
                    # Add system instructions to the first user message
                    content = f"{system_content}\n\n{content}"
                    system_content = ""  # Only add once
                history.append({"user": content})
            elif msg["role"] == "assistant":
                history.append({"assistant": msg["content"]})
        
        payload = {
            "approach": "llm",
            "email": self.email,  # Use the configured email
            "history": history,
            "overrides": {
                "approach_settings": {
                    "model_choice": self.model
                }
            },
            "stream": False
        }
        
        # Try multiple potential endpoints - /backend/v2/chat is currently returning 404
        endpoints = [
            "https://chat-dev.nus.edu.sg/backend/v2/chat",
        ]
        
        last_error = None
        for endpoint in endpoints:
            for attempt in range(self.max_retries):
                try:
                    logging.debug(f"Trying endpoint: {endpoint} (attempt {attempt + 1}/{self.max_retries})")
                    logging.debug(f"Payload model: {payload['overrides']['approach_settings']['model_choice']}")
                    
                    # Use exponential backoff with jitter
                    timeout = 60 + (attempt * 30)  # Increase timeout with retries
                    response = requests.post(
                        endpoint, 
                        json=payload, 
                        headers=headers, 
                        timeout=timeout
                    )
                    logging.debug(f"Response status: {response.status_code}")
                    if response.status_code != 200:
                        logging.debug(f"Response body: {response.text[:500]}")
                    
                    if response.status_code == 200:
                        result = response.json()
                        logging.debug(f"Response keys: {result.keys()}")
                        if "answer" in result:
                            return result["answer"]
                        else:
                            logging.error(f"Unexpected response format: {result}")
                            raise APICallError(f"Unexpected response format: {result}")
                    elif response.status_code in [429, 500, 502, 503, 504]:
                        # Retry-able status codes
                        last_error = f"HTTP {response.status_code}: {response.text}"
                        logging.warning(f"Retry-able error: {last_error}")
                        if attempt < self.max_retries - 1:
                            sleep_time = (2 ** attempt) + uniform(0, 1)  # Exponential backoff with jitter
                            logging.info(f"Waiting {sleep_time:.2f}s before retry...")
                            sleep(sleep_time)
                            continue
                    else:
                        # Non-retry-able status codes
                        error_body = response.text[:500] if len(response.text) > 500 else response.text
                        logging.error(f"HTTP {response.status_code}: {error_body}")
                        logging.error(f"Request payload model: {self.model}")
                        logging.error(f"Request headers present: {list(headers.keys())}")
                        last_error = f"HTTP {response.status_code}: {error_body}"
                        break  # Don't retry non-retry-able errors
                        
                except requests.exceptions.Timeout as e:
                    last_error = f"Timeout error: {str(e)}"
                    logging.warning(f"Timeout on attempt {attempt + 1}: {last_error}")
                    if attempt < self.max_retries - 1:
                        sleep_time = (2 ** attempt) + uniform(0, 1)
                        logging.info(f"Waiting {sleep_time:.2f}s before retry...")
                        sleep(sleep_time)
                        continue
                except requests.exceptions.ConnectionError as e:
                    last_error = f"Connection error: {str(e)}"
                    logging.warning(f"Connection error on attempt {attempt + 1}: {last_error}")
                    if attempt < self.max_retries - 1:
                        sleep_time = (2 ** attempt) + uniform(0, 1)
                        logging.info(f"Waiting {sleep_time:.2f}s before retry...")
                        sleep(sleep_time)
                        continue
                except requests.exceptions.RequestException as e:
                    last_error = f"Request exception: {str(e)}"
                    logging.error(f"Request exception for {endpoint}: {e}")
                    break  # Don't retry generic request exceptions
                except Exception as e:
                    last_error = f"Unexpected error: {str(e)}"
                    logging.error(f"Unexpected error: {e}")
                    break
                
                # If we get here, all retries for this endpoint failed
                break
                
        raise APICallError(f"All AI-CREATE endpoints failed. Last error: {last_error}")

    def _call_openai_o1_model(self, messages: List[Dict]) -> str:
        """Handle OpenAI o1 models which only accept user messages."""
        # Warning about message handling
        print(
            "\nWarning: OpenAI o1 model only accepts user messages. System messages will be ignored."
        )

        # Format message for o1 model
        formatted_messages = [
            {
                "role": "user",
                "content": [
                    {
                        "type": "text",
                        "text": messages[-1][
                            "content"
                        ],  # Just take the last user message
                    }
                ],
            }
        ]

        response = self.client.chat.completions.create(
            model=self.model, messages=formatted_messages # type: ignore
        )
        return response.choices[0].message.content or "No content received"


def main():
    """Test different model configurations."""
    test_configs = [
        # OpenAI standard config
        {
            "provider": "openai",
            "model": "gpt-4o",
            "max_retries": 3,
            "temperature": 0,
            # "response_format": {"type": "json_object"}  # Correct format as a dictionary if json response is needed (only for openai models) Make sure you include the word json in some form in the message.
        },
        # SGLang config
        {
            "provider": "sglang",
            "model": "Qwen/Qwen2.5-7B-Instruct",
            "port": 30000,
            "max_retries": 3,
            "temperature": 0,
        },
        # OpenAI preview model config
        {
            "provider": "openai",
            "model": "o1-preview",
            "max_retries": 3,
            "temperature": 0,
        },
        # Google standard config
        {
            "provider": "google",
            "model": "gemini-1.5-pro-002",
            "project_id": "mars-lab-429920",
            "location": "us-central1",
            "max_retries": 3,
            "temperature": 0,
        },
        # Google-hosted Meta model config
        {
            "provider": "google",
            "model": "meta/llama-3.1-405b-instruct-maas",
            "project_id": "mars-lab-429920",
            "location": "us-central1",
            "max_retries": 3,
            "temperature": 0,
        },
        # SGLang config
        {
            "provider": "sglang",
            "model": "meta-llama/Meta-Llama-3.1-8B-Instruct",
            "port": 30000,
            "max_retries": 3,
            "temperature": 0,
        },
        # Ollama config
        {
            "provider": "ollama",
            "model": "llama3.1:latest",
            "base_url": "http://localhost:11434/v1",
            "api_key": "ollama",
            "max_retries": 3,
            "temperature": 0,
        },
        # Anthropic config
        {
            "provider": "anthropic",
            "model": "claude-3-sonnet-20240229",
            "max_retries": 3,
            "temperature": 0,
        },
        # OpenRouter config
        # other model anthropic/claude-3, anthropic/claude-3.7-sonnet, deepseek/deepseek-chat
        {
            "provider": "openrouter",
            "model": "deepseek/deepseek-r1",
            "max_retries": 3,
            "temperature": 0,
            # "http_referer": "https://yourapp.com",  # Optional
            # "x_title": "Your App Name"  # Optional
        },
        # AI-CREATE config
        {
            "provider": "aicreate",
            "model": "gpt-4",
            "max_retries": 3,
            "temperature": 0,
        },
    ]

    # Test message for all models
    test_messages = [
        {"role": "system", "content": "You are a helpful assistant."},
        {"role": "user", "content": "What is the capital of France?"},
    ]

    for config in test_configs:
        print("\n" + "=" * 50)
        print(f"Testing {config['provider']} with model {config['model']}")
        print("=" * 50)

        try:
            agent = BaseAgent(config)
            # Test with message inspection
            response, messages = agent.call_api(
                messages=test_messages,
                temperature=config["temperature"],
                # response_format=config.get('response_format'),  # Pass response_format from config
                return_messages=True,
            )
            print(f"\nMessages sent: {messages}")
            print(f"\nResponse: {response}")
            print("\nTest completed successfully!")

        except Exception as e:
            print(f"Error testing configuration: {str(e)}")

        print("-" * 50)
    breakpoint()


if __name__ == "__main__":
    main()
