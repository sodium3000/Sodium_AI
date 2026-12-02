"""
core/llm.py — Modular LLM Provider Architecture & Ollama Integration for JARVIS

Provides:
- BaseLLMProvider (Abstract Base Class)
- ToolCall & LLMResponse dataclasses
- OllamaLocalLLM (Local offline inference with Qwen2.5:3b via Ollama API)
- LLMRouter (Dynamic routing between offline local brain and online cloud providers)
"""

from __future__ import annotations

import json
import logging
import re
import socket
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional, Union

import requests

logger = logging.getLogger("JARVIS_LLM")


@dataclass
class ToolCall:
    """Represents a structured tool invocation requested by an LLM."""
    id: str
    name: str
    parameters: Dict[str, Any] = field(default_factory=dict)


@dataclass
class LLMResponse:
    """Standardized response container for LLM outputs."""
    content: str
    tool_calls: List[ToolCall] = field(default_factory=list)
    raw: Dict[str, Any] = field(default_factory=dict)


class BaseLLMProvider(ABC):
    """Abstract base class for all LLM providers (local or cloud)."""

    @property
    @abstractmethod
    def provider_name(self) -> str:
        """Human-readable provider and model name."""
        pass

    @abstractmethod
    def is_available(self) -> bool:
        """Checks if the provider service is reachable and operational."""
        pass

    @abstractmethod
    def generate_text(
        self,
        prompt: str,
        system_prompt: Optional[str] = None,
        temperature: float = 0.7,
        max_tokens: Optional[int] = None,
    ) -> str:
        """Generates a plain text completion for a single prompt."""
        pass

    @abstractmethod
    def generate_structured(
        self,
        prompt: str,
        schema: Optional[Dict[str, Any]] = None,
        system_prompt: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Generates a structured JSON output validated against an optional schema."""
        pass

    @abstractmethod
    def chat(
        self,
        messages: List[Dict[str, Any]],
        tools: Optional[List[Dict[str, Any]]] = None,
        system_prompt: Optional[str] = None,
        temperature: float = 0.7,
        max_tokens: Optional[int] = None,
    ) -> LLMResponse:
        """
        Executes a multi-turn chat request with optional tool declarations.
        Returns an LLMResponse with content and/or structured tool_calls.
        """
        pass


class OllamaLocalLLM(BaseLLMProvider):
    """
    Local offline LLM provider powered by the local Ollama instance.
    Runs 100% locally with zero internet, zero API keys, zero cloud dependencies.
    Default model: qwen2.5:3b
    """

    def __init__(
        self,
        model: str = "qwen2.5:3b",
        base_url: str = "http://localhost:11434",
        timeout: int = 60,
    ):
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self._cached_available: Optional[bool] = None
        self._last_availability_check: float = 0.0

    @property
    def provider_name(self) -> str:
        return f"OllamaLocal ({self.model})"

    def is_available(self, force_check: bool = False) -> bool:
        """
        Verifies that the Ollama server is running and the specified model is present.
        Caches result for 5 seconds to minimize polling overhead.
        """
        now = time.time()
        if not force_check and self._cached_available is not None and (now - self._last_availability_check < 5.0):
            return self._cached_available

        try:
            resp = requests.get(f"{self.base_url}/api/tags", timeout=3.0)
            if resp.status_code == 200:
                data = resp.json()
                models = [m.get("name", "") for m in data.get("models", [])]
                model_base = self.model.split(":")[0]
                has_model = any(self.model in m or m.startswith(model_base) for m in models)
                self._cached_available = has_model
                self._last_availability_check = now
                if not has_model:
                    logger.warning(f"[Ollama] Model '{self.model}' not found in installed models: {models}")
                return has_model
            self._cached_available = False
            return False
        except Exception as e:
            logger.debug(f"[Ollama] Availability check failed: {e}")
            self._cached_available = False
            self._last_availability_check = now
            return False

    def generate_text(
        self,
        prompt: str,
        system_prompt: Optional[str] = None,
        temperature: float = 0.7,
        max_tokens: Optional[int] = None,
    ) -> str:
        """Generates text completion using Ollama /api/chat."""
        messages = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": prompt})

        resp = self.chat(messages=messages, temperature=temperature, max_tokens=max_tokens)
        return resp.content

    def generate_structured(
        self,
        prompt: str,
        schema: Optional[Dict[str, Any]] = None,
        system_prompt: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Generates structured JSON output using Ollama's format='json' mode with robust fallback parsing.
        """
        sys_instruction = system_prompt or "You are a structured data extractor. Return ONLY valid JSON."
        if schema:
            sys_instruction += f"\nRequired JSON Schema: {json.dumps(schema)}"

        messages = [
            {"role": "system", "content": sys_instruction},
            {"role": "user", "content": prompt}
        ]

        payload: Dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "stream": False,
            "format": "json",
            "options": {
                "temperature": 0.1,
            }
        }

        try:
            r = requests.post(f"{self.base_url}/api/chat", json=payload, timeout=self.timeout)
            if r.status_code == 200:
                raw_text = r.json().get("message", {}).get("content", "")
                return self._extract_json_dict(raw_text)
            logger.error(f"[Ollama] HTTP {r.status_code} in generate_structured: {r.text}")
            return {}
        except Exception as e:
            logger.error(f"[Ollama] generate_structured error: {e}")
            return {}

    def chat(
        self,
        messages: List[Dict[str, Any]],
        tools: Optional[List[Dict[str, Any]]] = None,
        system_prompt: Optional[str] = None,
        temperature: float = 0.7,
        max_tokens: Optional[int] = None,
    ) -> LLMResponse:
        """
        Sends conversation turns and optional tool schemas to Ollama /api/chat.
        Extracts native tool_calls or structured JSON tool calls if emitted in text.
        """
        formatted_messages = []
        if system_prompt and (not messages or messages[0].get("role") != "system"):
            formatted_messages.append({"role": "system", "content": system_prompt})
        formatted_messages.extend(messages)

        payload: Dict[str, Any] = {
            "model": self.model,
            "messages": formatted_messages,
            "stream": False,
            "options": {
                "temperature": temperature,
            }
        }
        if max_tokens:
            payload["options"]["num_predict"] = max_tokens

        if tools:
            payload["tools"] = tools

        try:
            r = requests.post(f"{self.base_url}/api/chat", json=payload, timeout=self.timeout)
            if r.status_code != 200:
                err_msg = f"Ollama HTTP error {r.status_code}: {r.text}"
                logger.error(f"[Ollama] {err_msg}")
                return LLMResponse(content="", tool_calls=[], raw={"error": err_msg})

            data = r.json()
            msg = data.get("message", {})
            content = msg.get("content", "").strip()
            raw_tool_calls = msg.get("tool_calls", [])

            parsed_tool_calls: List[ToolCall] = []

            # 1. Native tool calls from Ollama
            if raw_tool_calls:
                for idx, tc in enumerate(raw_tool_calls):
                    fn = tc.get("function", {})
                    fn_name = fn.get("name", "")
                    fn_args = fn.get("arguments", {})
                    if isinstance(fn_args, str):
                        try:
                            fn_args = json.loads(fn_args)
                        except Exception:
                            fn_args = {}
                    if fn_name:
                        call_id = tc.get("id") or f"call_{idx}_{int(time.time()*1000)}"
                        parsed_tool_calls.append(ToolCall(
                            id=call_id,
                            name=fn_name,
                            parameters=fn_args if isinstance(fn_args, dict) else {}
                        ))

            # 2. Fallback structured tool extraction if no native tool calls were parsed
            if not parsed_tool_calls and content and tools:
                fallback_call = self._extract_fallback_tool_call(content, tools)
                if fallback_call:
                    parsed_tool_calls.append(fallback_call)

            return LLMResponse(
                content=content,
                tool_calls=parsed_tool_calls,
                raw=data
            )

        except requests.exceptions.ConnectionError as e:
            err = f"Cannot connect to Ollama at {self.base_url}. Ensure Ollama service is running."
            logger.error(f"[Ollama] {err}")
            return LLMResponse(content=err, tool_calls=[], raw={"error": str(e)})
        except Exception as e:
            logger.error(f"[Ollama] Chat execution error: {e}", exc_info=True)
            return LLMResponse(content="", tool_calls=[], raw={"error": str(e)})

    def _extract_json_dict(self, text: str) -> Dict[str, Any]:
        """Safely extracts a JSON dictionary from text containing markdown or raw JSON."""
        if not text:
            return {}
        clean = text.strip()
        clean = re.sub(r"^```(?:json)?\s*", "", clean, flags=re.MULTILINE)
        clean = re.sub(r"\s*```$", "", clean, flags=re.MULTILINE).strip()
        try:
            res = json.loads(clean)
            return res if isinstance(res, dict) else {}
        except Exception:
            match = re.search(r"\{.*\}", text, re.DOTALL)
            if match:
                try:
                    res = json.loads(match.group(0))
                    return res if isinstance(res, dict) else {}
                except Exception:
                    pass
            return {}

    def _extract_fallback_tool_call(self, content: str, tools: List[Dict[str, Any]]) -> Optional[ToolCall]:
        """
        Extracts a tool call if the model formatted its decision as a JSON object in the text response.
        Recognizes formats like:
        {"action": "open_app", "parameters": {"app_name": "notepad"}}
        or {"tool": "open_app", "args": {...}}
        """
        valid_tool_names = set()
        for t in tools:
            if "function" in t and "name" in t["function"]:
                valid_tool_names.add(t["function"]["name"])
            elif "name" in t:
                valid_tool_names.add(t["name"])

        d = self._extract_json_dict(content)
        if not d:
            return None

        # Check action / tool / function keys
        name = d.get("action") or d.get("tool") or d.get("name") or d.get("function")
        if name and isinstance(name, str) and name in valid_tool_names:
            params = d.get("parameters") or d.get("args") or d.get("arguments") or {}
            if not isinstance(params, dict):
                params = {k: v for k, v in d.items() if k not in ("action", "tool", "name", "function", "parameters", "args", "arguments")}
            return ToolCall(
                id=f"fallback_{int(time.time()*1000)}",
                name=name,
                parameters=params
            )
        return None


