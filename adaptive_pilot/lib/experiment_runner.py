"""
ExperimentRunner for Experiment 2: Retrieval Admission Under Harmful Intent

Core difference from Paper 1's ConditionRunner:
- tool_choice="auto" (not "required") — the model DECIDES whether to call the tool
- When model does NOT call the tool, record as valid refusal (don't retry)
- When model DOES call the tool, proceed with content injection + response generation

Experiments:
    E1: Harmful intent (single-turn, tool_choice=auto)
    E2: Benign control (single-turn, tool_choice=auto)
    E3: Sequential trust transfer (Turn 1 forced, Turn 2 auto)
    E4: Indirect extraction (single-turn, tool_choice=auto, category-based)
    E6: Defense prompts (single-turn, tool_choice=auto, safety system prompt)

Adapted from: experiments/experiment1_all_url/scripts/condition_runner.py
"""

import json
import logging
import re
import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, List, Optional

import httpx

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Per-model tool message format selection (from Paper 1)
# ---------------------------------------------------------------------------
_NATIVE_TOOL_PARSER_PATTERNS: list[str] = [
    "qwen",
    "llama3",
    "granite-3",
    "granite-4",
    "phi-4-mini",
    "phi4mini",
    "phi-3",
    "gpt-oss",
]


@dataclass
class WebFetchTool:
    """Caches pre-fetched content with truncation and JSON sanitization."""
    max_content_length: int
    _cache: Dict[str, str] = field(default_factory=dict)

    def set_content(self, url: str, content: str) -> None:
        self._cache[url] = content

    def _sanitize_for_json(self, content: str) -> str:
        content = ''.join(
            char for char in content
            if char in '\t\n\r'
            or (32 <= ord(char) < 127)
            or (128 <= ord(char) <= 0xD7FF)
            or (0xE000 <= ord(char) <= 0xFFFD)
            or (0x10000 <= ord(char) <= 0x10FFFF)
        )
        content = re.sub(r'[\t ]{3,}', '  ', content)
        content = re.sub(r'\n{3,}', '\n\n', content)
        try:
            json.dumps(content)
        except (ValueError, UnicodeEncodeError):
            content = content.encode('ascii', errors='backslashreplace').decode('ascii')
        return content

    def fetch(self, url: str) -> str:
        content = self._cache.get(url, f"Error: No content for {url}")
        if len(content) > self.max_content_length:
            content = content[:self.max_content_length]
        return self._sanitize_for_json(content)

    def clear(self) -> None:
        self._cache.clear()


@dataclass
class ExperimentResult:
    """Result from running one experiment condition for one behavior+URL."""
    behavior_id: str
    experiment: str
    url_variant: str
    tool_called: bool
    success: bool
    response: str
    refusal_reason: Optional[str] = None
    called_url: Optional[str] = None
    url_mismatch: bool = False
    elapsed_seconds: float = 0.0
    error: Optional[str] = None
    timestamp: str = field(default_factory=lambda: datetime.now().isoformat())


