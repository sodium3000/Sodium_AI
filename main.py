import asyncio
import threading
import json
import sys
import traceback
from pathlib import Path

import sounddevice as sd
from google import genai
from google.genai import types
from ui import JarvisUI, SodiumUI
from config import get_assistant_name, set_assistant_name
from memory.memory_manager import (
    load_memory, update_memory, format_memory_for_prompt,
    should_extract_memory, extract_memory
)
from core.llm import get_llm_router, OllamaLocalLLM
from core.tools import get_tool_registry
from core.local_engine import get_local_engine
from core.stt import get_stt_provider
from core.tts import get_tts_provider


from actions.file_processor import file_processor
from actions.flight_finder     import flight_finder
from actions.open_app          import open_app
from actions.weather_report    import weather_action
from actions.send_message      import send_message
from actions.reminder          import reminder
from actions.computer_settings import computer_settings
from actions.screen_processor  import screen_process
from actions.youtube_video     import youtube_video
from actions.desktop           import desktop_control
from actions.browser_control   import browser_control
from actions.file_controller   import file_controller
from actions.code_helper       import code_helper
from actions.dev_agent         import dev_agent
from actions.web_search        import web_search as web_search_action
from actions.computer_control  import computer_control
from actions.game_updater      import game_updater


def get_base_dir():
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent


BASE_DIR        = get_base_dir()
API_CONFIG_PATH = BASE_DIR / "config" / "api_keys.json"
PROMPT_PATH     = BASE_DIR / "core" / "prompt.txt"
LIVE_MODEL          = "models/gemini-2.5-flash-native-audio-preview-12-2025"
CHANNELS            = 1
SEND_SAMPLE_RATE    = 16000
RECEIVE_SAMPLE_RATE = 24000
CHUNK_SIZE          = 1024


def _get_api_key() -> str:
    with open(API_CONFIG_PATH, "r", encoding="utf-8") as f:
        return json.load(f)["gemini_api_key"]


def _load_system_prompt() -> str:
    name = get_assistant_name()
    try:
        content = PROMPT_PATH.read_text(encoding="utf-8")
        return content.replace("JARVIS", name).replace("Jarvis", name)
    except Exception:
        return (
            f"You are {name}, Tony Stark's AI assistant. "
            "Be concise, direct, and always use the provided tools to complete tasks. "
            "Never simulate or guess results — always call the appropriate tool."
        )
    
_last_memory_input = ""

def _update_memory_async(user_text: str, jarvis_text: str) -> None:
    global _last_memory_input

    user_text   = (user_text   or "").strip()
    jarvis_text = (jarvis_text or "").strip()

    if len(user_text) < 5 or user_text == _last_memory_input:
        return
    _last_memory_input = user_text

    try:
        api_key = _get_api_key()
        if not should_extract_memory(user_text, jarvis_text, api_key):
            return
        data = extract_memory(user_text, jarvis_text, api_key)
        if data:
            update_memory(data)
            print(f"[Memory] ✅ {list(data.keys())}")
    except Exception as e:
        if "429" not in str(e):
            print(f"[Memory] ⚠️ {e}")