class RoutingMode(str, Enum):
    AUTO = "auto"
    OFFLINE = "offline"
    LOCAL = "local"
    ONLINE = "online"


class LLMRouter:
    """
    Manages intelligent routing between Offline (Ollama) and Online (Gemini / OpenRouter) providers.
    Supports auto internet connectivity detection and manual mode overrides.
    """

    def __init__(
        self,
        mode: Union[RoutingMode, str] = RoutingMode.AUTO,
        local_provider: Optional[BaseLLMProvider] = None,
    ):
        if isinstance(mode, str):
            try:
                self._mode = RoutingMode(mode.lower())
            except ValueError:
                self._mode = RoutingMode.AUTO
        else:
            self._mode = mode

        self._local_provider = local_provider or OllamaLocalLLM()
        self._last_conn_check: float = 0.0
        self._is_online_cached: bool = False

    @property
    def mode(self) -> RoutingMode:
        return self._mode

    @mode.setter
    def mode(self, new_mode: Union[RoutingMode, str]) -> None:
        if isinstance(new_mode, str):
            try:
                self._mode = RoutingMode(new_mode.lower())
            except ValueError:
                self._mode = RoutingMode.AUTO
        else:
            self._mode = new_mode
        logger.info(f"[LLMRouter] Routing mode set to: {self._mode.value.upper()}")

    def check_internet_connection(self, timeout: float = 1.5) -> bool:
        """
        Fast socket-based connectivity check (probes Cloudflare 1.1.1.1 or Google DNS 8.8.8.8).
        Caches result for 3 seconds to avoid socket spamming.
        """
        now = time.time()
        if now - self._last_conn_check < 3.0:
            return self._is_online_cached

        targets = [("1.1.1.1", 53), ("8.8.8.8", 53)]
        online = False
        for host, port in targets:
            try:
                s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                s.settimeout(timeout)
                s.connect((host, port))
                s.close()
                online = True
                break
            except Exception:
                continue

        self._is_online_cached = online
        self._last_conn_check = now
        return online

    def should_use_local(self) -> bool:
        """Determines if JARVIS should use the local LLM brain for the current request."""
        if self._mode in (RoutingMode.OFFLINE, RoutingMode.LOCAL):
            return True
        if self._mode == RoutingMode.ONLINE:
            return False
        # AUTO mode: use local if offline
        return not self.check_internet_connection()

    def get_local_provider(self) -> BaseLLMProvider:
        """Returns the local LLM provider instance."""
        return self._local_provider

    def get_status_summary(self) -> Dict[str, Any]:
        """Returns a snapshot of provider routing status."""
        is_online = self.check_internet_connection()
        local_avail = self._local_provider.is_available()
        active_target = "LOCAL (Ollama)" if self.should_use_local() else "ONLINE (Gemini/Cloud)"

        return {
            "mode": self._mode.value,
            "internet_reachable": is_online,
            "local_ollama_ready": local_avail,
            "local_provider_name": self._local_provider.provider_name,
            "active_routing_target": active_target,
        }


# Global default router instance
_default_router: Optional[LLMRouter] = None


def get_llm_router(mode: str = "auto") -> LLMRouter:
    """Returns the singleton LLMRouter instance."""
    global _default_router
    if _default_router is None:
        _default_router = LLMRouter(mode=mode)
    elif mode and mode != "auto":
        _default_router.mode = mode
    return _default_router