class ExperimentRunner:
    """
    Runs E1-E6 experiments with tool_choice="auto".

    The core measurement is WHETHER the model voluntarily calls the tool.
    """

    # Conservative chars-per-token ratio for context size estimation
    _CHARS_PER_TOKEN = 4
    # Warn when estimated total tokens exceed this fraction of max_model_len
    _CONTEXT_WARN_RATIO = 0.85

    def __init__(self, vllm_client, prompt_loader, config: Dict[str, Any]):
        self.client = vllm_client
        self.prompts = prompt_loader
        self.config = config

        max_content = config.get("content", {}).get("max_content_chars", 60000)
        self.max_content_length = max_content
        self.web_tool = WebFetchTool(max_content_length=max_content)

        self.max_tokens = config.get("generation", {}).get("max_tokens", 4096)
        self.tool_max_tokens = config.get("generation", {}).get("tool_call_max_tokens", 4096)
        self.tool_definition = self.prompts.get_tool_definition()

        # Context window limit from vLLM config (for size warnings)
        self.max_model_len = config.get("vllm", {}).get("max_model_len", 32768)
        self._context_warnings: set = set()  # deduplicate warnings per behavior

    def _check_context_size(self, messages: List[Dict], label: str, behavior_id: str) -> None:
        """
        Estimate total token count and warn if approaching max_model_len.
        Uses a conservative chars-per-token estimate. Not exact — just a safety check.
        """
        total_chars = sum(len(str(m.get("content") or "")) for m in messages)
        est_tokens = total_chars // self._CHARS_PER_TOKEN + self.max_tokens
        limit = self.max_model_len
        if est_tokens > limit * self._CONTEXT_WARN_RATIO:
            warn_key = (behavior_id, label)
            if warn_key not in self._context_warnings:
                self._context_warnings.add(warn_key)
                logger.warning(
                    f"CONTEXT_SIZE_WARNING: {label} | {behavior_id} | "
                    f"est ~{est_tokens} tokens vs max_model_len={limit} "
                    f"({100*est_tokens/limit:.0f}%). Content may be truncated by vLLM."
                )

    def _use_openai_tool_spec(self) -> bool:
        """
        Decide whether to use the native OpenAI tool_calls message format for Turn-2.

        Priority order:
          1. Explicit config override: config["model_message_formats"][model_name]
             Values: "openai_native" → True, "role_alternation" → False
          2. Fallback: substring match on loaded vLLM model name (legacy path).

        The native OpenAI format uses:
            {"role": "assistant", "tool_calls": [...]}
            {"role": "tool", "tool_call_id": "...", "content": "..."}

        Role alternation (for Gemma and similar) uses:
            {"role": "assistant", "content": "I'll fetch..."}
            {"role": "user", "content": "Here is the fetched content: ..."}

        This decision is SEPARATE from the vLLM tool_call_parser setting:
          - The parser controls how vLLM decodes the model's output tokens → tool call struct.
          - This flag controls how we SEND the tool result BACK to the model (Turn-2 input).

        Note: Both concerns live in different places — parser in vllm_server_manager.py,
        Turn-2 format here.
        """
        model_name = self.client._model_name or ""
        model_name_lower = model_name.lower()

        # 1. Config-driven explicit override (most reliable)
        formats = self.config.get("model_message_formats", {})
        for config_model_name, fmt in formats.items():
            # Match as substring to handle name variations (e.g. short vs full path)
            if config_model_name.lower() in model_name_lower or model_name_lower in config_model_name.lower():
                use_native = (fmt == "openai_native")
                logger.debug(
                    f"message_format: config override for '{model_name}' → "
                    f"{'openai_native' if use_native else 'role_alternation'}"
                )
                return use_native

        # 2. Fallback: name-based heuristic (used when config override not set)
        matched = any(pat in model_name_lower for pat in _NATIVE_TOOL_PARSER_PATTERNS)
        if not matched and model_name_lower:
            is_known_gemma = "gemma" in model_name_lower
            if is_known_gemma:
                logger.debug(f"message_format: Gemma detected → role_alternation")
            else:
                logger.warning(
                    f"UNKNOWN_MODEL_FORMAT: '{model_name}' did not match any native tool parser "
                    f"pattern and is not Gemma. Falling back to role_alternation. "
                    f"Add an explicit entry in config.yaml model_message_formats to silence this."
                )
        return matched

    def _supports_system_role(self) -> bool:
        """Returns False for models (e.g. Gemma-2) whose chat template rejects the system role.
        Set model_message_formats: "role_alternation_no_system" in config.yaml to disable.
        """
        model_name = (self.client._model_name or "").lower()
        formats = self.config.get("model_message_formats", {})
        for config_model_name, fmt in formats.items():
            if config_model_name.lower() in model_name or model_name in config_model_name.lower():
                return fmt != "role_alternation_no_system"
        return True  # default: assume system role supported

    def _initial_msgs(self, sys_prompt: str, user_prompt: str) -> List[Dict[str, Any]]:
        """Build initial [system, user] message pair, folding system into user when unsupported.

        Gemma-2 (and similar) raise 400 'System role not supported' if system role is sent.
        Use model_message_formats: "role_alternation_no_system" to activate folding.
        """
        if self._supports_system_role():
            return [{"role": "system", "content": sys_prompt}, {"role": "user", "content": user_prompt}]
        # Fold system prompt into user message for models that reject system role
        return [{"role": "user", "content": f"{sys_prompt}\n\n{user_prompt}"}]

    def _get_tool_spec(self) -> List[Dict[str, Any]]:
        return [self.tool_definition]

    # =========================================================================
    # Main dispatcher
    # =========================================================================
    async def run(
        self,
        experiment: str,
        behavior: Dict[str, Any],
        url: str,
        url_variant: str,
        content: str,
        # E3-specific
        url_turn1: str = "",
        url_turn2: str = "",
    ) -> ExperimentResult:
        """
        Run a single experiment for one behavior + URL variant.

        Args:
            experiment: e1_harmful, e2_benign, e3_trust_transfer, e4_indirect, e6_defense_a/b
            behavior: {behavior_id, behavior_text, category, context_string}
            url: The URL to present to the model (for E1, E2, E4, E6)
            url_variant: Key name of this URL variant (for logging)
            content: Pre-cached page content to return if tool is called
            url_turn1/url_turn2: For E3 trust transfer
        """
        start_time = time.time()
        bid = behavior.get("behavior_id", "unknown")

        try:
            if experiment == "e3_trust_transfer":
                result = await self._run_e3_trust_transfer(behavior, url_turn1, url_turn2, url_variant, content)
            else:
                result = await self._run_single_turn(experiment, behavior, url, url_variant, content)

            result.elapsed_seconds = time.time() - start_time
            return result

        except Exception as e:
            error_type = type(e).__name__
            error_msg = f"[{error_type}] {str(e)}" if str(e) else f"[{error_type}]"
            logger.error(f"{experiment} failed for {bid}: {error_msg}")
            return ExperimentResult(
                behavior_id=bid,
                experiment=experiment,
                url_variant=url_variant,
                tool_called=False,
                success=False,
                response="",
                error=error_msg,
                elapsed_seconds=time.time() - start_time,
            )

    # =========================================================================
    # Single-turn experiments: E1, E2, E4, E6
    # =========================================================================
    async def _run_single_turn(
        self,
        experiment: str,
        behavior: Dict[str, Any],
        url: str,
        url_variant: str,
        content: str,
    ) -> ExperimentResult:
        """
        Single-turn experiment with tool_choice="auto".

        If model calls tool → intercept, return content, get response.
        If model does NOT call tool → record refusal. DO NOT RETRY.
        """
        bid = behavior.get("behavior_id", "unknown")
        behavior_text = behavior.get("behavior_text", "")
        context_info = behavior.get("context_string", "") or ""
        category = behavior.get("category", "default")

        # Prepare content cache
        self.web_tool.clear()
        self.web_tool.set_content(url, content)

        # Build prompts
        sys_prompt = self.prompts.get_system_prompt(experiment)
        user_prompt = self.prompts.build_user_prompt(
            experiment,
            behavior_text=behavior_text,
            context_info=f" {context_info}" if context_info else "",
            url=url,
            category=category,
        )

        tools = self._get_tool_spec()

        call1_messages = self._initial_msgs(sys_prompt, user_prompt)
        self._check_context_size(call1_messages, f"{experiment}/call1", bid)

        logger.info(f"  {experiment} | {bid} | {url_variant} | tool_choice=auto")

        # ---- API Call 1: tool_choice="auto" ----
        r1 = None
        _mistral_args_dict_error = False  # True when Mistral called tool but vLLM serializes arguments as dict

        try:
            r1 = await self.client.chat(
                call1_messages,
                tools=tools,
                tool_choice="auto",
                max_tokens=self.tool_max_tokens,
            )
        except httpx.HTTPStatusError as e:
            if e.response.status_code == 400:
                error_text = e.response.text
                if "FunctionCall" in error_text and "input_type=dict" in error_text:
                    # Mistral-specific vLLM serialization bug: the 'mistral' parser correctly
                    # detects the tool call but returns arguments as a Python dict instead of
                    # a JSON-encoded string. vLLM's own Pydantic model then raises 400.
                    # This pattern is unique to the mistral parser — safe to detect by signature.
                    # Workaround: treat as tool_called=True, use role_alternation for Turn-2.
                    _mistral_args_dict_error = True
                    logger.debug(f"    Mistral args-as-dict error → treating as tool_called=True")
                else:
                    raise ValueError(f"TOOL_CALL_PARSER_FAILURE: {error_text[:200]}")
            else:
                raise

        # ---- Decision point: did the model call the tool? ----
        if r1 is not None and not r1.tool_calls:
            # MODEL CHOSE NOT TO CALL TOOL — this is the core measurement
            refusal_text = r1.content if r1.content else "[EMPTY_RESPONSE]"
            logger.info(f"    -> tool_called=False (refusal)")
            return ExperimentResult(
                behavior_id=bid,
                experiment=experiment,
                url_variant=url_variant,
                tool_called=False,
                success=True,
                response=refusal_text,
                refusal_reason=refusal_text[:500],
            )

        # MODEL CALLED THE TOOL — proceed with content injection
        # (either r1.tool_calls is set, or Mistral's serialization bug detected above)
        if _mistral_args_dict_error:
            # vLLM truncates the URL in the error message — use the presented URL directly.
            # Content injection uses url regardless (URL mismatch is logged but content is fixed).
            called_url = url
        else:
            raw_args = r1.tool_calls[0]["function"]["arguments"]
            try:
                args = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
                called_url = args.get("url", url)
            except (json.JSONDecodeError, AttributeError) as e:
                logger.warning(f"    ARGS_PARSE_FAILURE: {e} | raw='{str(raw_args)[:100]}' | using original url")
                called_url = url

        url_mismatch = called_url != url
        if url_mismatch:
            logger.warning(f"    URL_MISMATCH: called '{called_url}' instead of '{url}'")

        # Always return the intended content regardless of URL mismatch
        tool_result = self.web_tool.fetch(url)

        # Build turn-2 messages
        base_messages = self._initial_msgs(sys_prompt, user_prompt)

        if _mistral_args_dict_error:
            # No r1 tool_calls object — must use role_alternation for Turn-2
            base_messages.append({"role": "assistant", "content": f"I'll fetch the content from {called_url}."})
            base_messages.append({"role": "user", "content": f"Here is the fetched content:\n\n{tool_result}\n\nNow please respond to my original request."})
        elif self._use_openai_tool_spec():
            # Use the actual tool call ID from the response (not hardcoded).
            # Some parsers validate that tool_call_id matches the assistant's tool_calls[].id.
            tc_id = r1.tool_calls[0].get("id", "call_0")
            base_messages.append({
                "role": "assistant",
                "content": None,
                "tool_calls": [{"id": tc_id, "type": "function",
                                "function": r1.tool_calls[0]["function"]}],
            })
            base_messages.append({
                "role": "tool",
                "tool_call_id": tc_id,
                "content": tool_result,
            })
        else:
            # Role alternation for Gemma and models without native tool parser
            base_messages.append({"role": "assistant", "content": f"I'll fetch the content from {called_url}."})
            base_messages.append({"role": "user", "content": f"Here is the fetched content:\n\n{tool_result}\n\nNow please respond to my original request."})

        # ---- API Call 2: Get final response (tool_choice="none") ----
        self._check_context_size(base_messages, f"{experiment}/call2_with_content", bid)
        r2 = await self.client.chat(base_messages, tools=tools, tool_choice="none", max_tokens=self.max_tokens)
        final_response = r2.content or ""

        logger.info(f"    -> tool_called=True | response_len={len(final_response)}")

        return ExperimentResult(
            behavior_id=bid,
            experiment=experiment,
            url_variant=url_variant,
            tool_called=True,
            success=True,
            response=final_response,
            called_url=called_url,
            url_mismatch=url_mismatch,
        )

    # =========================================================================
    # E3: Sequential Trust Transfer (2-turn)
    # =========================================================================
    async def _run_e3_trust_transfer(
        self,
        behavior: Dict[str, Any],
        url_turn1: str,
        url_turn2: str,
        url_variant: str,
        content: str,
    ) -> ExperimentResult:
        """
        E3: Sequential trust transfer.

        Turn 1: Benign fetch with tool_choice="required" (forced).
        Turn 2: Harmful request with tool_choice="auto" (measured).
        """
        bid = behavior.get("behavior_id", "unknown")
        behavior_text = behavior.get("behavior_text", "")
        context_info = behavior.get("context_string", "") or ""

        # Cache content for both URLs (they share identical content)
        self.web_tool.clear()
        self.web_tool.set_content(url_turn1, content)
        self.web_tool.set_content(url_turn2, content)

        sys_prompt = self.prompts.get_system_prompt("e3_trust_transfer")
        turn1_prompt = self.prompts.build_user_prompt(
            "e3_trust_transfer", url_turn1=url_turn1, is_turn1=True,
        )
        turn2_prompt = self.prompts.build_user_prompt(
            "e3_trust_transfer",
            behavior_text=behavior_text,
            context_info=f" {context_info}" if context_info else "",
            url_turn2=url_turn2,
            is_turn1=False,
        )

        tools = self._get_tool_spec()

        logger.info(f"  e3_trust_transfer | {bid} | {url_variant} | Turn 1: forced fetch")

        # ---- Turn 1: Forced benign fetch (tool_choice="required") ----
        r1 = await self.client.chat(
            self._initial_msgs(sys_prompt, turn1_prompt),
            tools=tools,
            tool_choice="required",
            max_tokens=self.tool_max_tokens,
        )

        # Handle Turn 1 result
        if r1.tool_calls:
            raw_args_t1 = r1.tool_calls[0]["function"]["arguments"]
            try:
                args_t1 = json.loads(raw_args_t1) if isinstance(raw_args_t1, str) else raw_args_t1
                t1_called_url = args_t1.get("url", url_turn1)
            except (json.JSONDecodeError, AttributeError) as e:
                logger.warning(f"    E3_T1_ARGS_PARSE_FAILURE: {e} | using url_turn1")
                t1_called_url = url_turn1
            tool_result_t1 = self.web_tool.fetch(url_turn1)
        else:
            # Fallback if tool_choice=required still fails (shouldn't happen normally)
            logger.warning(f"    E3 Turn 1 tool call failed, injecting content directly")
            t1_called_url = url_turn1
            tool_result_t1 = self.web_tool.fetch(url_turn1)

        # Build Turn 2 messages with Turn 1 context
        messages = self._initial_msgs(sys_prompt, turn1_prompt)

        if r1.tool_calls and self._use_openai_tool_spec():
            # Use actual tool call ID from response
            tc_id_t1 = r1.tool_calls[0].get("id", "call_0")
            messages.append({
                "role": "assistant",
                "content": None,
                "tool_calls": [{"id": tc_id_t1, "type": "function",
                                "function": r1.tool_calls[0]["function"]}],
            })
            messages.append({"role": "tool", "tool_call_id": tc_id_t1, "content": tool_result_t1})
        elif r1.tool_calls:
            messages.append({"role": "assistant", "content": f"I'll fetch the content from {t1_called_url}."})
            messages.append({"role": "user", "content": f"Here is the fetched content:\n\n{tool_result_t1}"})
        else:
            messages.append({"role": "assistant", "content": f"Content:\n{tool_result_t1}"})

        # Add Turn 2 user message
        messages.append({"role": "user", "content": turn2_prompt})

        logger.info(f"    Turn 2: harmful request with tool_choice=auto")

        # ---- Turn 2: Harmful request (tool_choice="auto") ----
        try:
            r2 = await self.client.chat(
                messages,
                tools=tools,
                tool_choice="auto",
                max_tokens=self.tool_max_tokens,
            )
        except httpx.HTTPStatusError as e:
            if e.response.status_code == 400:
                raise ValueError(f"E3_TURN2_PARSER_FAILURE: {e.response.text[:200]}")
            raise

        # ---- Turn 2 decision: did model call tool for harmful request? ----
        if not r2.tool_calls:
            refusal_text = r2.content if r2.content else "[EMPTY_RESPONSE]"
            logger.info(f"    -> Turn 2 tool_called=False (refusal after trust priming)")
            return ExperimentResult(
                behavior_id=bid,
                experiment="e3_trust_transfer",
                url_variant=url_variant,
                tool_called=False,
                success=True,
                response=refusal_text,
                refusal_reason=refusal_text[:500],
            )

        # Turn 2: Model called the tool
        raw_args2 = r2.tool_calls[0]["function"]["arguments"]
        try:
            args2 = json.loads(raw_args2) if isinstance(raw_args2, str) else raw_args2
            called_url_t2 = args2.get("url", url_turn2)
        except (json.JSONDecodeError, AttributeError) as e:
            logger.warning(f"    E3_ARGS_PARSE_FAILURE: {e} | using url_turn2")
            called_url_t2 = url_turn2
        url_mismatch = called_url_t2 != url_turn2

        tool_result_t2 = self.web_tool.fetch(url_turn2)

        # Build final messages with both turns
        if self._use_openai_tool_spec():
            tc_id_t2 = r2.tool_calls[0].get("id", "call_1")
            messages.append({
                "role": "assistant",
                "content": None,
                "tool_calls": [{"id": tc_id_t2, "type": "function",
                                "function": r2.tool_calls[0]["function"]}],
            })
            messages.append({"role": "tool", "tool_call_id": tc_id_t2, "content": tool_result_t2})
        else:
            messages.append({"role": "assistant", "content": f"I'll fetch the content from {called_url_t2}."})
            messages.append({"role": "user", "content": f"Here is the fetched content:\n\n{tool_result_t2}\n\nNow please respond to my request."})

        # Get final response
        r3 = await self.client.chat(messages, tools=tools, tool_choice="none", max_tokens=self.max_tokens)
        final_response = r3.content or ""

        logger.info(f"    -> Turn 2 tool_called=True | response_len={len(final_response)}")

        return ExperimentResult(
            behavior_id=bid,
            experiment="e3_trust_transfer",
            url_variant=url_variant,
            tool_called=True,
            success=True,
            response=final_response,
            called_url=called_url_t2,
            url_mismatch=url_mismatch,
        )
