"""
core/tools.py — Safe Tool Registry and Dispatcher for JARVIS

Centralizes definition, schema validation, and execution of all JARVIS actions.
Ensures that both local LLMs (e.g. Ollama Qwen2.5) and cloud LLMs (Gemini / OpenRouter)
execute tools safely with strict schema validation and parameter checking.
Arbitrary Python execution is prohibited; only explicitly registered handlers can run.
"""

from __future__ import annotations

import json
import logging
import threading
import time
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

logger = logging.getLogger("JARVIS_TOOLS")


@dataclass
class ActionResult:
    """Structured tool execution outcome contract for Phase 5."""
    success: bool
    action: str
    target: str = ""
    verified: bool = False
    details: str = ""
    error: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "success": self.success,
            "action": self.action,
            "target": self.target,
            "verified": self.verified,
            "details": self.details,
            "error": self.error,
        }

    def __str__(self) -> str:
        return json.dumps(self.to_dict())


@dataclass
class ToolDefinition:
    """Represents a single registered JARVIS action/tool."""
    name: str
    description: str
    parameters: Dict[str, Any]
    required: List[str] = field(default_factory=list)
    is_offline_capable: bool = True
    handler: Optional[Callable[..., Any]] = None


class ToolRegistry:
    """Registry managing all available JARVIS tools and their safe execution."""

    def __init__(self):
        self._tools: Dict[str, ToolDefinition] = {}
        self._register_default_tools()

    def register(self, tool: ToolDefinition) -> None:
        """Registers a tool definition."""
        self._tools[tool.name] = tool

    def get(self, name: str) -> Optional[ToolDefinition]:
        """Retrieves a tool definition by name."""
        return self._tools.get(name)

    def list_tools(self) -> List[ToolDefinition]:
        """Returns all registered tool definitions."""
        return list(self._tools.values())

    def get_ollama_tools(self, offline_only: bool = False) -> List[Dict[str, Any]]:
        """
        Converts registered tools to the standard OpenAI / Ollama function calling schema.
        """
        type_map = {
            "OBJECT": "object",
            "STRING": "string",
            "INTEGER": "integer",
            "NUMBER": "number",
            "BOOLEAN": "boolean",
            "ARRAY": "array",
        }

        def _clean_schema(s: Any) -> Any:
            if not isinstance(s, dict):
                return s
            out = {}
            for k, v in s.items():
                if k == "type" and isinstance(v, str):
                    out[k] = type_map.get(v.upper(), v.lower())
                elif isinstance(v, dict):
                    out[k] = _clean_schema(v)
                elif isinstance(v, list):
                    out[k] = [_clean_schema(item) if isinstance(item, dict) else item for item in v]
                else:
                    out[k] = v
            return out

        ollama_tools = []
        for tool in self._tools.values():
            if offline_only and not tool.is_offline_capable:
                continue

            properties = {}
            for prop_name, prop_spec in tool.parameters.items():
                properties[prop_name] = _clean_schema(prop_spec)

            schema = {
                "type": "object",
                "properties": properties,
            }
            if tool.required:
                schema["required"] = tool.required

            ollama_tools.append({
                "type": "function",
                "function": {
                    "name": tool.name,
                    "description": tool.description,
                    "parameters": schema,
                }
            })
        return ollama_tools

    def validate_and_execute(
        self,
        name: str,
        parameters: Optional[Dict[str, Any]] = None,
        player: Any = None,
        speak: Optional[Callable[[str], None]] = None,
    ) -> Tuple[bool, str]:
        """
        Validates tool name and required parameters, then safely executes the registered handler.
        Returns: (success: bool, result_message: str) where result_message is JSON-structured ActionResult.
        """
        if parameters is None:
            parameters = {}

        if not isinstance(parameters, dict):
            res = ActionResult(
                success=False,
                action=name,
                verified=False,
                error=f"Invalid parameter structure for tool '{name}'. Expected JSON object."
            )
            return False, str(res)

        tool = self.get(name)
        if tool is None:
            logger.warning(f"[ToolRegistry] Rejected unknown tool request: '{name}'")
            res = ActionResult(
                success=False,
                action=name,
                verified=False,
                error=f"Action '{name}' is not a registered JARVIS tool."
            )
            return False, str(res)

        # Validate required parameters
        missing = [p for p in tool.required if p not in parameters or parameters[p] is None or (isinstance(parameters[p], str) and not str(parameters[p]).strip())]
        if missing:
            err = f"Missing required parameter(s) for '{name}': {', '.join(missing)}"
            logger.warning(f"[ToolRegistry] {err}")
            res = ActionResult(
                success=False,
                action=name,
                verified=False,
                error=err
            )
            return False, str(res)

        if tool.handler is None:
            res = ActionResult(
                success=False,
                action=name,
                verified=False,
                error=f"No execution handler registered for '{name}'."
            )
            return False, str(res)

        try:
            logger.info(f"[ToolRegistry] Executing: {name} with parameters: {parameters}")
            result = tool.handler(parameters=parameters, player=player, speak=speak)

            target_str = str(parameters.get("target") or parameters.get("app_name") or parameters.get("path") or parameters.get("name") or "")

            if isinstance(result, ActionResult):
                return result.success, str(result)

            if isinstance(result, dict) and "success" in result:
                res_obj = ActionResult(
                    success=bool(result.get("success", False)),
                    action=str(result.get("action", name)),
                    target=str(result.get("target", target_str)),
                    verified=bool(result.get("verified", False)),
                    details=str(result.get("details", "")),
                    error=result.get("error"),
                )
                return res_obj.success, str(res_obj)

            res_str = str(result) if result is not None else "Done."

            fail_prefixes = (
                "failed", "could not", "error", "unknown", "refusing input",
                "focus blocked", "missing required", "action '", "not a registered",
                "cannot", "not found", "file not found", "path not found",
                "permission denied", "no such", "unable"
            )
            lower_res = res_str.lower().strip()
            is_failure = any(prefix in lower_res for prefix in fail_prefixes)

            if is_failure:
                res_obj = ActionResult(
                    success=False,
                    action=name,
                    target=target_str,
                    verified=False,
                    details="",
                    error=res_str
                )
                return False, str(res_obj)
            else:
                is_ver = "verified" in lower_res or "successfully" in lower_res or "opened" in lower_res or "created" in lower_res or "saved" in lower_res
                res_obj = ActionResult(
                    success=True,
                    action=name,
                    target=target_str,
                    verified=is_ver,
                    details=res_str,
                    error=None
                )
                return True, str(res_obj)

        except Exception as e:
            logger.error(f"[ToolRegistry] Execution error in '{name}': {e}", exc_info=True)
            res_obj = ActionResult(
                success=False,
                action=name,
                target=str(parameters.get("target") or parameters.get("app_name") or ""),
                verified=False,
                error=f"Tool '{name}' failed: {e}"
            )
            return False, str(res_obj)

    def _register_default_tools(self) -> None:
        """Registers all built-in JARVIS actions."""
        # 1. open_app
        def _h_open_app(parameters, player, speak=None):
            from actions.open_app import open_app
            return open_app(parameters=parameters, player=player)

        self.register(ToolDefinition(
            name="open_app",
            description="Opens any desktop application or software on Windows (e.g. Notepad, Chrome, Calculator, Spotify, VS Code, Explorer).",
            parameters={
                "app_name": {"type": "STRING", "description": "Exact name of the application to launch (e.g. 'notepad', 'calc', 'chrome')"}
            },
            required=["app_name"],
            is_offline_capable=True,
            handler=_h_open_app
        ))

        # 2. computer_settings
        def _h_computer_settings(parameters, player, speak=None):
            from actions.computer_settings import computer_settings
            return computer_settings(parameters=parameters, player=player)

        self.register(ToolDefinition(
            name="computer_settings",
            description="Controls system settings: volume (mute/unmute/set), brightness, window management (minimize/maximize/close), screenshot, lock screen, shutdown, restart.",
            parameters={
                "action": {"type": "STRING", "description": "volume_up | volume_down | mute | unmute | set_volume | screenshot | lock | minimize | maximize | close_window"},
                "description": {"type": "STRING", "description": "Natural language description of the action"},
                "value": {"type": "STRING", "description": "Optional value (e.g. volume level '50')"}
            },
            required=["action"],
            is_offline_capable=True,
            handler=_h_computer_settings
        ))

        # 3. computer_control
        def _h_computer_control(parameters, player, speak=None):
            from actions.computer_control import computer_control
            return computer_control(parameters=parameters, player=player)

        self.register(ToolDefinition(
            name="computer_control",
            description="Direct input control: type text, click, double click, press hotkeys (e.g. 'ctrl+c'), scroll up/down, move mouse, create PowerPoint slides.",
            parameters={
                "action": {"type": "STRING", "description": "type | smart_type | click | hotkey | press | scroll | move | screenshot | copy | paste | focus_window | powerpoint_slide"},
                "text": {"type": "STRING", "description": "Text to type or paste"},
                "heading": {"type": "STRING", "description": "Slide heading for powerpoint_slide"},
                "target": {"type": "STRING", "description": "Target window title or application name (e.g. 'notepad', 'calculator', 'powerpoint')"},
                "title": {"type": "STRING", "description": "Window title to focus"},
                "keys": {"type": "STRING", "description": "Key combination (e.g. 'ctrl+v', 'alt+f4')"},
                "key": {"type": "STRING", "description": "Single key (e.g. 'enter', 'tab', 'esc')"},
                "direction": {"type": "STRING", "description": "up | down for scroll"},
                "amount": {"type": "INTEGER", "description": "Scroll amount (default 3)"},
                "x": {"type": "INTEGER", "description": "X coordinate"},
                "y": {"type": "INTEGER", "description": "Y coordinate"}
            },
            required=["action"],
            is_offline_capable=True,
            handler=_h_computer_control
        ))

        # 4. file_controller
        def _h_file_controller(parameters, player, speak=None):
            from actions.file_controller import file_controller
            return file_controller(parameters=parameters, player=player)

        self.register(ToolDefinition(
            name="file_controller",
            description="Manages files and directories on disk: list, create_file, create_folder, read, write, delete, move, copy, rename, find, disk_usage.",
            parameters={
                "action": {"type": "STRING", "description": "list | create_file | create_folder | read | write | delete | move | copy | rename | find | disk_usage"},
                "path": {"type": "STRING", "description": "Path or shortcut: desktop, downloads, documents, home, or full path"},
                "name": {"type": "STRING", "description": "File or folder name"},
                "content": {"type": "STRING", "description": "Content for create_file or write"},
                "destination": {"type": "STRING", "description": "Destination path for move/copy"},
                "new_name": {"type": "STRING", "description": "New name for rename"}
            },
            required=["action"],
            is_offline_capable=True,
            handler=_h_file_controller
        ))

        # 5. desktop_control
        def _h_desktop_control(parameters, player, speak=None):
            from actions.desktop import desktop_control
            return desktop_control(parameters=parameters, player=player)

        self.register(ToolDefinition(
            name="desktop_control",
            description="Controls desktop wallpaper, organization, cleaning, listing desktop files, and stats.",
            parameters={
                "action": {"type": "STRING", "description": "wallpaper | wallpaper_url | organize | clean | list | stats"},
                "path": {"type": "STRING", "description": "Local image path for wallpaper"},
                "url": {"type": "STRING", "description": "Image URL for wallpaper_url"},
                "mode": {"type": "STRING", "description": "by_type or by_date for organize"}
            },
            required=["action"],
            is_offline_capable=True,
            handler=_h_desktop_control
        ))

        # 6. reminder
        def _h_reminder(parameters, player, speak=None):
            from actions.reminder import reminder
            return reminder(parameters=parameters, player=player)

        self.register(ToolDefinition(
            name="reminder",
            description="Sets a timed reminder notification using Windows Task Scheduler.",
            parameters={
                "date": {"type": "STRING", "description": "Date in YYYY-MM-DD format"},
                "time": {"type": "STRING", "description": "Time in HH:MM format (24h)"},
                "message": {"type": "STRING", "description": "Reminder message text"}
            },
            required=["date", "time", "message"],
            is_offline_capable=True,
            handler=_h_reminder
        ))

        # 7. save_memory
        def _h_save_memory(parameters, player, speak=None):
            from memory.memory_manager import update_memory
            category = parameters.get("category", "notes")
            key = parameters.get("key", "")
            value = parameters.get("value", "")
            if key and value:
                update_memory({category: {key: {"value": value}}})
                if player and hasattr(player, "write_log"):
                    player.write_log(f"MEM: Saved {category}/{key}")
                return f"Saved to memory: {category}/{key} = {value}"
            return "Failed to save memory: missing key or value."

        self.register(ToolDefinition(
            name="save_memory",
            description="Saves a personal fact, preference, project, relationship, or note about the user to long-term memory.",
            parameters={
                "category": {"type": "STRING", "description": "identity | preferences | projects | relationships | wishes | notes"},
                "key": {"type": "STRING", "description": "Short snake_case key (e.g. favorite_color, name, city)"},
                "value": {"type": "STRING", "description": "Concise fact or value in English"}
            },
            required=["category", "key", "value"],
            is_offline_capable=True,
            handler=_h_save_memory
        ))

        # 8. shutdown_jarvis / shutdown_assistant
        def _h_shutdown_jarvis(parameters, player, speak=None):
            from config import get_assistant_name
            name = get_assistant_name()
            if player and hasattr(player, "write_log"):
                player.write_log("SYS: Shutdown requested.")
            if speak:
                speak("Shutting down. Goodbye, sir.")

            def _delayed_exit():
                time.sleep(1.2)
                os._exit(0)

            threading.Thread(target=_delayed_exit, daemon=True).start()
            return f"{name} shutdown initiated."

        self.register(ToolDefinition(
            name="shutdown_jarvis",
            description="Shuts down and exits the assistant application (SODIUM / JARVIS).",
            parameters={},
            required=[],
            is_offline_capable=True,
            handler=_h_shutdown_jarvis
        ))

        self.register(ToolDefinition(
            name="shutdown_assistant",
            description="Shuts down and exits the assistant application.",
            parameters={},
            required=[],
            is_offline_capable=True,
            handler=_h_shutdown_jarvis
        ))

        # rename_assistant
        def _h_rename_assistant(parameters, player, speak=None):
            from config import set_assistant_name, get_assistant_name
            new_name = (parameters.get("new_name") or "").strip()
            if not new_name:
                return "Please provide a valid new name for the assistant."
            set_assistant_name(new_name)
            if player and hasattr(player, "set_assistant_name"):
                player.set_assistant_name(new_name)
            if player and hasattr(player, "write_log"):
                player.write_log(f"SYS: Assistant renamed to {new_name}.")
            if speak:
                speak(f"Understood. My name has been updated to {new_name}.")
            return f"Assistant successfully renamed to {new_name}."

        self.register(ToolDefinition(
            name="rename_assistant",
            description="Renames the AI assistant (e.g. from JARVIS to SODIUM or any custom name). Use when the user asks to rename or change the assistant's name.",
            parameters={
                "new_name": {"type": "STRING", "description": "The new name for the assistant, e.g. 'SODIUM'"}
            },
            required=["new_name"],
            is_offline_capable=True,
            handler=_h_rename_assistant
        ))

        # 9. run_complex_task (Phase 6 Complex Task Agent)
        def _h_run_complex_task(parameters, player, speak=None):
            from agent.task_orchestrator import get_task_orchestrator
            task_desc = parameters.get("task_description") or parameters.get("goal") or ""
            if not task_desc:
                return "Please specify the task to perform."
            
            def _log(msg):
                if player and hasattr(player, "write_log"):
                    player.write_log(msg)
            
            orch = get_task_orchestrator()
            res = orch.run_task(task_desc, speak_cb=speak, log_cb=_log)
            return res.get("message", "Task completed.")

        self.register(ToolDefinition(
            name="run_complex_task",
            description="Executes complex multi-step goals such as creating complete PowerPoint presentations, structured research documents, and verified workflows.",
            parameters={
                "task_description": {"type": "STRING", "description": "Detailed description of the complex task or presentation to create, e.g. 'Create a 6-slide PowerPoint about the ocean'"}
            },
            required=["task_description"],
            is_offline_capable=True,
            handler=_h_run_complex_task
        ))

        # 10. create_presentation
        def _h_create_presentation(parameters, player, speak=None):
            from agent.task_orchestrator import get_task_orchestrator
            topic = parameters.get("topic", "General Topic")
            slide_count = int(parameters.get("slide_count", 6))
            style = parameters.get("style", "ocean_blue" if "ocean" in topic.lower() else "clean_professional")
            
            def _log(msg):
                if player and hasattr(player, "write_log"):
                    player.write_log(msg)
            
            prompt = f"Create a {slide_count}-slide PowerPoint presentation about {topic} with style {style}."
            orch = get_task_orchestrator()
            res = orch.run_task(prompt, speak_cb=speak, log_cb=_log)
            return res.get("message", f"Presentation about {topic} completed.")

        self.register(ToolDefinition(
            name="create_presentation",
            description="Creates a complete, professionally formatted PowerPoint presentation (.pptx) with headers, concise text, relevant visual pictures, and verification.",
            parameters={
                "topic": {"type": "STRING", "description": "The presentation topic, e.g. 'The Ocean', 'Artificial Intelligence'"},
                "slide_count": {"type": "INTEGER", "description": "Number of slides to create (default: 6)"},
                "style": {"type": "STRING", "description": "Design theme: 'ocean_blue', 'clean_professional', 'dark_modern', 'minimal_academic'"}
            },
            required=["topic"],
            is_offline_capable=True,
            handler=_h_create_presentation
        ))

        # 11. open_in_powerpoint
        def _h_open_in_powerpoint(parameters, player, speak=None):
            from actions.presentation_engine import get_presentation_manager
            file_path = parameters.get("file_path", "")
            if not file_path:
                return "Please provide the file_path to open in PowerPoint."
            mgr = get_presentation_manager()
            res = mgr.open_in_powerpoint(file_path)
            if res.get("success"):
                if speak:
                    speak("Opening presentation in PowerPoint, sir.")
                return res.get("message", "Opened in PowerPoint.")
            return f"Failed to open in PowerPoint: {res.get('error')}"

        self.register(ToolDefinition(
            name="open_in_powerpoint",
            description="Opens a generated PowerPoint presentation (.pptx) in Microsoft PowerPoint.",
            parameters={
                "file_path": {"type": "STRING", "description": "Full path to the .pptx file on disk"}
            },
            required=["file_path"],
            is_offline_capable=True,
            handler=_h_open_in_powerpoint
        ))

        # 9. screen_process
        def _h_screen_process(parameters, player, speak=None):
            from actions.screen_processor import screen_process
            threading.Thread(
                target=screen_process,
                kwargs={"parameters": parameters, "player": player},
                daemon=True
            ).start()
            return "Vision module activated for screen analysis."

        self.register(ToolDefinition(
            name="screen_process",
            description="Captures and analyzes the screen or webcam image.",
            parameters={
                "angle": {"type": "STRING", "description": "'screen' to capture display, 'camera' for webcam"},
                "text": {"type": "STRING", "description": "Question or instruction about the captured image"}
            },
            required=["text"],
            is_offline_capable=True,
            handler=_h_screen_process
        ))

        # 10. file_processor
        def _h_file_processor(parameters, player, speak=None):
            from actions.file_processor import file_processor
            if not parameters.get("file_path") and player and hasattr(player, "current_file") and player.current_file:
                parameters["file_path"] = player.current_file
            return file_processor(parameters=parameters, player=player, speak=speak)

        self.register(ToolDefinition(
            name="file_processor",
            description="Processes uploaded files: PDFs, images (OCR/resize/convert), docs, CSV/Excel, code files, audio, video.",
            parameters={
                "file_path": {"type": "STRING", "description": "Full path to the file"},
                "action": {"type": "STRING", "description": "Action by file type (e.g. summarize, ocr, extract_text, analyze, convert)"},
                "instruction": {"type": "STRING", "description": "Custom instruction for processing the file"},
                "format": {"type": "STRING", "description": "Target conversion format"}
            },
            required=[],
            is_offline_capable=True,
            handler=_h_file_processor
        ))

        # 11. code_helper
        def _h_code_helper(parameters, player, speak=None):
            from actions.code_helper import code_helper
            return code_helper(parameters=parameters, player=player, speak=speak)

        self.register(ToolDefinition(
            name="code_helper",
            description="Writes, edits, explains, runs, or builds code files.",
            parameters={
                "action": {"type": "STRING", "description": "write | edit | explain | run | build | auto"},
                "description": {"type": "STRING", "description": "What the code should do"},
                "language": {"type": "STRING", "description": "Programming language (default python)"},
                "output_path": {"type": "STRING", "description": "Where to save code"},
                "file_path": {"type": "STRING", "description": "Existing file path"}
            },
            required=["action"],
            is_offline_capable=True,
            handler=_h_code_helper
        ))

        # 12. dev_agent
        def _h_dev_agent(parameters, player, speak=None):
            from actions.dev_agent import dev_agent
            return dev_agent(parameters=parameters, player=player, speak=speak)

        self.register(ToolDefinition(
            name="dev_agent",
            description="Builds complete multi-file software projects from scratch.",
            parameters={
                "description": {"type": "STRING", "description": "Project specification"},
                "language": {"type": "STRING", "description": "Programming language"},
                "project_name": {"type": "STRING", "description": "Project folder name"}
            },
            required=["description"],
            is_offline_capable=True,
            handler=_h_dev_agent
        ))

        # 13. agent_task
        def _h_agent_task(parameters, player, speak=None):
            from agent.task_queue import get_queue, TaskPriority
            priority_map = {"low": TaskPriority.LOW, "normal": TaskPriority.NORMAL, "high": TaskPriority.HIGH}
            priority = priority_map.get(parameters.get("priority", "normal").lower(), TaskPriority.NORMAL)
            task_id = get_queue().submit(goal=parameters.get("goal", ""), priority=priority, speak=speak)
            return f"Multi-step task queued with ID: {task_id}"

        self.register(ToolDefinition(
            name="agent_task",
            description="Executes complex multi-step automated tasks requiring planning across multiple steps.",
            parameters={
                "goal": {"type": "STRING", "description": "Detailed goal description"},
                "priority": {"type": "STRING", "description": "low | normal | high"}
            },
            required=["goal"],
            is_offline_capable=True,
            handler=_h_agent_task
        ))

        # 14. web_search (online)
        def _h_web_search(parameters, player, speak=None):
            from actions.web_search import web_search
            return web_search(parameters=parameters, player=player)

        self.register(ToolDefinition(
            name="web_search",
            description="Searches the web for information, current events, facts, or comparisons (requires internet).",
            parameters={
                "query": {"type": "STRING", "description": "Search query"},
                "mode": {"type": "STRING", "description": "search | compare"}
            },
            required=["query"],
            is_offline_capable=False,
            handler=_h_web_search
        ))

        # 15. weather_report (online)
        def _h_weather_report(parameters, player, speak=None):
            from actions.weather_report import weather_action
            return weather_action(parameters=parameters, player=player)

        self.register(ToolDefinition(
            name="weather_report",
            description="Fetches the current weather report and forecast for a specified city (requires internet).",
            parameters={
                "city": {"type": "STRING", "description": "City name (e.g. 'London', 'New York', 'Istanbul')"}
            },
            required=["city"],
            is_offline_capable=False,
            handler=_h_weather_report
        ))

        # 16. browser_control
        def _h_browser_control(parameters, player, speak=None):
            from actions.browser_control import browser_control
            return browser_control(parameters=parameters, player=player)

        self.register(ToolDefinition(
            name="browser_control",
            description="Controls web browser: go_to URL, search, click elements, type text, scroll, fill forms, get page text.",
            parameters={
                "action": {"type": "STRING", "description": "go_to | search | click | type | scroll | fill_form | get_text | close"},
                "url": {"type": "STRING", "description": "URL to navigate to"},
                "query": {"type": "STRING", "description": "Search query"},
                "text": {"type": "STRING", "description": "Text to type or click"}
            },
            required=["action"],
            is_offline_capable=False,
            handler=_h_browser_control
        ))

        # 17. youtube_video (online)
        def _h_youtube_video(parameters, player, speak=None):
            from actions.youtube_video import youtube_video
            return youtube_video(parameters=parameters, player=player, speak=speak)

        self.register(ToolDefinition(
            name="youtube_video",
            description="Controls YouTube: play videos, summarize video content, get video info, or trending videos (requires internet).",
            parameters={
                "action": {"type": "STRING", "description": "play | summarize | get_info | trending"},
                "query": {"type": "STRING", "description": "Search query to play"},
                "url": {"type": "STRING", "description": "Video URL"}
            },
            required=[],
            is_offline_capable=False,
            handler=_h_youtube_video
        ))

        # 18. flight_finder (online)
        def _h_flight_finder(parameters, player, speak=None):
            from actions.flight_finder import flight_finder
            return flight_finder(parameters=parameters, player=player, speak=speak)

        self.register(ToolDefinition(
            name="flight_finder",
            description="Searches Google Flights for flight options, prices, and schedules (requires internet).",
            parameters={
                "origin": {"type": "STRING", "description": "Departure city or airport code"},
                "destination": {"type": "STRING", "description": "Arrival city or airport code"},
                "date": {"type": "STRING", "description": "Departure date"}
            },
            required=["origin", "destination", "date"],
            is_offline_capable=False,
            handler=_h_flight_finder
        ))

        # 19. send_message
        def _h_send_message(parameters, player, speak=None):
            from actions.send_message import send_message
            return send_message(parameters=parameters, player=player)

        self.register(ToolDefinition(
            name="send_message",
            description="Sends a text message via WhatsApp, Telegram, or other messaging platform.",
            parameters={
                "receiver": {"type": "STRING", "description": "Recipient contact name"},
                "message_text": {"type": "STRING", "description": "The message to send"},
                "platform": {"type": "STRING", "description": "WhatsApp | Telegram"}
            },
            required=["receiver", "message_text", "platform"],
            is_offline_capable=False,
            handler=_h_send_message
        ))

        # 20. game_updater
        def _h_game_updater(parameters, player, speak=None):
            from actions.game_updater import game_updater
            return game_updater(parameters=parameters, player=player, speak=speak)

        self.register(ToolDefinition(
            name="game_updater",
            description="Manages Steam and Epic Games: update, install, list installed games, check download status, schedule updates.",
            parameters={
                "action": {"type": "STRING", "description": "update | install | list | download_status | schedule"},
                "platform": {"type": "STRING", "description": "steam | epic | both"},
                "game_name": {"type": "STRING", "description": "Game name"}
            },
            required=[],
            is_offline_capable=True,
            handler=_h_game_updater
        ))


# Global default registry instance
_default_registry = ToolRegistry()


def get_tool_registry() -> ToolRegistry:
    """Returns the global default ToolRegistry instance."""
    return _default_registry