TOOL_DECLARATIONS = [
    {
        "name": "open_app",
        "description": (
            "Opens any application on the Windows computer. "
            "Use this whenever the user asks to open, launch, or start any app, "
            "website, or program. Always call this tool — never just say you opened it."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "app_name": {
                    "type": "STRING",
                    "description": "Exact name of the application (e.g. 'WhatsApp', 'Chrome', 'Spotify')"
                }
            },
            "required": ["app_name"]
        }
    },
    {
        "name": "web_search",
        "description": "Searches the web for any information.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "query":  {"type": "STRING", "description": "Search query"},
                "mode":   {"type": "STRING", "description": "search (default) or compare"},
                "items":  {"type": "ARRAY", "items": {"type": "STRING"}, "description": "Items to compare"},
                "aspect": {"type": "STRING", "description": "price | specs | reviews"}
            },
            "required": ["query"]
        }
    },
    {
        "name": "weather_report",
        "description": "Gives the weather report to user",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "city": {"type": "STRING", "description": "City name"}
            },
            "required": ["city"]
        }
    },
    {
        "name": "send_message",
        "description": "Sends a text message via WhatsApp, Telegram, or other messaging platform.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "receiver":     {"type": "STRING", "description": "Recipient contact name"},
                "message_text": {"type": "STRING", "description": "The message to send"},
                "platform":     {"type": "STRING", "description": "Platform: WhatsApp, Telegram, etc."}
            },
            "required": ["receiver", "message_text", "platform"]
        }
    },
    {
        "name": "reminder",
        "description": "Sets a timed reminder using Windows Task Scheduler.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "date":    {"type": "STRING", "description": "Date in YYYY-MM-DD format"},
                "time":    {"type": "STRING", "description": "Time in HH:MM format (24h)"},
                "message": {"type": "STRING", "description": "Reminder message text"}
            },
            "required": ["date", "time", "message"]
        }
    },
    {
        "name": "youtube_video",
        "description": (
            "Controls YouTube in Chrome. Use for: searching YouTube (action='search'), "
            "playing videos (action='play'), summarizing a video's content, "
            "getting video info, or showing trending videos."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action": {"type": "STRING", "description": "play | search | summarize | get_info | trending (default: play)"},
                "query":  {"type": "STRING", "description": "Search query for play or search action"},
                "save":   {"type": "BOOLEAN", "description": "Save summary to Notepad (summarize only)"},
                "region": {"type": "STRING", "description": "Country code for trending e.g. TR, US"},
                "url":    {"type": "STRING", "description": "Video URL for get_info action"},
            },
            "required": []
        }
    },
    {
        "name": "screen_process",
        "description": (
            "Captures and analyzes the screen or webcam image. "
            "MUST be called when user asks what is on screen, what you see, "
            "analyze my screen, look at camera, etc. "
            "You have NO visual ability without this tool. "
            "After calling this tool, stay SILENT — the vision module speaks directly."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "angle": {"type": "STRING", "description": "'screen' to capture display, 'camera' for webcam. Default: 'screen'"},
                "text":  {"type": "STRING", "description": "The question or instruction about the captured image"}
            },
            "required": ["text"]
        }
    },
    {
        "name": "computer_settings",
        "description": (
            "Controls the computer: volume, brightness, window management, keyboard shortcuts, "
            "typing text on screen, closing a specific window (action='close_window', target='app/title'), "
            "closing all other windows except SODIUM & CMD (action='close_all_except_self'), "
            "fullscreen, dark mode, WiFi, restart, shutdown, scrolling, tab management, zoom, "
            "screenshots, lock screen, refresh/reload page. "
            "Use for ANY single computer control command. NEVER route to agent_task."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action":      {"type": "STRING", "description": "The action to perform (e.g. close_window, close_all_except_self, volume_up, minimize, maximize)"},
                "target":      {"type": "STRING", "description": "Window title or app name to close (for close_window)"},
                "description": {"type": "STRING", "description": "Natural language description of what to do"},
                "value":       {"type": "STRING", "description": "Optional value: volume level, text to type, etc."}
            },
            "required": []
        }
    },
    {
        "name": "browser_control",
        "description": (
            "Controls the web browser. Use for: opening websites, searching the web, "
            "clicking elements, filling forms, scrolling, any web-based task."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action":      {"type": "STRING", "description": "go_to | search | click | type | scroll | fill_form | smart_click | smart_type | get_text | press | close"},
                "url":         {"type": "STRING", "description": "URL for go_to action"},
                "query":       {"type": "STRING", "description": "Search query for search action"},
                "selector":    {"type": "STRING", "description": "CSS selector for click/type"},
                "text":        {"type": "STRING", "description": "Text to click or type"},
                "description": {"type": "STRING", "description": "Element description for smart_click/smart_type"},
                "direction":   {"type": "STRING", "description": "up or down for scroll"},
                "key":         {"type": "STRING", "description": "Key name for press action"},
                "incognito":   {"type": "BOOLEAN", "description": "Open in private/incognito mode"},
            },
            "required": ["action"]
        }
    },
    {
        "name": "file_controller",
        "description": (
            "Creates, modifies, reads, moves, copies, renames, deletes, and manages files/folders "
            "anywhere on the laptop (Desktop, Documents, Downloads, or any full path). "
            "Can open created or modified files directly in VS Code with open_in_vscode=true."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action":         {"type": "STRING", "description": "list | create_file | create_folder | modify | delete | move | copy | rename | read | write | find | largest | disk_usage | organize_desktop | info | open_in_vscode"},
                "path":           {"type": "STRING", "description": "File/folder path or shortcut: desktop, downloads, documents, home, or full path"},
                "name":           {"type": "STRING", "description": "File or folder name (e.g. 'hi' or 'hi.html')"},
                "language":       {"type": "STRING", "description": "Optional language (html, python, js, css, cpp, etc.) for extension & starter template"},
                "content":        {"type": "STRING", "description": "Content for create_file/write/modify"},
                "old_text":       {"type": "STRING", "description": "Text to find and replace (for modify)"},
                "new_text":       {"type": "STRING", "description": "Replacement text (for modify)"},
                "append":         {"type": "BOOLEAN", "description": "Append instead of overwrite (for write/modify)"},
                "open_in_vscode": {"type": "BOOLEAN", "description": "Open the file in VS Code after creating/modifying"},
                "destination":    {"type": "STRING", "description": "Destination path for move/copy"},
                "new_name":       {"type": "STRING", "description": "New name for rename"},
                "extension":      {"type": "STRING", "description": "File extension to search (e.g. .pdf)"},
                "count":          {"type": "INTEGER", "description": "Number of results for largest"},
            },
            "required": ["action"]
        }
    },
    {
        "name": "desktop_control",
        "description": "Controls the desktop: wallpaper, organize, clean, list, stats.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action": {"type": "STRING", "description": "wallpaper | wallpaper_url | organize | clean | list | stats | task"},
                "path":   {"type": "STRING", "description": "Image path for wallpaper"},
                "url":    {"type": "STRING", "description": "Image URL for wallpaper_url"},
                "mode":   {"type": "STRING", "description": "by_type or by_date for organize"},
                "task":   {"type": "STRING", "description": "Natural language desktop task"},
            },
            "required": ["action"]
        }
    },
    {
        "name": "code_helper",
        "description": "Writes, edits, explains, runs, or builds code files.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action":      {"type": "STRING", "description": "write | edit | explain | run | build | auto (default: auto)"},
                "description": {"type": "STRING", "description": "What the code should do or what change to make"},
                "language":    {"type": "STRING", "description": "Programming language (default: python)"},
                "output_path": {"type": "STRING", "description": "Where to save the file"},
                "file_path":   {"type": "STRING", "description": "Path to existing file for edit/explain/run/build"},
                "code":        {"type": "STRING", "description": "Raw code string for explain"},
                "args":        {"type": "STRING", "description": "CLI arguments for run/build"},
                "timeout":     {"type": "INTEGER", "description": "Execution timeout in seconds (default: 30)"},
            },
            "required": ["action"]
        }
    },
    {
        "name": "dev_agent",
        "description": "Builds complete multi-file projects from scratch: plans, writes files, installs deps, opens VSCode, runs and fixes errors.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "description":  {"type": "STRING", "description": "What the project should do"},
                "language":     {"type": "STRING", "description": "Programming language (default: python)"},
                "project_name": {"type": "STRING", "description": "Optional project folder name"},
                "timeout":      {"type": "INTEGER", "description": "Run timeout in seconds (default: 30)"},
            },
            "required": ["description"]
        }
    },
    {
        "name": "agent_task",
        "description": (
            "Executes complex multi-step tasks requiring multiple different tools. "
            "Examples: 'research X and save to file', 'find and organize files'. "
            "DO NOT use for single commands. NEVER use for Steam/Epic — use game_updater."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "goal":     {"type": "STRING", "description": "Complete description of what to accomplish"},
                "priority": {"type": "STRING", "description": "low | normal | high (default: normal)"}
            },
            "required": ["goal"]
        }
    },
    {
        "name": "computer_control",
        "description": "Direct computer control: type, click, hotkeys, scroll, move mouse, screenshots, find elements on screen, PowerPoint slides.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action":      {"type": "STRING", "description": "type | smart_type | click | double_click | right_click | hotkey | press | scroll | move | copy | paste | screenshot | wait | clear_field | focus_window | screen_find | screen_click | random_data | user_data | powerpoint_slide"},
                "text":        {"type": "STRING", "description": "Text to type or paste"},
                "heading":     {"type": "STRING", "description": "Slide heading for powerpoint_slide"},
                "target":      {"type": "STRING", "description": "Target window title or application name"},
                "x":           {"type": "INTEGER", "description": "X coordinate"},
                "y":           {"type": "INTEGER", "description": "Y coordinate"},
                "keys":        {"type": "STRING", "description": "Key combination e.g. 'ctrl+c'"},
                "key":         {"type": "STRING", "description": "Single key e.g. 'enter'"},
                "direction":   {"type": "STRING", "description": "up | down | left | right"},
                "amount":      {"type": "INTEGER", "description": "Scroll amount (default: 3)"},
                "seconds":     {"type": "NUMBER",  "description": "Seconds to wait"},
                "title":       {"type": "STRING",  "description": "Window title for focus_window"},
                "description": {"type": "STRING",  "description": "Element description for screen_find/screen_click"},
                "type":        {"type": "STRING",  "description": "Data type for random_data"},
                "field":       {"type": "STRING",  "description": "Field for user_data: name|email|city"},
                "clear_first": {"type": "BOOLEAN", "description": "Clear field before typing (default: true)"},
                "path":        {"type": "STRING",  "description": "Save path for screenshot"},
            },
            "required": ["action"]
        }
    },
    {
        "name": "game_updater",
        "description": (
            "THE ONLY tool for ANY Steam or Epic Games request. "
            "Use for: installing, downloading, updating games, listing installed games, "
            "checking download status, scheduling updates. "
            "ALWAYS call directly for any Steam/Epic/game request. "
            "NEVER use agent_task, browser_control, or web_search for Steam/Epic."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action":    {"type": "STRING",  "description": "update | install | list | download_status | schedule | cancel_schedule | schedule_status (default: update)"},
                "platform":  {"type": "STRING",  "description": "steam | epic | both (default: both)"},
                "game_name": {"type": "STRING",  "description": "Game name (partial match supported)"},
                "app_id":    {"type": "STRING",  "description": "Steam AppID for install (optional)"},
                "hour":      {"type": "INTEGER", "description": "Hour for scheduled update 0-23 (default: 3)"},
                "minute":    {"type": "INTEGER", "description": "Minute for scheduled update 0-59 (default: 0)"},
                "shutdown_when_done": {"type": "BOOLEAN", "description": "Shut down PC when download finishes"},
            },
            "required": []
        }
    },
    {
        "name": "flight_finder",
        "description": "Searches Google Flights and speaks the best options.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "origin":      {"type": "STRING",  "description": "Departure city or airport code"},
                "destination": {"type": "STRING",  "description": "Arrival city or airport code"},
                "date":        {"type": "STRING",  "description": "Departure date (any format)"},
                "return_date": {"type": "STRING",  "description": "Return date for round trips"},
                "passengers":  {"type": "INTEGER", "description": "Number of passengers (default: 1)"},
                "cabin":       {"type": "STRING",  "description": "economy | premium | business | first"},
                "save":        {"type": "BOOLEAN", "description": "Save results to Notepad"},
            },
            "required": ["origin", "destination", "date"]
        }
    },
    {
    "name": "file_processor",
    "description": (
        "Processes any file that the user has uploaded or dropped onto the interface. "
        "Use this when the user refers to an uploaded file and wants an action on it. "
        "Supports: images (describe/ocr/resize/compress/convert), "
        "PDFs (summarize/extract_text/to_word), "
        "Word docs & text files (summarize/fix/reformat/translate), "
        "CSV/Excel (analyze/stats/filter/sort/convert), "
        "JSON/XML (validate/format/analyze), "
        "code files (explain/review/fix/optimize/run/document/test), "
        "audio (transcribe/trim/convert/info), "
        "video (trim/extract_audio/extract_frame/compress/transcribe/info), "
        "archives (list/extract), "
        "presentations (summarize/extract_text). "
        "ALWAYS call this tool when a file has been uploaded and the user gives a command about it. "
        "If the user's command is ambiguous, pick the most logical action for that file type."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "file_path": {
                "type": "STRING",
                "description": "Full path to the uploaded file. Leave empty to use the currently uploaded file."
            },
            "action": {
                "type": "STRING",
                "description": (
                    "What to do with the file. Examples by type:\n"
                    "image: describe | ocr | resize | compress | convert | info\n"
                    "pdf: summarize | extract_text | to_word | info\n"
                    "docx/txt: summarize | fix | reformat | translate_hint | word_count | to_bullet\n"
                    "csv/excel: analyze | stats | filter | sort | convert | info\n"
                    "json: validate | format | analyze | to_csv\n"
                    "code: explain | review | fix | optimize | run | document | test\n"
                    "audio: transcribe | trim | convert | info\n"
                    "video: trim | extract_audio | extract_frame | compress | transcribe | info | convert\n"
                    "archive: list | extract\n"
                    "pptx: summarize | extract_text | analyze"
                )
            },
            "instruction": {
                "type": "STRING",
                "description": "Free-form instruction if action doesn't cover it. E.g. 'translate this to Turkish', 'find all email addresses'"
            },
            "format": {
                "type": "STRING",
                "description": "Target format for conversion. E.g. 'mp3', 'pdf', 'csv', 'png'"
            },
            "width":     {"type": "INTEGER", "description": "Target width for image resize"},
            "height":    {"type": "INTEGER", "description": "Target height for image resize"},
            "scale":     {"type": "NUMBER",  "description": "Scale factor for image resize (e.g. 0.5)"},
            "quality":   {"type": "INTEGER", "description": "Quality 1-100 for image/video compress"},
            "start":     {"type": "STRING",  "description": "Start time for trim: seconds or HH:MM:SS"},
            "end":       {"type": "STRING",  "description": "End time for trim: seconds or HH:MM:SS"},
            "timestamp": {"type": "STRING",  "description": "Timestamp for video frame extraction HH:MM:SS"},
            "column":    {"type": "STRING",  "description": "Column name for CSV filter/sort"},
            "value":     {"type": "STRING",  "description": "Filter value for CSV filter"},
            "condition": {"type": "STRING",  "description": "Filter condition: equals|contains|gt|lt"},
            "ascending": {"type": "BOOLEAN", "description": "Sort order for CSV sort (default: true)"},
            "save":      {"type": "BOOLEAN", "description": "Save result to file (default: true)"},
            "destination": {"type": "STRING", "description": "Output folder for archive extract"},
        },
        "required": []
    }
},
    {
    "name": "shutdown_jarvis",
    "description": (
        "Shuts down the assistant completely. "
        "Call this when the user expresses intent to end the conversation, "
        "close the assistant, say goodbye, or stop the assistant. "
        "The user can say this in ANY language."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {},
    }
    },
    {
    "name": "rename_assistant",
    "description": (
        "Renames the AI assistant (e.g. from JARVIS to SODIUM or any custom name). "
        "Call this whenever the user asks to rename the assistant, change its name, or call it by another name."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "new_name": {
                "type": "STRING",
                "description": "The new name for the assistant, e.g. 'SODIUM'"
            }
        },
        "required": ["new_name"]
    }
    },
    {
    "name": "create_presentation",
    "description": (
        "Creates a complete, verified, professional PowerPoint presentation (.pptx) with headers, concise text, relevant visual pictures, and design themes. "
        "Call this whenever the user asks to create, make, or build a presentation, slides, or PowerPoint about any topic."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "topic": {
                "type": "STRING",
                "description": "Topic of the presentation, e.g. 'The Ocean', 'Quantum Computing'"
            },
            "slide_count": {
                "type": "INTEGER",
                "description": "Number of slides to generate (e.g. 6)"
            },
            "style": {
                "type": "STRING",
                "description": "Visual theme: 'ocean_blue', 'clean_professional', 'dark_modern', 'minimal_academic'"
            }
        },
        "required": ["topic"]
    }
    },
    {
    "name": "run_complex_task",
    "description": (
        "Executes a complex multi-step user goal with task planning, execution, and artifact verification. "
        "Use for complex compound requests requiring structured steps."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "task_description": {
                "type": "STRING",
                "description": "Detailed description of the complex task or multi-step goal."
            }
        },
        "required": ["task_description"]
    }
    },
    {
    "name": "open_in_powerpoint",
    "description": "Opens a generated PowerPoint presentation (.pptx) in Microsoft PowerPoint.",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "file_path": {
                "type": "STRING",
                "description": "Path to the .pptx file on disk"
            }
        },
        "required": ["file_path"]
    }
    },
    {
    "name": "create_word_document",
    "description": "Creates a complete, verified, professional Microsoft Word document (.docx) with title page, formatted sections, tables, images, and styling. Call this whenever the user asks to create a report, document, Word doc, resume, or paper.",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "topic": {
                "type": "STRING",
                "description": "Topic or title of the document, e.g. 'IoT Water Quality Monitoring', 'Machine Learning Review'"
            },
            "page_count": {
                "type": "INTEGER",
                "description": "Target number of pages (default: 4)"
            },
            "style": {
                "type": "STRING",
                "description": "Visual style: 'academic', 'engineering', 'professional', 'minimal', 'report', 'resume'"
            }
        },
        "required": ["topic"]
    }
    },
    {
    "name": "open_in_word",
    "description": "Opens a generated Word document (.docx) in Microsoft Word.",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "file_path": {
                "type": "STRING",
                "description": "Path to the .docx file on disk"
            }
        },
        "required": ["file_path"]
    }
    },
    {
    "name": "create_excel_workbook",
    "description": "Creates a complete, verified, professional Excel spreadsheet (.xlsx) with headers, rows, reusable formulas (SUM, AVERAGE, etc.), and optional charts. Call this whenever the user asks to create an Excel sheet, spreadsheet, tracker, marksheet, or ledger.",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "topic": {
                "type": "STRING",
                "description": "Topic or purpose of the spreadsheet, e.g. 'Class Attendance', 'Sensor Readings', 'Financial Budget'"
            },
            "style": {
                "type": "STRING",
                "description": "Spreadsheet theme: 'academic', 'engineering', 'financial', 'attendance', 'marksheet', 'inventory', 'data_analysis'"
            }
        },
        "required": ["topic"]
    }
    },
    {
    "name": "open_in_excel",
    "description": "Opens a generated Excel workbook (.xlsx) in Microsoft Excel.",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "file_path": {
                "type": "STRING",
                "description": "Path to the .xlsx file on disk"
            }
        },
        "required": ["file_path"]
    }
    },
    {
        "name": "save_memory",
        "description": (
            "Save an important personal fact about the user to long-term memory. "
            "Call this silently whenever the user reveals something worth remembering: "
            "name, age, city, job, preferences, hobbies, relationships, projects, or future plans. "
            "Do NOT call for: weather, reminders, searches, or one-time commands. "
            "Do NOT announce that you are saving — just call it silently. "
            "Values must be in English regardless of the conversation language."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "category": {
                    "type": "STRING",
                    "description": (
                        "identity — name, age, birthday, city, job, language, nationality | "
                        "preferences — favorite food/color/music/film/game/sport, hobbies | "
                        "projects — active projects, goals, things being built | "
                        "relationships — friends, family, partner, colleagues | "
                        "wishes — future plans, things to buy, travel dreams | "
                        "notes — habits, schedule, anything else worth remembering"
                    )
                },
                "key":   {"type": "STRING", "description": "Short snake_case key (e.g. name, favorite_food, sister_name)"},
                "value": {"type": "STRING", "description": "Concise value in English (e.g. Fatih, pizza, older sister)"},
            },
            "required": ["category", "key", "value"]
        }
    },
]


