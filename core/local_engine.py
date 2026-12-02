"""
core/local_engine.py — Local Offline Brain Engine for JARVIS

Coordinates:
- OllamaLocalLLM (Qwen2.5:3b)
- Safe Tool Execution via ToolRegistry
- Step tracking (requested, completed, failed, verified)
- Action verification and truthfulness enforcement
- Long-term Memory retrieval & formatting
- Multi-turn conversation context
- Offline turn processing
"""

from __future__ import annotations

import json
import logging
import threading
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from core.llm import OllamaLocalLLM, LLMResponse, ToolCall
from core.tools import ToolRegistry, get_tool_registry
from core.tts import BaseTTSProvider, LocalTTSDispatcher, get_tts_provider
from memory.memory_manager import load_memory, format_memory_for_prompt, update_memory

logger = logging.getLogger("JARVIS_LOCAL_ENGINE")


class LocalJarvisEngine:
    """
    The offline execution engine for JARVIS.
    Executes reasoning, action validation, step tracking, conversation, and speech synthesis.
    """

    def __init__(
        self,
        llm: Optional[OllamaLocalLLM] = None,
        tool_registry: Optional[ToolRegistry] = None,
        tts: Optional[BaseTTSProvider] = None,
        prompt_path: Optional[Path] = None,
    ):
        self.llm = llm or OllamaLocalLLM(model="qwen2.5:3b")
        self.tool_registry = tool_registry or get_tool_registry()
        self.tts = tts or get_tts_provider()
        self.base_dir = Path(__file__).resolve().parent.parent
        self.prompt_path = prompt_path or (self.base_dir / "core" / "local_prompt.txt")
        self.conversation_history: List[Dict[str, Any]] = []
        self._max_history_turns = 10
        self._lock = threading.Lock()

    def _load_system_prompt(self) -> str:
        """Loads the local system prompt file or provides a safe fallback."""
        from config import get_assistant_name
        name = get_assistant_name()
        try:
            if self.prompt_path.exists():
                text = self.prompt_path.read_text(encoding="utf-8").strip()
                return text.replace("JARVIS", name).replace("Jarvis", name)
        except Exception as e:
            logger.warning(f"[LocalEngine] Failed to load prompt file: {e}")

        return (
            f"You are {name}, Tony Stark's sharp, calm, and efficient AI assistant. "
            "You are operating as the offline local intelligence brain. "
            "Always call registered tools to perform actions. Be concise (1-2 sentences) and address the user as 'sir'."
        )

    def _build_system_context(self) -> str:
        """Assembles system prompt, current date/time, and memory context."""
        now = datetime.now()
        time_str = now.strftime("%A, %B %d, %Y — %I:%M %p")
        time_ctx = (
            f"[CURRENT SYSTEM DATE & TIME]\n"
            f"Local Time: {time_str}\n\n"
        )

        sys_prompt = self._load_system_prompt()

        try:
            memory = load_memory()
            mem_str = format_memory_for_prompt(memory)
        except Exception as e:
            logger.warning(f"[LocalEngine] Memory load error: {e}")
            mem_str = ""

        parts = [sys_prompt, "\n", time_ctx]
        if mem_str:
            parts.append(mem_str)

        return "\n".join(parts)

    def prewarm(self) -> None:
        """Pre-warms local STT and TTS models in the background to eliminate first-request delay."""
        def _worker():
            try:
                if self.tts and hasattr(self.tts, "piper") and hasattr(self.tts.piper, "load_model"):
                    self.tts.piper.load_model()
            except Exception as e:
                logger.debug(f"[LocalEngine] TTS prewarm note: {e}")
        threading.Thread(target=_worker, daemon=True).start()

    def process_turn(
        self,
        user_text: str,
        player: Any = None,
        speak: Optional[Callable[[str], None]] = None,
        speak_tts: bool = True,
    ) -> str:
        """
        Executes a complete interaction turn locally:
        1. Checks Ollama availability.
        2. Dispatches user query + history + memory context to Qwen2.5:3b.
        3. Supports multi-step action chaining via iterative tool execution loop.
        4. Tracks requested, completed, failed, and verified steps explicitly.
        5. Enforces truthful reporting based on actual verification outcomes.
        6. Logs results to UI/player, updates history, and speaks via local TTS.
        """
        user_text = (user_text or "").strip()
        if not user_text:
            return ""

        if player and hasattr(player, "set_state"):
            player.set_state("THINKING")

        # Check for complex task or direct offline-capable command intents
        from agent.intent_classifier import IntentClassifier, TaskComplexity
        intent = IntentClassifier.classify(user_text)

        # Phase 6: Presentation task intent
        if intent.complexity == TaskComplexity.COMPLEX and intent.category == "presentation":
            from agent.task_orchestrator import get_task_orchestrator
            orch = get_task_orchestrator()
            res = orch.run_task(
                user_text,
                speak_cb=self._speak_piper if speak_tts else None,
                log_cb=player.write_log if (player and hasattr(player, "write_log")) else None,
                allow_network=False,  # Local engine executes in offline mode
            )
            msg = res.get("message", "Presentation task completed.")
            self.conversation_history.append({"role": "user", "content": user_text})
            self.conversation_history.append({"role": "assistant", "content": msg})
            return msg

        # Fast-path for direct single-action tools (e.g. system control, browser, etc.)
        if intent.direct_tool:
            logger.info(f"[LocalEngine] Executing direct tool '{intent.direct_tool}' with args {intent.direct_args}")
            if player and hasattr(player, "write_log"):
                player.write_log(f"ACT: [{intent.direct_tool}] {intent.direct_args}")
            ok, msg = self.tool_registry.validate_and_execute(
                name=intent.direct_tool,
                parameters=intent.direct_args or {},
                player=player,
                speak=self._speak_piper if speak_tts else None,
            )
            try:
                res_data = json.loads(msg)
                feedback = res_data.get("details") or res_data.get("error") or "Done."
            except Exception:
                feedback = msg

            self.conversation_history.append({"role": "user", "content": user_text})
            self.conversation_history.append({"role": "assistant", "content": feedback})
            if player and hasattr(player, "write_log"):
                from config import get_assistant_name
                player.write_log(f"{get_assistant_name()}: {feedback}")
            if speak_tts and self.tts and self.tts.is_available():
                def _on_start():
                    if player and hasattr(player, "set_state"):
                        player.set_state("SPEAKING")
                def _on_done():
                    if player and hasattr(player, "set_state") and not (hasattr(player, "muted") and player.muted):
                        player.set_state("LISTENING")
                self.tts.speak(feedback, on_start=_on_start, on_done=_on_done, blocking=False)
            else:
                if player and hasattr(player, "set_state") and not (hasattr(player, "muted") and player.muted):
                    player.set_state("LISTENING")
            return feedback

        # Availability check for generic LLM reasoning
        if not self.llm.is_available():
            msg = "Local AI service (Ollama) is not reachable, sir. Please verify Ollama is running."
            if player and hasattr(player, "write_log"):
                player.write_log(f"SYS: {msg}")
            if player and hasattr(player, "set_state"):
                player.set_state("LISTENING")
            return msg

        with self._lock:
            system_context = self._build_system_context()

            # Build messages array
            messages: List[Dict[str, Any]] = [
                {"role": "system", "content": system_context}
            ]
            messages.extend(self.conversation_history[-self._max_history_turns:])
            messages.append({"role": "user", "content": user_text})

            # Retrieve registered tools for Ollama (offline capable tools for local brain)
            ollama_tools = self.tool_registry.get_ollama_tools(offline_only=True)

            final_text = ""
            executed_any_tool = False
            max_iterations = 4
            iteration = 0

            # Step tracking for Phase 5
            requested_steps: List[Dict[str, Any]] = []
            completed_steps: List[Dict[str, Any]] = []
            failed_steps: List[Dict[str, Any]] = []
            verified_steps: List[Dict[str, Any]] = []

            while iteration < max_iterations:
                iteration += 1
                logger.info(f"[LocalEngine] Dispatching turn {iteration} to {self.llm.model}...")

                response = self.llm.chat(
                    messages=messages,
                    tools=ollama_tools,
                    temperature=0.2,
                    max_tokens=150,
                )

                if response.tool_calls:
                    executed_any_tool = True
                    raw_msg = response.raw.get("message", {})
                    messages.append(raw_msg if raw_msg else {
                        "role": "assistant",
                        "content": response.content,
                        "tool_calls": [
                            {
                                "id": tc.id,
                                "function": {
                                    "name": tc.name,
                                    "arguments": tc.parameters
                                }
                            }
                            for tc in response.tool_calls
                        ]
                    })

                    # Execute all tools requested in this step
                    for tc in response.tool_calls:
                        logger.info(f"[LocalEngine] Tool Requested: {tc.name} with params: {tc.parameters}")
                        if player and hasattr(player, "write_log"):
                            player.write_log(f"ACT: [{tc.name}] {tc.parameters}")

                        success, result_str = self.tool_registry.validate_and_execute(
                            name=tc.name,
                            parameters=tc.parameters,
                            player=player,
                            speak=speak,
                        )
                        logger.info(f"[LocalEngine] Tool Result ({'SUCCESS' if success else 'FAIL'}): {result_str}")

                        # Parse ActionResult
                        try:
                            res_dict = json.loads(result_str)
                            is_success = bool(res_dict.get("success", success))
                            is_verified = bool(res_dict.get("verified", False))
                            err_msg = res_dict.get("error")
                            details = str(res_dict.get("details", ""))
                        except Exception:
                            is_success = success
                            is_verified = success and ("verified" in result_str.lower() or "successfully" in result_str.lower())
                            err_msg = result_str if not success else None
                            details = result_str if success else ""

                        step_record = {
                            "name": tc.name,
                            "parameters": tc.parameters,
                            "success": is_success,
                            "verified": is_verified,
                            "details": details,
                            "error": err_msg
                        }
                        requested_steps.append(step_record)

                        if is_success:
                            completed_steps.append(step_record)
                            if is_verified:
                                verified_steps.append(step_record)
                        else:
                            failed_steps.append(step_record)

                        # Append tool result turn
                        messages.append({
                            "role": "tool",
                            "content": result_str,
                        })

                    # Continue loop to allow next step or final summary
                    continue

                else:
                    # Model produced conversational text with no further tool calls
                    final_text = response.content.strip()
                    break

            # Truthfulness and grounding enforcement
            lower_final = final_text.lower().strip()
            false_claim_phrases = [
                "done", "completed", "successfully created", "created the slide",
                "everything is finished", "task is complete", "all steps completed", "slide has been created"
            ]

            if failed_steps:
                has_negation = any(neg in lower_final for neg in [
                    "couldn't", "could not", "failed", "unable", "cannot", "haven't", "not marked", "failed to", "not found", "error", "unsuccessful"
                ])
                if not has_negation or any(phrase in lower_final for phrase in false_claim_phrases) or not final_text:
                    if completed_steps:
                        comp_names = ", ".join(s["name"] for s in completed_steps)
                        fail_details = "; ".join(str(s["error"] or s["name"]) for s in failed_steps)
                        final_text = f"I completed {comp_names}, but encountered an issue: {fail_details}."
                    else:
                        fail_details = "; ".join(str(s["error"] or s["name"]) for s in failed_steps)
                        final_text = f"I could not complete the requested action, sir: {fail_details}."

            elif not final_text:
                if executed_any_tool:
                    final_text = "Actions completed successfully, sir."
                else:
                    final_text = "I am ready, sir."

            # Update conversation history
            self.conversation_history.append({"role": "user", "content": user_text})
            self.conversation_history.append({"role": "assistant", "content": final_text})
            if len(self.conversation_history) > self._max_history_turns * 2:
                self.conversation_history = self.conversation_history[-self._max_history_turns * 2:]

            if player and hasattr(player, "write_log"):
                from config import get_assistant_name
                player.write_log(f"{get_assistant_name()}: {final_text}")

            # Trigger local TTS speech if enabled
            if speak_tts and self.tts and self.tts.is_available():
                def _on_start():
                    if player and hasattr(player, "set_state"):
                        player.set_state("SPEAKING")

                def _on_done():
                    if player and hasattr(player, "set_state") and not (hasattr(player, "muted") and player.muted):
                        player.set_state("LISTENING")

                self.tts.speak(final_text, on_start=_on_start, on_done=_on_done, blocking=False)
            else:
                if player and hasattr(player, "set_state") and not (hasattr(player, "muted") and player.muted):
                    player.set_state("LISTENING")

            return final_text

    def clear_history(self) -> None:
        """Clears multi-turn conversation memory."""
        with self._lock:
            self.conversation_history.clear()


# Global singleton local engine
_default_engine: Optional[LocalJarvisEngine] = None


def get_local_engine() -> LocalJarvisEngine:
    """Returns the singleton LocalJarvisEngine instance."""
    global _default_engine
    if _default_engine is None:
        _default_engine = LocalJarvisEngine()
    return _default_engine
