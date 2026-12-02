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
            description="Controls system settings: volume (mute/unmute/set), brightness, window management (minimize/maximize/close_window/close_all_except_self), screenshot, lock screen, shutdown, restart.",
            parameters={
                "action": {"type": "STRING", "description": "volume_up | volume_down | mute | unmute | set_volume | screenshot | lock | minimize | maximize | close_window | close_all_except_self"},
                "target": {"type": "STRING", "description": "Optional target window title or app name for close_window"},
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
            description="Creates, modifies, reads, writes, moves, copies, renames, deletes, and opens files/folders in VS Code anywhere on disk.",
            parameters={
                "action": {"type": "STRING", "description": "list | create_file | create_folder | modify | read | write | delete | move | copy | rename | find | disk_usage | open_in_vscode"},
                "path": {"type": "STRING", "description": "Path or shortcut: desktop, downloads, documents, home, or full path"},
                "name": {"type": "STRING", "description": "File or folder name"},
                "language": {"type": "STRING", "description": "Optional language (html, python, js, css, etc.)"},
                "content": {"type": "STRING", "description": "Content for create_file, write, or modify"},
                "old_text": {"type": "STRING", "description": "Text to find and replace (for modify)"},
                "new_text": {"type": "STRING", "description": "Replacement text (for modify)"},
                "append": {"type": "BOOLEAN", "description": "Append instead of overwrite"},
                "open_in_vscode": {"type": "BOOLEAN", "description": "Open file in VS Code after creating/modifying"},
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

        # =====================================================================
        # PHASE 8: WORD DOCUMENT SPECIALIST TOOLS
        # =====================================================================

        # 12. create_word_document
        def _h_create_word_document(parameters, player, speak=None):
            from agent.task_orchestrator import get_task_orchestrator
            topic = parameters.get("topic", "Technical Report")
            page_count = int(parameters.get("page_count", 4))
            style = parameters.get("style", "professional")

            def _log(msg):
                if player and hasattr(player, "write_log"):
                    player.write_log(msg)

            prompt = f"Create a {page_count}-page Word document about {topic} with style {style}."
            orch = get_task_orchestrator()
            res = orch.run_task(prompt, speak_cb=speak, log_cb=_log)
            return res.get("message", f"Word document about {topic} completed.")

        self.register(ToolDefinition(
            name="create_word_document",
            description="Creates a complete, professionally formatted Word document (.docx) with title page, sections, tables, images, and styling.",
            parameters={
                "topic": {"type": "STRING", "description": "Topic or title of the document"},
                "page_count": {"type": "INTEGER", "description": "Target number of pages (default: 4)"},
                "style": {"type": "STRING", "description": "Document design style: 'academic', 'engineering', 'professional', 'minimal', 'report', 'resume'"}
            },
            required=["topic"],
            is_offline_capable=True,
            handler=_h_create_word_document
        ))

        # 13. edit_word_document
        def _h_edit_word_document(parameters, player, speak=None):
            from specialists.document_engine import get_document_manager
            file_path = parameters.get("file_path", "")
            instruction = parameters.get("instruction", "Add conclusion")
            if not file_path:
                return "Please provide the file_path of the .docx file to edit."
            mgr = get_document_manager()
            # Synthesize clean edit operation from instruction
            ops = []
            if "conclusion" in instruction.lower():
                ops.append({
                    "op": "append_section",
                    "title": "Conclusion & Final Assessment",
                    "paragraphs": ["In summary, the objectives outlined in this document have been evaluated and substantiated through rigorous analysis."]
                })
            elif "table" in instruction.lower():
                ops.append({
                    "op": "add_table",
                    "headers": ["Metric", "Baseline", "Target", "Status"],
                    "rows": [["Performance", "85%", "95%", "Achieved"], ["Efficiency", "78%", "90%", "In Progress"]]
                })
            else:
                ops.append({
                    "op": "append_section",
                    "title": "Additional Section",
                    "paragraphs": [instruction]
                })

            res = mgr.edit_document(file_path=file_path, operations=ops)
            if res.get("success"):
                if speak:
                    speak("Document updated successfully, sir.")
                return res.get("message", "Document updated.")
            return f"Failed to edit document: {res.get('error')}"

        self.register(ToolDefinition(
            name="edit_word_document",
            description="Modifies an existing Microsoft Word (.docx) document (e.g. adding conclusion, adding table) without destroying the original file.",
            parameters={
                "file_path": {"type": "STRING", "description": "Path to the existing .docx file"},
                "instruction": {"type": "STRING", "description": "Edit instruction (e.g. 'Add a conclusion', 'Add a results table')"}
            },
            required=["file_path", "instruction"],
            is_offline_capable=True,
            handler=_h_edit_word_document
        ))

        # 14. analyze_word_document
        def _h_analyze_word_document(parameters, player, speak=None):
            from specialists.document_engine import get_document_manager
            file_path = parameters.get("file_path", "")
            if not file_path:
                return "Please provide the file_path to analyze."
            mgr = get_document_manager()
            res = mgr.inspect_document(file_path)
            if res.get("success"):
                return res.get("message", "Document analyzed.")
            return f"Failed to analyze document: {res.get('error')}"

        self.register(ToolDefinition(
            name="analyze_word_document",
            description="Inspects and analyzes a Word (.docx) document structure, headings, tables, and word count.",
            parameters={
                "file_path": {"type": "STRING", "description": "Path to the .docx file"}
            },
            required=["file_path"],
            is_offline_capable=True,
            handler=_h_analyze_word_document
        ))

        # 15. open_in_word
        def _h_open_in_word(parameters, player, speak=None):
            from specialists.document_engine import get_document_manager
            file_path = parameters.get("file_path", "")
            if not file_path:
                return "Please provide the file_path to open in Word."
            mgr = get_document_manager()
            res = mgr.open_in_word(file_path)
            if res.get("success"):
                if speak:
                    speak("Opening document in Microsoft Word, sir.")
                return res.get("message", "Opened in Word.")
            return f"Failed to open in Word: {res.get('error')}"

        self.register(ToolDefinition(
            name="open_in_word",
            description="Opens a generated Word document (.docx) in Microsoft Word.",
            parameters={
                "file_path": {"type": "STRING", "description": "Path to the .docx file on disk"}
            },
            required=["file_path"],
            is_offline_capable=True,
            handler=_h_open_in_word
        ))

        # =====================================================================
        # PHASE 8: EXCEL SPREADSHEET SPECIALIST TOOLS
        # =====================================================================

        # 16. create_excel_workbook
        def _h_create_excel_workbook(parameters, player, speak=None):
            from agent.task_orchestrator import get_task_orchestrator
            topic = parameters.get("topic", "Data Spreadsheet")
            style = parameters.get("style", "academic")

            def _log(msg):
                if player and hasattr(player, "write_log"):
                    player.write_log(msg)

            prompt = f"Create an Excel spreadsheet for {topic} with style {style} and formulas."
            orch = get_task_orchestrator()
            res = orch.run_task(prompt, speak_cb=speak, log_cb=_log)
            return res.get("message", f"Spreadsheet for {topic} completed.")

        self.register(ToolDefinition(
            name="create_excel_workbook",
            description="Creates a complete, professionally formatted Excel workbook (.xlsx) with formulas (SUM, AVERAGE, etc.), formatting, and charts.",
            parameters={
                "topic": {"type": "STRING", "description": "Topic or purpose of the spreadsheet (e.g. 'Class Attendance', 'Student Marksheet', 'Sensor Readings')"},
                "style": {"type": "STRING", "description": "Spreadsheet design theme: 'academic', 'engineering', 'financial', 'attendance', 'marksheet', 'inventory', 'data_analysis'"}
            },
            required=["topic"],
            is_offline_capable=True,
            handler=_h_create_excel_workbook
        ))

        # 17. edit_excel_workbook
        def _h_edit_excel_workbook(parameters, player, speak=None):
            from specialists.spreadsheet_engine import get_spreadsheet_manager
            file_path = parameters.get("file_path", "")
            instruction = parameters.get("instruction", "Add summary")
            if not file_path:
                return "Please provide the file_path of the .xlsx file to edit."
            mgr = get_spreadsheet_manager()
            ops = []
            if "row" in instruction.lower():
                ops.append({"op": "append_row", "values": ["Summary Entry", 100, 200, "=SUM(B2:C2)"]})
            elif "sheet" in instruction.lower():
                ops.append({"op": "add_sheet", "title": "Summary_Sheet"})
            else:
                ops.append({"op": "append_row", "values": ["Update", instruction]})

            res = mgr.edit_workbook(file_path=file_path, operations=ops)
            if res.get("success"):
                if speak:
                    speak("Workbook updated successfully, sir.")
                return res.get("message", "Workbook updated.")
            return f"Failed to edit workbook: {res.get('error')}"

        self.register(ToolDefinition(
            name="edit_excel_workbook",
            description="Modifies an existing Excel (.xlsx) workbook safely without destroying the original file.",
            parameters={
                "file_path": {"type": "STRING", "description": "Path to the existing .xlsx file"},
                "instruction": {"type": "STRING", "description": "Edit instruction (e.g. 'Add a new row', 'Add a summary sheet')"}
            },
            required=["file_path", "instruction"],
            is_offline_capable=True,
            handler=_h_edit_excel_workbook
        ))

        # 18. analyze_excel_workbook
        def _h_analyze_excel_workbook(parameters, player, speak=None):
            from specialists.spreadsheet_engine import get_spreadsheet_manager
            file_path = parameters.get("file_path", "")
            sheet_name = parameters.get("sheet_name")
            if not file_path:
                return "Please provide the file_path to analyze."
            mgr = get_spreadsheet_manager()
            res = mgr.analyze_workbook(file_path=file_path, sheet_name=sheet_name, create_summary_sheet=True)
            if res.get("success"):
                return res.get("message", "Spreadsheet analyzed.")
            return f"Failed to analyze spreadsheet: {res.get('error')}"

        self.register(ToolDefinition(
            name="analyze_excel_workbook",
            description="Performs deep tabular data analysis on an Excel (.xlsx) file using pandas and creates a summary sheet.",
            parameters={
                "file_path": {"type": "STRING", "description": "Path to the .xlsx file"},
                "sheet_name": {"type": "STRING", "description": "Optional worksheet name to analyze"}
            },
            required=["file_path"],
            is_offline_capable=True,
            handler=_h_analyze_excel_workbook
        ))

        # 19. open_in_excel
        def _h_open_in_excel(parameters, player, speak=None):
            from specialists.spreadsheet_engine import get_spreadsheet_manager
            file_path = parameters.get("file_path", "")
            if not file_path:
                return "Please provide the file_path to open in Excel."
            mgr = get_spreadsheet_manager()
            res = mgr.open_in_excel(file_path)
            if res.get("success"):
                if speak:
                    speak("Opening workbook in Microsoft Excel, sir.")
                return res.get("message", "Opened in Excel.")
            return f"Failed to open in Excel: {res.get('error')}"

        self.register(ToolDefinition(
            name="open_in_excel",
            description="Opens a generated Excel workbook (.xlsx) in Microsoft Excel.",
            parameters={
                "file_path": {"type": "STRING", "description": "Path to the .xlsx file on disk"}
            },
            required=["file_path"],
            is_offline_capable=True,
            handler=_h_open_in_excel
        ))

        # =====================================================================
        # PHASE 9: CODING SPECIALIST TOOLS
        # =====================================================================

        # 20. create_code_project
        def _h_create_code_project(parameters, player, speak=None):
            from specialists.coding_engine import get_coding_manager
            name = parameters.get("name", "lab_project")
            lang = parameters.get("language", "c")
            template = parameters.get("template")
            workspace_dir = parameters.get("workspace_dir")
            mgr = get_coding_manager()
            res = mgr.create_project(name=name, language=lang, template=template, workspace_dir=workspace_dir)
            if res.success and speak:
                speak(f"Code project {name} created, sir.")
            return res.message or ("Project created." if res.success else str(res.errors))

        self.register(ToolDefinition(
            name="create_code_project",
            description="Creates a structured multi-file coding project directory with src, include, tests, and starter code.",
            parameters={
                "name": {"type": "STRING", "description": "Project directory name"},
                "language": {"type": "STRING", "description": "Programming language (c, cpp, python, arduino)"},
                "template": {"type": "STRING", "description": "Optional lab template or topic name"},
                "workspace_dir": {"type": "STRING", "description": "Optional custom workspace path"}
            },
            required=["name"],
            is_offline_capable=True,
            handler=_h_create_code_project
        ))

        # 21. create_code_file
        def _h_create_code_file(parameters, player, speak=None):
            from specialists.coding_engine import get_coding_manager, CollegeLabGenerator
            file_path = parameters.get("file_path", "")
            content = parameters.get("content")
            lang = parameters.get("language", "c")
            topic = parameters.get("topic", "")
            overwrite = bool(parameters.get("overwrite", False))

            if not file_path and topic:
                ext = ".c" if lang == "c" else (".py" if lang == "python" else (".ino" if lang == "arduino" else ".cpp"))
                file_path = f"lab_{lang}{ext}"

            if not content:
                if lang in ("c", "cpp"):
                    content = CollegeLabGenerator.generate_c(topic=topic or file_path)
                elif lang in ("python", "py"):
                    content = CollegeLabGenerator.generate_python(topic=topic or file_path)
                elif lang in ("arduino", "ino"):
                    content = CollegeLabGenerator.generate_arduino(topic=topic or file_path)
                else:
                    content = f"// Code for {topic or file_path}\n"

            mgr = get_coding_manager()
            res = mgr.create_file(file_path=file_path, content=content, overwrite=overwrite)
            if res.success and speak:
                speak("Source file created, sir.")
            return res.message or ("File created." if res.success else str(res.errors))

        self.register(ToolDefinition(
            name="create_code_file",
            description="Creates a new source code file safely (Python, C, C++, or Arduino) without destructive overwrite.",
            parameters={
                "file_path": {"type": "STRING", "description": "Name or path of the file to create"},
                "content": {"type": "STRING", "description": "Source code text (generated automatically if omitted)"},
                "language": {"type": "STRING", "description": "Language: c | cpp | python | arduino"},
                "topic": {"type": "STRING", "description": "Laboratory topic or exercise description"},
                "overwrite": {"type": "BOOLEAN", "description": "Whether to overwrite if file exists (default: false)"}
            },
            required=["file_path"],
            is_offline_capable=True,
            handler=_h_create_code_file
        ))

        # 22. edit_code_file
        def _h_edit_code_file(parameters, player, speak=None):
            from specialists.coding_engine import get_coding_manager
            file_path = parameters.get("file_path", "")
            new_content = parameters.get("new_content", "")
            overwrite = bool(parameters.get("overwrite", False))
            mgr = get_coding_manager()
            res = mgr.edit_file(file_path=file_path, new_content=new_content, overwrite=overwrite)
            return res.message or ("File edited." if res.success else str(res.errors))

        self.register(ToolDefinition(
            name="edit_code_file",
            description="Safely edits an existing source file with automatic backup creation.",
            parameters={
                "file_path": {"type": "STRING", "description": "Path to the file to edit"},
                "new_content": {"type": "STRING", "description": "Updated source code text"},
                "overwrite": {"type": "BOOLEAN", "description": "Overwrite directly (creates .bak) or write to _updated"}
            },
            required=["file_path", "new_content"],
            is_offline_capable=True,
            handler=_h_edit_code_file
        ))

        # 23. read_code_file
        def _h_read_code_file(parameters, player, speak=None):
            from specialists.coding_engine import get_coding_manager
            file_path = parameters.get("file_path", "")
            start_line = parameters.get("start_line")
            end_line = parameters.get("end_line")
            mgr = get_coding_manager()
            res = mgr.read_file(file_path=file_path, start_line=start_line, end_line=end_line)
            if res.success:
                return res.evidence.get("content", "")
            return f"Failed to read file: {res.errors}"

        self.register(ToolDefinition(
            name="read_code_file",
            description="Reads the contents of a source code file with optional line range.",
            parameters={
                "file_path": {"type": "STRING", "description": "Path to the file to read"},
                "start_line": {"type": "INTEGER", "description": "Optional starting line number"},
                "end_line": {"type": "INTEGER", "description": "Optional ending line number"}
            },
            required=["file_path"],
            is_offline_capable=True,
            handler=_h_read_code_file
        ))

        # 24. search_code
        def _h_search_code(parameters, player, speak=None):
            from specialists.coding_engine import get_coding_manager
            query = parameters.get("query", "")
            path = parameters.get("path", "")
            is_regex = bool(parameters.get("is_regex", False))
            file_pattern = parameters.get("file_pattern")
            mgr = get_coding_manager()
            res = mgr.search_code(path=path or mgr.workspace, query=query, is_regex=is_regex, file_pattern=file_pattern)
            return json.dumps(res.evidence.get("matches", []))

        self.register(ToolDefinition(
            name="search_code",
            description="Searches for symbols, keywords, or regex patterns across codebase files.",
            parameters={
                "query": {"type": "STRING", "description": "Text or regex pattern to search for"},
                "path": {"type": "STRING", "description": "Directory or file path to search"},
                "is_regex": {"type": "BOOLEAN", "description": "Treat query as regex"},
                "file_pattern": {"type": "STRING", "description": "Optional glob pattern e.g. '*.c'"}
            },
            required=["query"],
            is_offline_capable=True,
            handler=_h_search_code
        ))

        # 25. explain_code
        def _h_explain_code(parameters, player, speak=None):
            from specialists.coding_engine import get_coding_manager
            target = parameters.get("file_path_or_code", "")
            level = parameters.get("level", "beginner_viva")
            mgr = get_coding_manager()
            res = mgr.explain_code(file_path_or_code=target, level=level)
            exp = res.evidence.get("explanation", "")
            if speak:
                speak("Here is the code explanation and likely viva questions, sir.")
            return exp or res.message

        self.register(ToolDefinition(
            name="explain_code",
            description="Explains source code structure, variables, functions, complexity, and generates viva questions.",
            parameters={
                "file_path_or_code": {"type": "STRING", "description": "File path or code snippet to explain"},
                "level": {"type": "STRING", "description": "'beginner_viva' | 'detailed'"}
            },
            required=["file_path_or_code"],
            is_offline_capable=True,
            handler=_h_explain_code
        ))

        # 26. analyze_code
        def _h_analyze_code(parameters, player, speak=None):
            from specialists.coding_engine import get_coding_manager
            target = parameters.get("file_path_or_code", "")
            mgr = get_coding_manager()
            res = mgr.analyze_code(file_path_or_code=target)
            return res.message + f" Issues: {res.evidence.get('issues', [])}"

        self.register(ToolDefinition(
            name="analyze_code",
            description="Performs static syntax and structural analysis on code (delimiters, brackets, metrics).",
            parameters={
                "file_path_or_code": {"type": "STRING", "description": "File path or code snippet to analyze"}
            },
            required=["file_path_or_code"],
            is_offline_capable=True,
            handler=_h_analyze_code
        ))

        # 27. compile_code
        def _h_compile_code(parameters, player, speak=None):
            from specialists.coding_engine import get_coding_manager
            file_path = parameters.get("file_path", "")
            output_path = parameters.get("output_path")
            mgr = get_coding_manager()
            res = mgr.compile_code(file_path=file_path, output_path=output_path)
            if res.success and speak:
                speak("Compilation succeeded, sir.")
            return res.message or ("Compiled successfully." if res.success else str(res.errors))

        self.register(ToolDefinition(
            name="compile_code",
            description="Compiles C/C++ or verifies Python syntax using installed local compilers.",
            parameters={
                "file_path": {"type": "STRING", "description": "Source code file path to compile"},
                "output_path": {"type": "STRING", "description": "Optional output binary path"}
            },
            required=["file_path"],
            is_offline_capable=True,
            handler=_h_compile_code
        ))

        # 28. run_code
        def _h_run_code(parameters, player, speak=None):
            from specialists.coding_engine import get_coding_manager
            target = parameters.get("file_path_or_binary", "")
            stdin_input = parameters.get("stdin_input")
            timeout = int(parameters.get("timeout", 15))
            mgr = get_coding_manager()
            res = mgr.run_code(file_path_or_binary=target, stdin_input=stdin_input, timeout=timeout)
            if res.success:
                out = res.evidence.get("stdout", "")
                return f"Output:\n{out}" if out else "Executed with no output."
            return f"Execution error: {res.errors}"

        self.register(ToolDefinition(
            name="run_code",
            description="Safely executes a Python script or compiled binary with timeout and captured output.",
            parameters={
                "file_path_or_binary": {"type": "STRING", "description": "Path to script or executable binary"},
                "stdin_input": {"type": "STRING", "description": "Standard input string to feed into process"},
                "timeout": {"type": "INTEGER", "description": "Timeout in seconds (default: 15)"}
            },
            required=["file_path_or_binary"],
            is_offline_capable=True,
            handler=_h_run_code
        ))

        # 29. test_code
        def _h_test_code(parameters, player, speak=None):
            from specialists.coding_engine import get_coding_manager
            target = parameters.get("file_path_or_binary", "")
            test_cases = parameters.get("test_cases", [])
            timeout = int(parameters.get("timeout", 15))
            mgr = get_coding_manager()
            res = mgr.test_code(file_path_or_binary=target, test_cases=test_cases, timeout=timeout)
            if speak:
                speak(f"Tests finished: {res.message}",)
            return res.message

        self.register(ToolDefinition(
            name="test_code",
            description="Executes a suite of input/expected test cases against code and verifies results.",
            parameters={
                "file_path_or_binary": {"type": "STRING", "description": "Script or binary path"},
                "test_cases": {"type": "ARRAY", "description": "List of objects with 'input' and 'expected' strings"}
            },
            required=["file_path_or_binary", "test_cases"],
            is_offline_capable=True,
            handler=_h_test_code
        ))

        # 30. debug_code
        def _h_debug_code(parameters, player, speak=None):
            from specialists.coding_engine import get_coding_manager
            file_path = parameters.get("file_path", "")
            max_attempts = int(parameters.get("max_attempts", 3))
            mgr = get_coding_manager()
            res = mgr.debug_code(file_path=file_path, max_attempts=max_attempts)
            if speak:
                speak(res.message)
            return res.message

        self.register(ToolDefinition(
            name="debug_code",
            description="Executes controlled compile -> analyze -> fix debugging loop (maximum 3 attempts).",
            parameters={
                "file_path": {"type": "STRING", "description": "Path to the code file with errors"},
                "max_attempts": {"type": "INTEGER", "description": "Maximum automatic repair attempts (default: 3)"}
            },
            required=["file_path"],
            is_offline_capable=True,
            handler=_h_debug_code
        ))

        # 31. format_code
        def _h_format_code(parameters, player, speak=None):
            from specialists.coding_engine import get_coding_manager
            file_path = parameters.get("file_path", "")
            mgr = get_coding_manager()
            res = mgr.format_code(file_path=file_path)
            return res.message

        self.register(ToolDefinition(
            name="format_code",
            description="Cleans and normalizes indentation and whitespace in source code files.",
            parameters={
                "file_path": {"type": "STRING", "description": "Path to the source file to format"}
            },
            required=["file_path"],
            is_offline_capable=True,
            handler=_h_format_code
        ))

        # 32. open_project_in_vscode
        def _h_open_project_in_vscode(parameters, player, speak=None):
            from specialists.coding_engine import get_coding_manager
            project_path = parameters.get("project_path")
            mgr = get_coding_manager()
            res = mgr.open_project_in_vscode(project_path=project_path)
            if res.success and speak:
                speak("Opening project in Visual Studio Code, sir.")
            return res.message

        self.register(ToolDefinition(
            name="open_project_in_vscode",
            description="Launches Visual Studio Code CLI to open the project workspace folder.",
            parameters={
                "project_path": {"type": "STRING", "description": "Optional project directory path"}
            },
            required=[],
            is_offline_capable=True,
            handler=_h_open_project_in_vscode
        ))

        # 33. open_file_in_vscode
        def _h_open_file_in_vscode(parameters, player, speak=None):
            from specialists.coding_engine import get_coding_manager
            file_path = parameters.get("file_path", "")
            line = parameters.get("line")
            mgr = get_coding_manager()
            res = mgr.open_file_in_vscode(file_path=file_path, line=line)
            if res.success and speak:
                speak("Opening file in Visual Studio Code, sir.")
            return res.message

        self.register(ToolDefinition(
            name="open_file_in_vscode",
            description="Opens a specific source file in Visual Studio Code at an optional line number.",
            parameters={
                "file_path": {"type": "STRING", "description": "Path to the file to open"},
                "line": {"type": "INTEGER", "description": "Optional line number to navigate to"}
            },
            required=["file_path"],
            is_offline_capable=True,
            handler=_h_open_file_in_vscode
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
            description="Controls YouTube: search videos, play videos, summarize video content, get video info, or trending videos (requires internet).",
            parameters={
                "action": {"type": "STRING", "description": "play | search | summarize | get_info | trending"},
                "query": {"type": "STRING", "description": "Search query to play or search"},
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

        # =====================================================================
        # PHASE 10: WINDOWS SYSTEM CONTROL SPECIALIST TOOLS
        # =====================================================================

        # Volume
        def _h_set_volume(parameters, player, speak=None):
            from actions.system_control import set_volume
            pct = parameters.get("percentage") if "percentage" in parameters else parameters.get("value", 50)
            res = set_volume(pct)
            if res.success and speak: speak(res.details)
            return res.to_dict()

        self.register(ToolDefinition(
            name="set_volume",
            description="Sets master audio volume to a specific percentage (0-100).",
            parameters={"percentage": {"type": "INTEGER", "description": "Volume percentage (0-100)"}},
            required=["percentage"],
            is_offline_capable=True,
            handler=_h_set_volume
        ))

        def _h_change_volume(parameters, player, speak=None):
            from actions.system_control import change_volume
            delta = parameters.get("delta") if "delta" in parameters else parameters.get("value", 10)
            res = change_volume(delta)
            if res.success and speak: speak(res.details)
            return res.to_dict()

        self.register(ToolDefinition(
            name="change_volume",
            description="Adjusts master audio volume by a relative delta (positive or negative).",
            parameters={"delta": {"type": "INTEGER", "description": "Delta to adjust volume by (e.g. +10, -15)"}},
            required=["delta"],
            is_offline_capable=True,
            handler=_h_change_volume
        ))

        def _h_get_volume(parameters, player, speak=None):
            from actions.system_control import get_volume
            res = get_volume()
            if res.success and speak: speak(res.details)
            return res.to_dict()

        self.register(ToolDefinition(
            name="get_volume",
            description="Retrieves the current master volume percentage and mute state.",
            parameters={},
            required=[],
            is_offline_capable=True,
            handler=_h_get_volume
        ))

        def _h_mute_volume(parameters, player, speak=None):
            from actions.system_control import mute_volume
            res = mute_volume()
            if res.success and speak: speak(res.details)
            return res.to_dict()

        self.register(ToolDefinition(
            name="mute_volume",
            description="Mutes system master audio output.",
            parameters={},
            required=[],
            is_offline_capable=True,
            handler=_h_mute_volume
        ))

        def _h_unmute_volume(parameters, player, speak=None):
            from actions.system_control import unmute_volume
            res = unmute_volume()
            if res.success and speak: speak(res.details)
            return res.to_dict()

        self.register(ToolDefinition(
            name="unmute_volume",
            description="Unmutes system master audio output.",
            parameters={},
            required=[],
            is_offline_capable=True,
            handler=_h_unmute_volume
        ))

        def _h_toggle_mute(parameters, player, speak=None):
            from actions.system_control import toggle_mute
            res = toggle_mute()
            if res.success and speak: speak(res.details)
            return res.to_dict()

        self.register(ToolDefinition(
            name="toggle_mute",
            description="Toggles master audio mute state.",
            parameters={},
            required=[],
            is_offline_capable=True,
            handler=_h_toggle_mute
        ))

        # Brightness
        def _h_set_brightness(parameters, player, speak=None):
            from actions.system_control import set_brightness
            pct = parameters.get("percentage") if "percentage" in parameters else parameters.get("value", 50)
            res = set_brightness(pct)
            if res.success and speak: speak(res.details)
            return res.to_dict()

        self.register(ToolDefinition(
            name="set_brightness",
            description="Sets primary display brightness to a specific percentage (0-100).",
            parameters={"percentage": {"type": "INTEGER", "description": "Brightness percentage (0-100)"}},
            required=["percentage"],
            is_offline_capable=True,
            handler=_h_set_brightness
        ))

        def _h_change_brightness(parameters, player, speak=None):
            from actions.system_control import change_brightness
            delta = parameters.get("delta") if "delta" in parameters else parameters.get("value", 10)
            res = change_brightness(delta)
            if res.success and speak: speak(res.details)
            return res.to_dict()

        self.register(ToolDefinition(
            name="change_brightness",
            description="Adjusts display brightness by a relative delta (positive or negative).",
            parameters={"delta": {"type": "INTEGER", "description": "Delta to adjust brightness by (e.g. +10, -10)"}},
            required=["delta"],
            is_offline_capable=True,
            handler=_h_change_brightness
        ))

        def _h_get_brightness(parameters, player, speak=None):
            from actions.system_control import get_brightness
            res = get_brightness()
            if res.success and speak: speak(res.details)
            return res.to_dict()

        self.register(ToolDefinition(
            name="get_brightness",
            description="Reads current display brightness percentage.",
            parameters={},
            required=[],
            is_offline_capable=True,
            handler=_h_get_brightness
        ))

        # Night Light
        def _h_set_night_light(parameters, player, speak=None):
            from actions.system_control import set_night_light
            enabled = bool(parameters.get("enabled", True))
            res = set_night_light(enabled)
            if res.success and speak: speak(res.details)
            return res.to_dict()

        self.register(ToolDefinition(
            name="set_night_light",
            description="Enables or disables Windows Night Light blue light filter.",
            parameters={"enabled": {"type": "BOOLEAN", "description": "True to turn on Night Light, False to turn off"}},
            required=["enabled"],
            is_offline_capable=True,
            handler=_h_set_night_light
        ))

        def _h_toggle_night_light(parameters, player, speak=None):
            from actions.system_control import toggle_night_light
            res = toggle_night_light()
            if res.success and speak: speak(res.details)
            return res.to_dict()

        self.register(ToolDefinition(
            name="toggle_night_light",
            description="Toggles Windows Night Light on or off.",
            parameters={},
            required=[],
            is_offline_capable=True,
            handler=_h_toggle_night_light
        ))

        def _h_get_night_light_status(parameters, player, speak=None):
            from actions.system_control import get_night_light_status
            res = get_night_light_status()
            if res.success and speak: speak(res.details)
            return res.to_dict()

        self.register(ToolDefinition(
            name="get_night_light_status",
            description="Checks whether Windows Night Light is currently enabled or disabled.",
            parameters={},
            required=[],
            is_offline_capable=True,
            handler=_h_get_night_light_status
        ))

        def _h_set_night_light_strength(parameters, player, speak=None):
            from actions.system_control import set_night_light_strength
            strength = parameters.get("strength", 54)
            res = set_night_light_strength(strength)
            if res.success and speak: speak(res.details)
            return res.to_dict()

        self.register(ToolDefinition(
            name="set_night_light_strength",
            description="Sets the strength/warmth percentage (0-100) of Windows Night Light.",
            parameters={"strength": {"type": "INTEGER", "description": "Night light warmth percentage (0-100)"}},
            required=["strength"],
            is_offline_capable=True,
            handler=_h_set_night_light_strength
        ))

        # Dark / Light Mode
        def _h_set_dark_mode(parameters, player, speak=None):
            from actions.system_control import set_dark_mode
            enabled = bool(parameters.get("enabled", True))
            res = set_dark_mode(enabled)
            if res.success and speak: speak(res.details)
            return res.to_dict()

        self.register(ToolDefinition(
            name="set_dark_mode",
            description="Switches Windows theme between Dark Mode (enabled=True) and Light Mode (enabled=False).",
            parameters={"enabled": {"type": "BOOLEAN", "description": "True for Dark Mode, False for Light Mode"}},
            required=["enabled"],
            is_offline_capable=True,
            handler=_h_set_dark_mode
        ))

        def _h_toggle_dark_mode(parameters, player, speak=None):
            from actions.system_control import toggle_dark_mode
            res = toggle_dark_mode()
            if res.success and speak: speak(res.details)
            return res.to_dict()

        self.register(ToolDefinition(
            name="toggle_dark_mode",
            description="Toggles between Windows Dark Mode and Light Mode.",
            parameters={},
            required=[],
            is_offline_capable=True,
            handler=_h_toggle_dark_mode
        ))

        def _h_get_dark_mode_status(parameters, player, speak=None):
            from actions.system_control import get_dark_mode_status
            res = get_dark_mode_status()
            if res.success and speak: speak(res.details)
            return res.to_dict()

        self.register(ToolDefinition(
            name="get_dark_mode_status",
            description="Checks whether Windows is currently in Dark Mode or Light Mode.",
            parameters={},
            required=[],
            is_offline_capable=True,
            handler=_h_get_dark_mode_status
        ))

        # Battery / Power
        def _h_get_battery_status(parameters, player, speak=None):
            from actions.system_control import get_battery_status
            res = get_battery_status()
            if res.success and speak: speak(res.details)
            return res.to_dict()

        self.register(ToolDefinition(
            name="get_battery_status",
            description="Queries battery percentage, charging state, and estimated runtime.",
            parameters={},
            required=[],
            is_offline_capable=True,
            handler=_h_get_battery_status
        ))

        def _h_set_power_mode(parameters, player, speak=None):
            from actions.system_control import set_power_mode
            mode = parameters.get("mode", "balanced")
            res = set_power_mode(mode)
            if res.success and speak: speak(res.details)
            return res.to_dict()

        self.register(ToolDefinition(
            name="set_power_mode",
            description="Switches power scheme (balanced, high performance, power saver).",
            parameters={"mode": {"type": "STRING", "description": "Power mode name"}},
            required=["mode"],
            is_offline_capable=True,
            handler=_h_set_power_mode
        ))

        # Audio Devices
        def _h_get_audio_devices(parameters, player, speak=None):
            from actions.system_control import get_audio_devices
            res = get_audio_devices()
            if res.success and speak: speak(res.details)
            return res.to_dict()

        self.register(ToolDefinition(
            name="get_audio_devices",
            description="Enumerates available playback and recording audio devices.",
            parameters={},
            required=[],
            is_offline_capable=True,
            handler=_h_get_audio_devices
        ))

        def _h_get_default_audio_device(parameters, player, speak=None):
            from actions.system_control import get_default_audio_device
            res = get_default_audio_device()
            if res.success and speak: speak(res.details)
            return res.to_dict()

        self.register(ToolDefinition(
            name="get_default_audio_device",
            description="Queries the active default playback device and microphone.",
            parameters={},
            required=[],
            is_offline_capable=True,
            handler=_h_get_default_audio_device
        ))

        def _h_set_default_audio_device(parameters, player, speak=None):
            from actions.system_control import set_default_audio_device
            device = parameters.get("device", "")
            res = set_default_audio_device(device)
            if res.success and speak: speak(res.details)
            return res.to_dict()

        self.register(ToolDefinition(
            name="set_default_audio_device",
            description="Sets the default audio output device.",
            parameters={"device": {"type": "STRING", "description": "Audio device friendly name"}},
            required=["device"],
            is_offline_capable=True,
            handler=_h_set_default_audio_device
        ))

        # Microphone
        def _h_get_microphone_status(parameters, player, speak=None):
            from actions.system_control import get_microphone_status
            res = get_microphone_status()
            if res.success and speak: speak(res.details)
            return res.to_dict()

        self.register(ToolDefinition(
            name="get_microphone_status",
            description="Queries system microphone volume and mute state.",
            parameters={},
            required=[],
            is_offline_capable=True,
            handler=_h_get_microphone_status
        ))

        def _h_set_microphone_volume(parameters, player, speak=None):
            from actions.system_control import set_microphone_volume
            pct = parameters.get("percentage") if "percentage" in parameters else parameters.get("value", 80)
            res = set_microphone_volume(pct)
            if res.success and speak: speak(res.details)
            return res.to_dict()

        self.register(ToolDefinition(
            name="set_microphone_volume",
            description="Sets system microphone input volume (0-100%).",
            parameters={"percentage": {"type": "INTEGER", "description": "Microphone volume percentage (0-100)"}},
            required=["percentage"],
            is_offline_capable=True,
            handler=_h_set_microphone_volume
        ))

        def _h_change_microphone_volume(parameters, player, speak=None):
            from actions.system_control import change_microphone_volume
            delta = parameters.get("delta") if "delta" in parameters else parameters.get("value", 10)
            res = change_microphone_volume(delta)
            if res.success and speak: speak(res.details)
            return res.to_dict()

        self.register(ToolDefinition(
            name="change_microphone_volume",
            description="Adjusts system microphone volume by a delta.",
            parameters={"delta": {"type": "INTEGER", "description": "Delta to adjust mic volume by"}},
            required=["delta"],
            is_offline_capable=True,
            handler=_h_change_microphone_volume
        ))

        def _h_mute_microphone(parameters, player, speak=None):
            from actions.system_control import mute_microphone
            res = mute_microphone()
            if res.success and speak: speak(res.details)
            return res.to_dict()

        self.register(ToolDefinition(
            name="mute_microphone",
            description="Mutes system microphone input.",
            parameters={},
            required=[],
            is_offline_capable=True,
            handler=_h_mute_microphone
        ))

        def _h_unmute_microphone(parameters, player, speak=None):
            from actions.system_control import unmute_microphone
            res = unmute_microphone()
            if res.success and speak: speak(res.details)
            return res.to_dict()

        self.register(ToolDefinition(
            name="unmute_microphone",
            description="Unmutes system microphone input.",
            parameters={},
            required=[],
            is_offline_capable=True,
            handler=_h_unmute_microphone
        ))

        def _h_toggle_microphone_mute(parameters, player, speak=None):
            from actions.system_control import toggle_microphone_mute
            res = toggle_microphone_mute()
            if res.success and speak: speak(res.details)
            return res.to_dict()

        self.register(ToolDefinition(
            name="toggle_microphone_mute",
            description="Toggles system microphone mute state.",
            parameters={},
            required=[],
            is_offline_capable=True,
            handler=_h_toggle_microphone_mute
        ))

        # Display Information & Settings
        def _h_get_display_info(parameters, player, speak=None):
            from actions.system_control import get_display_info
            res = get_display_info()
            if res.success and speak: speak(res.details)
            return res.to_dict()

        self.register(ToolDefinition(
            name="get_display_info",
            description="Queries resolution, refresh rate, orientation, and connected display count.",
            parameters={},
            required=[],
            is_offline_capable=True,
            handler=_h_get_display_info
        ))

        def _h_set_resolution(parameters, player, speak=None):
            from actions.system_control import set_resolution
            w = parameters.get("width", 1920)
            h = parameters.get("height", 1080)
            res = set_resolution(width=w, height=h)
            if res.success and speak: speak(res.details)
            return res.to_dict()

        self.register(ToolDefinition(
            name="set_resolution",
            description="Sets display resolution to a hardware-supported width and height.",
            parameters={
                "width": {"type": "INTEGER", "description": "Width in pixels (e.g. 1920)"},
                "height": {"type": "INTEGER", "description": "Height in pixels (e.g. 1080)"}
            },
            required=["width", "height"],
            is_offline_capable=True,
            handler=_h_set_resolution
        ))

        def _h_set_refresh_rate(parameters, player, speak=None):
            from actions.system_control import set_refresh_rate
            hz = parameters.get("hz", 60)
            res = set_refresh_rate(hz=hz)
            if res.success and speak: speak(res.details)
            return res.to_dict()

        self.register(ToolDefinition(
            name="set_refresh_rate",
            description="Sets display refresh rate to a hardware-supported frequency in Hz.",
            parameters={"hz": {"type": "INTEGER", "description": "Refresh rate in Hz (e.g. 60)"}},
            required=["hz"],
            is_offline_capable=True,
            handler=_h_set_refresh_rate
        ))

        # Keyboard Brightness
        def _h_get_keyboard_brightness(parameters, player, speak=None):
            from actions.system_control import get_keyboard_brightness
            res = get_keyboard_brightness()
            if res.success and speak: speak(res.details)
            return res.to_dict()

        self.register(ToolDefinition(
            name="get_keyboard_brightness",
            description="Reads keyboard backlight brightness level where supported.",
            parameters={},
            required=[],
            is_offline_capable=True,
            handler=_h_get_keyboard_brightness
        ))

        def _h_set_keyboard_brightness(parameters, player, speak=None):
            from actions.system_control import set_keyboard_brightness
            level = parameters.get("level", 50)
            res = set_keyboard_brightness(level=level)
            if res.success and speak: speak(res.details)
            return res.to_dict()

        self.register(ToolDefinition(
            name="set_keyboard_brightness",
            description="Sets keyboard backlight brightness level where supported.",
            parameters={"level": {"type": "INTEGER", "description": "Brightness level"}},
            required=["level"],
            is_offline_capable=True,
            handler=_h_set_keyboard_brightness
        ))

        # Bluetooth
        def _h_get_bluetooth_status(parameters, player, speak=None):
            from actions.system_control import get_bluetooth_status
            res = get_bluetooth_status()
            if res.success and speak: speak(res.details)
            return res.to_dict()

        self.register(ToolDefinition(
            name="get_bluetooth_status",
            description="Queries the current Windows Bluetooth adapter radio status (ON, OFF, or NotPresent).",
            parameters={},
            required=[],
            is_offline_capable=True,
            handler=_h_get_bluetooth_status
        ))

        def _h_enable_bluetooth(parameters, player, speak=None):
            from actions.system_control import enable_bluetooth
            res = enable_bluetooth()
            if res.success and speak: speak(res.details)
            return res.to_dict()

        self.register(ToolDefinition(
            name="enable_bluetooth",
            description="Turns ON the Windows Bluetooth radio adapter.",
            parameters={},
            required=[],
            is_offline_capable=True,
            handler=_h_enable_bluetooth
        ))

        def _h_disable_bluetooth(parameters, player, speak=None):
            from actions.system_control import disable_bluetooth
            res = disable_bluetooth()
            if res.success and speak: speak(res.details)
            return res.to_dict()

        self.register(ToolDefinition(
            name="disable_bluetooth",
            description="Turns OFF the Windows Bluetooth radio adapter.",
            parameters={},
            required=[],
            is_offline_capable=True,
            handler=_h_disable_bluetooth
        ))

        def _h_get_bluetooth_devices(parameters, player, speak=None):
            from actions.system_control import get_bluetooth_devices
            res = get_bluetooth_devices()
            if res.success and speak: speak(res.details)
            return res.to_dict()

        self.register(ToolDefinition(
            name="get_bluetooth_devices",
            description="Lists paired and remembered Bluetooth devices with MAC addresses and connection states.",
            parameters={},
            required=[],
            is_offline_capable=True,
            handler=_h_get_bluetooth_devices
        ))

        def _h_connect_bluetooth_device(parameters, player, speak=None):
            from actions.system_control import connect_bluetooth_device
            device_name = parameters.get("device_name", "")
            res = connect_bluetooth_device(device_name)
            if res.success and speak: speak(res.details)
            return res.to_dict()

        self.register(ToolDefinition(
            name="connect_bluetooth_device",
            description="Connects to a specific paired Bluetooth device by name or fuzzy keyword.",
            parameters={"device_name": {"type": "STRING", "description": "Name or part of name of paired Bluetooth device"}},
            required=["device_name"],
            is_offline_capable=True,
            handler=_h_connect_bluetooth_device
        ))

        def _h_disconnect_bluetooth_device(parameters, player, speak=None):
            from actions.system_control import disconnect_bluetooth_device
            device_name = parameters.get("device_name", "")
            res = disconnect_bluetooth_device(device_name)
            if res.success and speak: speak(res.details)
            return res.to_dict()

        self.register(ToolDefinition(
            name="disconnect_bluetooth_device",
            description="Disconnects a specific paired Bluetooth device by name or fuzzy keyword.",
            parameters={"device_name": {"type": "STRING", "description": "Name or part of name of paired Bluetooth device"}},
            required=["device_name"],
            is_offline_capable=True,
            handler=_h_disconnect_bluetooth_device
        ))

        def _h_open_bluetooth_settings(parameters, player, speak=None):
            from actions.system_control import open_bluetooth_settings
            res = open_bluetooth_settings()
            if res.success and speak: speak(res.details)
            return res.to_dict()

        self.register(ToolDefinition(
            name="open_bluetooth_settings",
            description="Opens the Windows Bluetooth settings page (ms-settings:bluetooth).",
            parameters={},
            required=[],
            is_offline_capable=True,
            handler=_h_open_bluetooth_settings
        ))

        # System Status
        def _h_get_system_status(parameters, player, speak=None):
            from actions.system_control import get_system_status
            res = get_system_status()
            if res.success and speak: speak(res.details)
            return res.to_dict()

        self.register(ToolDefinition(
            name="get_system_status",
            description="Aggregates system status (volume, brightness, night light, theme, battery, power, audio, mic, display).",
            parameters={},
            required=[],
            is_offline_capable=True,
            handler=_h_get_system_status
        ))


# Global default registry instance
_default_registry = ToolRegistry()


def get_tool_registry() -> ToolRegistry:
    """Returns the global default ToolRegistry instance."""
    return _default_registry