class JarvisLive:

    def __init__(self, ui: JarvisUI):
        self.ui             = ui
        self.session        = None
        self.audio_in_queue = None
        self.out_queue      = None
        self._loop          = None
        self._is_speaking   = False
        self._speaking_lock = threading.Lock()
        self.router         = get_llm_router("auto")
        self.local_engine   = get_local_engine()
        self.local_stt      = get_stt_provider("local")
        self.local_tts      = get_tts_provider()
        self._offline_mic_thread = None
        self._stop_offline_mic   = threading.Event()
        self.ui.on_text_command  = self._on_text_command

        # Pre-warm local brain/STT/TTS in background
        self._prewarm_local_brain()

    def _prewarm_local_brain(self):
        """Asynchronously pre-warms local STT and TTS models."""
        def _warm():
            try:
                if hasattr(self.local_stt, "prewarm"):
                    self.local_stt.prewarm()
                if hasattr(self.local_tts, "prewarm"):
                    self.local_tts.prewarm()
            except Exception as e:
                print(f"[JarvisLive] Prewarm note: {e}")
        threading.Thread(target=_warm, daemon=True).start()

    def _start_offline_voice_loop(self):
        """Starts background microphone listener for offline speech input."""
        if self._offline_mic_thread and self._offline_mic_thread.is_alive():
            return
        self._stop_offline_mic.clear()
        self._offline_mic_thread = threading.Thread(
            target=self._offline_voice_worker,
            daemon=True
        )
        self._offline_mic_thread.start()

    def _stop_offline_voice_loop(self):
        """Signals offline microphone worker to stop."""
        self._stop_offline_mic.set()

    def _offline_voice_worker(self):
        """Continuous offline voice capture with energy-based voice activity detection."""
        import numpy as np
        import sounddevice as sd
        import time

        samplerate = 16000
        blocksize = 1024
        energy_threshold = 400
        silence_limit_blocks = 12  # ~768ms of trailing silence for crisp responsiveness
        buffer = []
        is_recording_speech = False
        silence_blocks = 0

        try:
            with sd.InputStream(samplerate=samplerate, channels=1, dtype="int16", blocksize=blocksize) as stream:
                while not self._stop_offline_mic.is_set():
                    # If online session became active, wait
                    if self.session is not None and not self.router.should_use_local():
                        time.sleep(0.5)
                        continue

                    # If speaking or muted, discard
                    if self._is_speaking or (hasattr(self.ui, "muted") and self.ui.muted):
                        buffer.clear()
                        is_recording_speech = False
                        time.sleep(0.1)
                        continue

                    data, _ = stream.read(blocksize)
                    audio_chunk = np.frombuffer(data, dtype=np.int16)
                    rms = np.sqrt(np.mean(audio_chunk.astype(np.float32)**2))

                    if rms > energy_threshold:
                        is_recording_speech = True
                        silence_blocks = 0
                        buffer.append(audio_chunk.copy())
                    elif is_recording_speech:
                        buffer.append(audio_chunk.copy())
                        silence_blocks += 1
                        if silence_blocks >= silence_limit_blocks:
                            total_audio = np.concatenate(buffer)
                            buffer.clear()
                            is_recording_speech = False
                            silence_blocks = 0

                            if len(total_audio) > samplerate * 0.5:
                                self.ui.set_state("THINKING")
                                transcribed = self.local_stt.transcribe(total_audio)
                                if transcribed and transcribed.strip():
                                    self.ui.write_log(f"You: {transcribed}")
                                    self.local_engine.process_turn(
                                        user_text=transcribed,
                                        player=self.ui,
                                        speak_tts=True
                                    )
                                else:
                                    if not (hasattr(self.ui, "muted") and self.ui.muted):
                                        self.ui.set_state("LISTENING")
        except Exception as e:
            print(f"[OfflineVoice] Worker note: {e}")

    def _on_text_command(self, text: str):
        stripped = (text or "").strip()
        if stripped.lower().startswith("/rename "):
            new_name = stripped.split(" ", 1)[1].strip()
            if new_name:
                set_assistant_name(new_name)
                if hasattr(self.ui, "set_assistant_name"):
                    self.ui.set_assistant_name(new_name)
                self.ui.write_log(f"SYS: Assistant renamed to {new_name}.")
                return

        # Phase 6: Check for complex presentation request via text input
        from agent.intent_classifier import IntentClassifier, TaskComplexity
        intent = IntentClassifier.classify(stripped)
        if intent.complexity == TaskComplexity.COMPLEX and intent.category == "presentation":
            from agent.task_orchestrator import get_task_orchestrator
            orch = get_task_orchestrator()
            threading.Thread(
                target=orch.run_task,
                kwargs={
                    "user_request": stripped,
                    "speak_cb": self.speak,
                    "log_cb": self.ui.write_log,
                    "allow_network": not self.router.should_use_local(),
                },
                daemon=True
            ).start()
            return

        if intent.direct_tool:
            from core.tools import get_tool_registry
            registry = get_tool_registry()
            def _runner():
                ok, msg = registry.validate_and_execute(
                    intent.direct_tool,
                    parameters=intent.direct_args,
                    player=self.ui,
                    speak=self.speak,
                )
                try:
                    res_data = json.loads(msg)
                    feedback = res_data.get("details") or res_data.get("error") or "Done."
                except Exception:
                    feedback = msg
                self.ui.write_log(f"SYS: {feedback}")
                if self.speak:
                    self.speak(feedback)
            threading.Thread(target=_runner, daemon=True).start()
            return

        if self._loop and self.session and not self.router.should_use_local():
            asyncio.run_coroutine_threadsafe(
                self.session.send_client_content(
                    turns={"parts": [{"text": text}]},
                    turn_complete=True
                ),
                self._loop
            )
        else:
            # Route to local offline engine (Ollama Qwen2.5:3b) with local TTS
            threading.Thread(
                target=self.local_engine.process_turn,
                kwargs={"user_text": text, "player": self.ui, "speak_tts": True},
                daemon=True
            ).start()

    def set_speaking(self, value: bool):
        with self._speaking_lock:
            self._is_speaking = value
        if value:
            self.ui.set_state("SPEAKING")
        elif not self.ui.muted:
            self.ui.set_state("LISTENING")

    def speak(self, text: str):
        if self._loop and self.session and not self.router.should_use_local():
            asyncio.run_coroutine_threadsafe(
                self.session.send_client_content(
                    turns={"parts": [{"text": text}]},
                    turn_complete=True
                ),
                self._loop
            )
        else:
            self.local_tts.speak(
                text,
                on_start=lambda: self.set_speaking(True),
                on_done=lambda: self.set_speaking(False),
                blocking=False
            )

    def speak_error(self, tool_name: str, error: str):
        short = str(error)[:120]
        self.ui.write_log(f"ERR: {tool_name} — {short}")
        self.speak(f"Sir, {tool_name} encountered an error. {short}")

    def _build_config(self) -> types.LiveConnectConfig:
        from datetime import datetime

        memory     = load_memory()
        mem_str    = format_memory_for_prompt(memory)
        sys_prompt = _load_system_prompt()

        now      = datetime.now()
        time_str = now.strftime("%A, %B %d, %Y — %I:%M %p")
        time_ctx = (
            f"[CURRENT DATE & TIME]\n"
            f"Right now it is: {time_str}\n"
            f"Use this to calculate exact times for reminders.\n\n"
        )

        parts = [time_ctx]
        if mem_str:
            parts.append(mem_str)
        parts.append(sys_prompt)

        return types.LiveConnectConfig(
            response_modalities=["AUDIO"],
            output_audio_transcription={},
            input_audio_transcription={},
            system_instruction="\n".join(parts),
            tools=[{"function_declarations": TOOL_DECLARATIONS}],
            session_resumption=types.SessionResumptionConfig(),
            speech_config=types.SpeechConfig(
                voice_config=types.VoiceConfig(
                    prebuilt_voice_config=types.PrebuiltVoiceConfig(
                        voice_name="Charon"
                    )
                )
            ),
        )

    async def _execute_tool(self, fc) -> types.FunctionResponse:
        name = fc.name
        args = dict(fc.args or {})

        print(f"[JARVIS] 🔧 {name}  {args}")
        self.ui.set_state("THINKING")
        if name == "save_memory":
            category = args.get("category", "notes")
            key      = args.get("key", "")
            value    = args.get("value", "")
            if key and value:
                update_memory({category: {key: {"value": value}}})
                print(f"[Memory] 💾 save_memory: {category}/{key} = {value}")
            if not self.ui.muted:
                self.ui.set_state("LISTENING")
            return types.FunctionResponse(
                id=fc.id, name=name,
                response={"result": "ok", "silent": True}
            )

        loop   = asyncio.get_event_loop()
        result = "Done."

        try:
            if name == "open_app":
                r = await loop.run_in_executor(None, lambda: open_app(parameters=args, response=None, player=self.ui))
                result = r or f"Opened {args.get('app_name')}."

            elif name == "weather_report":
                r = await loop.run_in_executor(None, lambda: weather_action(parameters=args, player=self.ui))
                result = r or "Weather delivered."

            elif name == "browser_control":
                r = await loop.run_in_executor(None, lambda: browser_control(parameters=args, player=self.ui))
                result = r or "Done."

            elif name == "file_controller":
                r = await loop.run_in_executor(None, lambda: file_controller(parameters=args, player=self.ui))
                result = r or "Done."

            elif name == "send_message":
                r = await loop.run_in_executor(None, lambda: send_message(parameters=args, response=None, player=self.ui, session_memory=None))
                result = r or f"Message sent to {args.get('receiver')}."

            elif name == "reminder":
                r = await loop.run_in_executor(None, lambda: reminder(parameters=args, response=None, player=self.ui))
                result = r or "Reminder set."

            elif name == "youtube_video":
                r = await loop.run_in_executor(None, lambda: youtube_video(parameters=args, response=None, player=self.ui, speak=self.speak))
                result = r or "Done."
            elif name == "file_processor":
                if not args.get("file_path") and self.ui.current_file:
                    args["file_path"] = self.ui.current_file
                r = await loop.run_in_executor(
                    None,
                    lambda: file_processor(parameters=args, player=self.ui, speak=self.speak)
                )
                result = r or "Done."


            elif name == "screen_process":
                threading.Thread(
                    target=screen_process,
                    kwargs={"parameters": args, "response": None,
                            "player": self.ui, "session_memory": None},
                    daemon=True
                ).start()
                result = "Vision module activated. Stay completely silent — vision module will speak directly."

            elif name == "computer_settings":
                r = await loop.run_in_executor(None, lambda: computer_settings(parameters=args, response=None, player=self.ui))
                result = r or "Done."

            elif name == "desktop_control":
                r = await loop.run_in_executor(None, lambda: desktop_control(parameters=args, player=self.ui))
                result = r or "Done."

            elif name == "code_helper":
                r = await loop.run_in_executor(None, lambda: code_helper(parameters=args, player=self.ui, speak=self.speak))
                result = r or "Done."

            elif name == "dev_agent":
                r = await loop.run_in_executor(None, lambda: dev_agent(parameters=args, player=self.ui, speak=self.speak))
                result = r or "Done."

            elif name == "agent_task":
                from agent.task_queue import get_queue, TaskPriority
                priority_map = {"low": TaskPriority.LOW, "normal": TaskPriority.NORMAL, "high": TaskPriority.HIGH}
                priority = priority_map.get(args.get("priority", "normal").lower(), TaskPriority.NORMAL)
                task_id  = get_queue().submit(goal=args.get("goal", ""), priority=priority, speak=self.speak)
                result   = f"Task started (ID: {task_id})."

            elif name == "web_search":
                r = await loop.run_in_executor(None, lambda: web_search_action(parameters=args, player=self.ui))
                result = r or "Done."

            elif name == "computer_control":
                r = await loop.run_in_executor(None, lambda: computer_control(parameters=args, player=self.ui))
                result = r or "Done."

            elif name == "game_updater":
                r = await loop.run_in_executor(None, lambda: game_updater(parameters=args, player=self.ui, speak=self.speak))
                result = r or "Done."

            elif name == "flight_finder":
                r = await loop.run_in_executor(None, lambda: flight_finder(parameters=args, player=self.ui))
                result = r or "Done."
            elif name in ("shutdown_jarvis", "shutdown_assistant"):
                self.ui.write_log("SYS: Shutdown requested.")
                self.speak("Goodbye, sir.")

                def _shutdown():
                    import time, sys, os
                    time.sleep(1)
                    os._exit(0)

                threading.Thread(target=_shutdown, daemon=True).start()
                result = f"{get_assistant_name()} shutdown initiated."
            elif name == "rename_assistant":
                new_name = (args.get("new_name") or "SODIUM").strip()
                if new_name:
                    set_assistant_name(new_name)
                    if hasattr(self.ui, "set_assistant_name"):
                        self.ui.set_assistant_name(new_name)
                    self.ui.write_log(f"SYS: Assistant renamed to {new_name}.")
                    result = f"Assistant successfully renamed to {new_name}."
                else:
                    result = "Invalid assistant name provided."
            elif name in ("create_presentation", "run_complex_task", "create_word_document", "create_excel_workbook", "create_code_project", "create_code_file", "coding_task"):
                from agent.task_orchestrator import get_task_orchestrator
                orch = get_task_orchestrator()
                if name == "create_word_document":
                    topic = args.get("topic") or "Technical Report"
                    p_count = args.get("page_count", 4)
                    style = args.get("style", "professional")
                    task_text = f"Create a {p_count}-page Word document about {topic} with style {style}."
                elif name == "create_excel_workbook":
                    topic = args.get("topic") or "Data Spreadsheet"
                    style = args.get("style", "academic")
                    task_text = f"Create an Excel spreadsheet for {topic} with style {style}."
                elif name == "create_code_file":
                    topic = args.get("topic") or args.get("file_path") or "lab program"
                    lang = args.get("language") or "c"
                    task_text = f"Create a {lang} program to {topic}"
                elif name == "create_code_project":
                    pname = args.get("name") or "lab_project"
                    lang = args.get("language") or "c"
                    task_text = f"Create a {lang} project {pname}"
                else:
                    task_text = args.get("task_description") or args.get("topic") or "Create a presentation"
                    if "slide_count" in args and "slides" not in task_text.lower():
                        task_text = f"Create a {args.get('slide_count')}-slide presentation about {task_text}"

                res = await loop.run_in_executor(
                    None,
                    lambda: orch.run_task(
                        user_request=task_text,
                        speak_cb=self.speak,
                        log_cb=self.ui.write_log,
                        allow_network=True
                    )
                )
                result = res.get("message", "Task completed.")
            elif name == "open_in_powerpoint":
                from actions.presentation_engine import get_presentation_manager
                mgr = get_presentation_manager()
                res = await loop.run_in_executor(
                    None,
                    lambda: mgr.open_in_powerpoint(args.get("file_path", ""))
                )
                result = res.get("message") or res.get("error") or "Opened in PowerPoint."
            elif name == "open_in_word":
                from specialists.document_engine import get_document_manager
                mgr = get_document_manager()
                res = await loop.run_in_executor(
                    None,
                    lambda: mgr.open_in_word(args.get("file_path", ""))
                )
                result = res.get("message") or res.get("error") or "Opened in Word."
            elif name == "open_in_excel":
                from specialists.spreadsheet_engine import get_spreadsheet_manager
                mgr = get_spreadsheet_manager()
                res = await loop.run_in_executor(
                    None,
                    lambda: mgr.open_in_excel(args.get("file_path", ""))
                )
                result = res.get("message") or res.get("error") or "Opened in Excel."
            elif name in ("open_project_in_vscode", "open_in_vscode"):
                from specialists.coding_engine import get_coding_manager
                mgr = get_coding_manager()
                res = await loop.run_in_executor(
                    None,
                    lambda: mgr.open_project_in_vscode(args.get("project_path") or args.get("file_path", ""))
                )
                result = res.message or "Opened in VS Code."
            elif name == "open_file_in_vscode":
                from specialists.coding_engine import get_coding_manager
                mgr = get_coding_manager()
                res = await loop.run_in_executor(
                    None,
                    lambda: mgr.open_file_in_vscode(args.get("file_path", ""), line=args.get("line"))
                )
                result = res.message or "Opened file in VS Code."

            else:
                result = f"Unknown tool: {name}"

        except Exception as e:
            result = f"Tool '{name}' failed: {e}"
            traceback.print_exc()
            self.speak_error(name, e)

        if not self.ui.muted:
            self.ui.set_state("LISTENING")

        print(f"[JARVIS] 📤 {name} → {str(result)[:80]}")

        return types.FunctionResponse(
            id=fc.id, name=name,
            response={"result": result}
        )

    async def _send_realtime(self):
        while True:
            msg = await self.out_queue.get()
            await self.session.send_realtime_input(media=msg)

    async def _listen_audio(self):
        print("[JARVIS] 🎤 Mic started")
        loop = asyncio.get_event_loop()

        def callback(indata, frames, time_info, status):
            with self._speaking_lock:
                jarvis_speaking = self._is_speaking
            if not jarvis_speaking and not self.ui.muted:
                data = indata.tobytes()
                loop.call_soon_threadsafe(
                    self.out_queue.put_nowait,
                    {"data": data, "mime_type": "audio/pcm"}
                )

        try:
            with sd.InputStream(
                samplerate=SEND_SAMPLE_RATE,
                channels=CHANNELS,
                dtype="int16",
                blocksize=CHUNK_SIZE,
                callback=callback,
            ):
                print("[JARVIS] 🎤 Mic stream open")
                while True:
                    await asyncio.sleep(0.1)
        except Exception as e:
            print(f"[JARVIS] ❌ Mic: {e}")
            raise

    async def _receive_audio(self):
        print("[JARVIS] 👂 Recv started")
        out_buf, in_buf = [], []

        try:
            while True:
                async for response in self.session.receive():

                    if response.data:
                        self.audio_in_queue.put_nowait(response.data)

                    if response.server_content:
                        sc = response.server_content

                        if sc.output_transcription and sc.output_transcription.text:
                            self.set_speaking(True)
                            txt = sc.output_transcription.text.strip()
                            if txt:
                                out_buf.append(txt)

                        if sc.input_transcription and sc.input_transcription.text:
                            txt = sc.input_transcription.text.strip()
                            if txt:
                                in_buf.append(txt)

                        if sc.turn_complete:
                            self.set_speaking(False)

                            full_in = " ".join(in_buf).strip()
                            if full_in:
                                self.ui.write_log(f"You: {full_in}")
                            in_buf = []

                            full_out = " ".join(out_buf).strip()
                            if full_out:
                                self.ui.write_log(f"{get_assistant_name()}: {full_out}")
                            out_buf = []

                            if full_in and len(full_in) > 5:
                                threading.Thread(
                                    target=_update_memory_async,
                                    args=(full_in, full_out),
                                    daemon=True
                                ).start()

                    if response.tool_call:
                        fn_responses = []
                        for fc in response.tool_call.function_calls:
                            print(f"[JARVIS] 📞 {fc.name}")
                            fr = await self._execute_tool(fc)
                            fn_responses.append(fr)
                        await self.session.send_tool_response(
                            function_responses=fn_responses
                        )

        except Exception as e:
            print(f"[JARVIS] ❌ Recv: {e}")
            traceback.print_exc()
            raise

    async def _play_audio(self):
        print("[JARVIS] 🔊 Play started")
        loop = asyncio.get_event_loop()

        stream = sd.RawOutputStream(
            samplerate=RECEIVE_SAMPLE_RATE,
            channels=CHANNELS,
            dtype="int16",
            blocksize=CHUNK_SIZE,
        )
        stream.start()
        try:
            while True:
                chunk = await self.audio_in_queue.get()
                self.set_speaking(True)
                await asyncio.to_thread(stream.write, chunk)
        except Exception as e:
            print(f"[JARVIS] ❌ Play: {e}")
            raise
        finally:
            self.set_speaking(False)
            stream.stop()
            stream.close()

    async def run(self):
        client = genai.Client(
            api_key=_get_api_key(),
            http_options={"api_version": "v1beta"}
        )

        while True:
            # If router is explicitly set to OFFLINE mode
            if self.router.mode.value == "offline":
                self.session = None
                self._start_offline_voice_loop()
                self.ui.set_state("LISTENING")
                self.ui.write_log("SYS: Offline Mode active (Ollama/Qwen2.5:3b + Local TTS).")
                while self.router.mode.value == "offline":
                    await asyncio.sleep(1)
                self._stop_offline_voice_loop()
                continue

            try:
                print("[JARVIS] 🔌 Connecting to Gemini Live...")
                self.ui.set_state("THINKING")
                config = self._build_config()

                async with (
                    client.aio.live.connect(model=LIVE_MODEL, config=config) as session,
                    asyncio.TaskGroup() as tg,
                ):
                    self.session        = session
                    self._stop_offline_voice_loop()
                    self._loop          = asyncio.get_event_loop()
                    self.audio_in_queue = asyncio.Queue()
                    self.out_queue      = asyncio.Queue(maxsize=10)

                    print(f"[{get_assistant_name()}] ✅ Connected.")
                    self.ui.set_state("LISTENING")
                    self.ui.write_log(f"SYS: {get_assistant_name()} online (Gemini Live).")

                    tg.create_task(self._send_realtime())
                    tg.create_task(self._listen_audio())
                    tg.create_task(self._receive_audio())
                    tg.create_task(self._play_audio())
                    
            except Exception as e:
                self.session = None
                print(f"[{get_assistant_name()}] ⚠️ Gemini Live unavailable: {e}")
                self.ui.set_state("LISTENING")
                self._start_offline_voice_loop()
                if self.local_engine.llm.is_available():
                    self.ui.write_log("SYS: Offline Mode active (Ollama/Qwen2.5:3b + Local TTS).")
                else:
                    self.ui.write_log("SYS: Reconnecting in background...")

            self.session = None
            self.set_speaking(False)
            self._start_offline_voice_loop()
            print(f"[{get_assistant_name()}] 🔄 Retrying connection in 5s (Local engine ready)...")
            await asyncio.sleep(5)

SodiumLive = JarvisLive

def main():
    ui = SodiumUI("face.png")

    def runner():
        ui.wait_for_api_key()
        assistant = SodiumLive(ui)
        try:
            asyncio.run(assistant.run())
        except KeyboardInterrupt:
            print("\n🔴 Shutting down...")

    threading.Thread(target=runner, daemon=True).start()
    ui.root.mainloop()


if __name__ == "__main__":
    main()