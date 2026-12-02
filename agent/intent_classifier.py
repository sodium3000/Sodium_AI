"""
agent/intent_classifier.py — Fast Task Intent & Complexity Classification Engine

Prevents unnecessary latency by splitting requests into:
- SIMPLE: Single-action direct tools (e.g., 'Open Notepad', 'Mute volume', 'Weather in Tokyo')
- COMPLEX: Multi-step workflows requiring Planning, Execution, and Verification (e.g., 'Create a 6-slide PowerPoint about oceans')
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum
from typing import Optional, Dict, Any


class TaskComplexity(Enum):
    SIMPLE = "simple"
    COMPLEX = "complex"


@dataclass
class IntentClassification:
    complexity: TaskComplexity
    category: str                     # 'presentation', 'app_control', 'settings', 'search', 'general'
    confidence: float
    detected_requirements: Dict[str, Any]
    direct_tool: Optional[str] = None
    direct_args: Optional[Dict[str, Any]] = None


class IntentClassifier:
    """
    Sub-millisecond rule-based classifier with optional LLM fallback for ambiguous goals.
    """

    PRESENTATION_PATTERNS = [
        r"(?:create|make|generate|build|prepare)\s+(?:a\s+)?(\d+)?[- ]?(?:slide|page)?\s*(?:powerpoint|presentation|ppt|pptx|slides)",
        r"(?:powerpoint|presentation|slides?)\s+(?:about|on|regarding)\s+(.+)",
        r"create\s+(?:a\s+)?presentation",
    ]

    ONLINE_BROWSER_PATTERNS = [
        (r"(?:open|go\s+to|launch)\s+youtube\s+(?:and|then)\s+(?:search(?:\s+for)?|look\s+up|find)\s+(.+)", "youtube_video", lambda m: {"action": "search", "query": m.group(1).strip()}),
        (r"(?:open|go\s+to|launch)\s+youtube\s+(?:and|then)\s+(?:play|watch)\s+(.+)", "youtube_video", lambda m: {"action": "play", "query": m.group(1).strip()}),
        (r"(?:play|put on|start|watch)\s+(.+?)\s+(?:on|in)\s+youtube", "youtube_video", lambda m: {"action": "play", "query": m.group(1).strip()}),
        (r"(?:search\s+youtube\s+for|search\s+on\s+youtube\s+for|look\s+up\s+on\s+youtube)\s+(.+)", "youtube_video", lambda m: {"action": "search", "query": m.group(1).strip()}),
        (r"(?:search(?:\s+for)?|look\s+up)\s+(.+?)\s+(?:on|in)\s+youtube", "youtube_video", lambda m: {"action": "search", "query": m.group(1).strip()}),
        (r"^(?:open|go\s+to|launch)\s+youtube$", "browser_control", lambda m: {"action": "go_to", "url": "youtube.com"}),
        (r"(?:open|launch)\s+(?:chrome|google|the\s+browser|browser)\s+(?:and|then)\s+(?:search(?:\s+for)?|look\s+up|google)\s+(.+)", "browser_control", lambda m: {"action": "search", "query": m.group(1).strip()}),
        (r"^(?:search\s+google\s+for|google\s+search\s+for|search\s+(?:the\s+)?web\s+for|search\s+online\s+for)\s+(.+)", "browser_control", lambda m: {"action": "search", "query": m.group(1).strip()}),
        (r"^(?:search\s+for|look\s+up)\s+(.+?)\s+(?:online|on\s+(?:the\s+)?web|on\s+google|in\s+chrome)$", "browser_control", lambda m: {"action": "search", "query": m.group(1).strip()}),
        (r"^(?:go\s+to|navigate\s+to)\s+(?:the\s+)?(?:official\s+)?(.+?)(?:\s+website|\s+site)$", "browser_control", lambda m: {"action": "go_to", "url": m.group(1).strip()}),
        (r"^(?:open\s+this\s+website|open\s+website)\s*(.+)?$", "browser_control", lambda m: {"action": "go_to", "url": (m.group(1) or "").strip()}),
    ]

    SIMPLE_PATTERNS = [
        (r"^(?:open|launch|start)\s+(.+)$", "open_app", lambda m: {"app_name": m.group(1).strip()}),
        (r"^(?:close|quit|exit)\s+(?:everything\s+(?:except|but)\s+(?:yourself|itself|sodium|you|this)|all\s+(?:other\s+)?(?:windows|apps)\s*(?:except|but)?\s*(?:yourself|itself|sodium|you)?|everything\s+else|all\s+other\s+(?:windows|apps))$", "computer_settings", lambda m: {"action": "close_all_except_self"}),
        (r"^(?:close|quit|exit)\s+(.+)$", "computer_settings", lambda m: {"action": "close_window", "target": m.group(1).strip()}),
        (r"^(?:mute|unmute)$", "computer_settings", lambda m: {"action": m.group(0).lower()}),
        (r"^(?:set\s+volume|volume\s+to)\s+(\d+)", "computer_settings", lambda m: {"action": "set_volume", "value": m.group(1)}),
        (r"^(?:take\s+a\s+)?screenshot$", "computer_settings", lambda m: {"action": "screenshot"}),
        (r"^(?:what(?:'s| is) the )?weather(?: in (.+))?$", "weather_report", lambda m: {"city": (m.group(1) or "").strip()}),
    ]

    COMBINED_WORKFLOW_PATTERNS = [
        r"(?:report.*powerpoint|word.*powerpoint|report.*presentation|word.*presentation|excel.*report.*powerpoint|excel.*word.*presentation|excel.*word.*powerpoint|spreadsheet.*report.*presentation)",
        r"(?:create.*(?:word|report).*and.*(?:powerpoint|presentation|slides))",
        r"(?:create.*(?:excel|spreadsheet).*and.*(?:word|report))",
        r"(?:take.*(?:excel|data).*analyze.*(?:report|word).*summarize.*(?:powerpoint|presentation))",
    ]

    WORD_DOCUMENT_PATTERNS = [
        r"(?:create|make|generate|build|write|prepare)\s+(?:a\s+|an\s+)?(?:[a-z-]+\s+)*?(\d+)?[- ]?(?:page|section)?\s*(?:word\s+document|word\s+doc|word\s+file|word\s+report|docx|technical\s+report|engineering\s+report|college\s+report|lab\s+report|project\s+report|report|formal\s+letter|resume|cv)",
        r"(?:word\s+document|word\s+report|docx)\s+(?:about|on|regarding)\s+(.+)",
        r"create\s+(?:a\s+)?(?:word\s+doc|report\s+about|report\s+on)",
        r"(?:create|generate|write)\s+(?:a\s+)?(?:resume|curriculum\s+vitae)",
        r"(?:create|generate|write)\s+(?:a\s+)?cover\s+letter",
    ]

    WORD_EDIT_PATTERNS = [
        r"(?:add|insert|append)\s+(?:a\s+)?(?:conclusion|abstract|summary|table|section|references?|image|figure|page\s+numbers?)\s+(?:to|in|into)\s+(?:this\s+)?(?:word\s+doc|report|document)",
        r"(?:format|reformat|fix\s+formatting\s+in)\s+(?:this\s+)?(?:word\s+doc|report|document)",
        r"(?:make\s+all\s+section\s+headings\s+consistent)",
    ]

    EXCEL_SPREADSHEET_PATTERNS = [
        r"(?:create|make|generate|build|prepare)\s+(?:an?\s+)?(?:excel|spreadsheet|xlsx|workbook|sheet)\s+(?:for|about|with|of)?\s*(.*)",
        r"(?:create|make|generate|track)\s+(?:an?\s+)?(?:attendance\s+(?:sheet|tracker)|marksheet|grade\s+sheet|sensor\s+data\s+(?:sheet|spreadsheet)|budget\s+(?:sheet|tracker)|inventory\s+(?:sheet|tracker)|expense\s+tracker)",
        r"(?:excel|spreadsheet)\s+(?:about|on|for)\s+(.+)",
    ]

    EXCEL_EDIT_OR_ANALYZE_PATTERNS = [
        r"(?:analyze|examine|summarize)\s+(?:this\s+)?(?:excel|spreadsheet|dataset|sheet|marks\s+spreadsheet|data)",
        r"(?:calculate|compute)\s+(?:the\s+)?(?:average|mean|total|sum|percentage)\s+(?:marks|values|scores|data)",
        r"(?:add|insert)\s+(?:a\s+)?(?:chart|graph|formula|percentage\s+column|summary\s+sheet)\s+(?:to|in|into)\s+(?:this\s+)?(?:excel|spreadsheet)",
        r"(?:highlight|flag)\s+(?:students?|rows?|cells?|values?)\s+(?:who\s+failed|below|above)",
        r"(?:clean|format)\s+(?:this\s+)?(?:excel|spreadsheet)",
    ]

    # =====================================================================
    # PHASE 9: CODING SPECIALIST PATTERNS
    # =====================================================================

    CODING_PIPELINE_PATTERNS = [
        r"(?:create.*(?:c|python|cpp|arduino|code).*and.*(?:compile|run|test|vscode|vs\s*code|explain))",
        r"(?:create.*program.*(?:compile.*run|test.*explain|run.*open))",
        r"(?:find.*compilation\s+error.*fix.*compile)",
        r"(?:fix.*compilation\s+error.*compile)",
    ]

    CODING_CREATION_PATTERNS = [
        r"(?:create|write|build|generate|make)\s+(?:a\s+|an\s+)?(?:clean\s+)?(c|c\+\+|cpp|python|py|arduino|ino)\s+(?:program|script|sketch|code|project)\s+(?:to|that|for)\s+(.+)",
        r"(?:create|write|build|generate|make)\s+(?:a\s+|an\s+)?(?:clean\s+)?(?:menu-driven\s+)?(c|c\+\+|cpp|python|py|arduino|ino)\s+(?:program|script|sketch|code|project)\s+(?:for\s+my\s+lab|about\s+.+|to\s+.+)",
        r"(?:create|write|build|generate|make)\s+(?:a\s+|an\s+)?(?:arduino\s+sketch|arduino\s+program)\s+(?:that|to|for)\s+(.+)",
        r"(?:convert\s+this\s+c\s+program\s+to\s+python)",
    ]

    CODING_SIMPLE_COMMANDS = [
        (r"^(?:open|launch)\s+(?:my\s+)?(?:lab\s+)?(?:project\s+)?(?:in\s+)?(?:vs\s*code|vscode)$", "open_project_in_vscode", lambda m: {}),
        (r"^(?:open|launch)\s+project\s+in\s+(?:vs\s*code|vscode)$", "open_project_in_vscode", lambda m: {}),
        (r"^(?:open|launch)\s+(.+?)\s+in\s+(?:vs\s*code|vscode)$", "open_file_in_vscode", lambda m: {"file_path": m.group(1).strip()}),
        (r"^(?:compile|build)\s+(?:it|this|code|program)$", "compile_code", lambda m: {}),
        (r"^(?:compile|build)\s+(.+)$", "compile_code", lambda m: {"file_path": m.group(1).strip()}),
        (r"^(?:run|execute)\s+(?:it|this|code|program)$", "run_code", lambda m: {}),
        (r"^(?:run|execute)\s+(.+)$", "run_code", lambda m: {"file_path": m.group(1).strip()}),
        (r"^(?:explain|describe)\s+(?:this\s+)?(?:code|program|file)(?:\s+for\s+my\s+(?:lab\s+)?viva)?$", "explain_code", lambda m: {"level": "beginner_viva"}),
        (r"^(?:find\s+the\s+bug|check\s+errors?|analyze\s+code)\s*(?:in\s+this\s+code)?$", "analyze_code", lambda m: {}),
        (r"^(?:format|reformat)\s+(?:this\s+)?(?:code|file)$", "format_code", lambda m: {}),
    ]

    # =====================================================================
    # PHASE 10: SYSTEM CONTROL PATTERNS
    # =====================================================================

    SYSTEM_CONTROL_DIRECT_COMMANDS = [
        # Volume
        (r"^(?:set\s+(?:my\s+)?volume\s+(?:to\s+)?|volume\s+to\s+|put\s+volume\s+at\s+)(\d+)(?:\s*(?:%|percent))?$", "set_volume", lambda m: {"percentage": int(m.group(1))}),
        (r"^(?:increase\s+(?:the\s+)?volume\s+by|raise\s+volume\s+by|turn\s+up\s+volume\s+by)\s+(\d+)(?:\s*(?:%|percent))?$", "change_volume", lambda m: {"delta": int(m.group(1))}),
        (r"^(?:increase\s+(?:the\s+)?volume|volume\s+up|turn\s+up\s+the\s+volume|make\s+it\s+louder|louder)$", "change_volume", lambda m: {"delta": 10}),
        (r"^(?:lower\s+(?:the\s+)?volume\s+by|decrease\s+(?:the\s+)?volume\s+by|turn\s+down\s+(?:the\s+)?volume\s+by)\s+(\d+)(?:\s*(?:%|percent))?$", "change_volume", lambda m: {"delta": -int(m.group(1))}),
        (r"^(?:lower\s+(?:the\s+)?volume|decrease\s+(?:the\s+)?volume|turn\s+down\s+(?:the\s+)?volume|make\s+it\s+quieter|quieter)$", "change_volume", lambda m: {"delta": -10}),
        (r"^(?:what(?:'s| is)\s+(?:my\s+|the\s+)?volume(?:\s*level)?\??|how\s+loud\s+is\s+it\??)$", "get_volume", lambda m: {}),
        (r"^(?:mute(?:\s+(?:my\s+|the\s+)?(?:volume|sound|audio|computer|pc|laptop))?)$", "mute_volume", lambda m: {}),
        (r"^(?:unmute(?:\s+(?:my\s+|the\s+)?(?:volume|sound|audio|computer|pc|laptop))?)$", "unmute_volume", lambda m: {}),
        (r"^(?:toggle\s+(?:volume\s+)?mute)$", "toggle_mute", lambda m: {}),

        # Brightness
        (r"^(?:set\s+(?:(?:the|my)\s+)?(?:display\s+|screen\s+)?brightness\s+(?:to\s+)?|brightness\s+to\s+)(\d+)(?:\s*(?:%|percent))?[.?!]?$", "set_brightness", lambda m: {"percentage": int(m.group(1))}),
        (r"^(?:increase\s+(?:(?:the|my)\s+)?(?:display\s+|screen\s+)?brightness\s+by)\s+(\d+)(?:\s*(?:%|percent))?[.?!]?$", "change_brightness", lambda m: {"delta": int(m.group(1))}),
        (r"^(?:increase\s+(?:(?:the|my)\s+)?(?:display\s+|screen\s+)?brightness|make\s+(?:the\s+)?screen\s+brighter|brighter)[.?!]?$", "change_brightness", lambda m: {"delta": 10}),
        (r"^(?:decrease\s+(?:(?:the|my)\s+)?(?:display\s+|screen\s+)?brightness\s+by|lower\s+brightness\s+by)\s+(\d+)(?:\s*(?:%|percent))?[.?!]?$", "change_brightness", lambda m: {"delta": -int(m.group(1))}),
        (r"^(?:decrease\s+(?:(?:the|my)\s+)?(?:display\s+|screen\s+)?brightness|lower\s+brightness|turn\s+the\s+brightness\s+down|turn\s+down\s+(?:the\s+)?brightness|my\s+screen\s+is\s+too\s+bright|dim\s+screen)[.?!]?$", "change_brightness", lambda m: {"delta": -10}),
        (r"^(?:what(?:'s| is)\s+(?:my\s+|the\s+)?(?:display\s+|screen\s+)?brightness\??)[.?!]?$", "get_brightness", lambda m: {}),

        # Night Light
        (r"^(?:turn\s+on\s+night\s+light|switch\s+on\s+night\s+light|enable\s+night\s+light|turn\s+night\s+light\s+on|switch\s+on\s+night\s+mode|night\s+mode\s+on)[.?!]?$", "set_night_light", lambda m: {"enabled": True}),
        (r"^(?:turn\s+off\s+night\s+light|switch\s+off\s+night\s+light|disable\s+night\s+light|turn\s+night\s+light\s+off|switch\s+off\s+night\s+mode|night\s+mode\s+off)[.?!]?$", "set_night_light", lambda m: {"enabled": False}),
        (r"^(?:toggle\s+night\s+light)[.?!]?$", "toggle_night_light", lambda m: {}),
        (r"^(?:is\s+night\s+light\s+(?:on|enabled)\??|night\s+light\s+status\??|what(?:'s| is)\s+(?:the\s+)?night\s+light\s+status\??)[.?!]?$", "get_night_light_status", lambda m: {}),
        (r"^(?:set\s+night\s+light\s+strength\s+(?:to\s+)?|night\s+light\s+strength\s+to\s+)(\d+)(?:\s*(?:%|percent))?[.?!]?$", "set_night_light_strength", lambda m: {"strength": int(m.group(1))}),

        # Dark Mode / Light Mode
        (r"^(?:turn\s+on\s+dark\s+mode|turn\s+dark\s+mode\s+on|switch\s+to\s+dark\s+mode|enable\s+dark\s+mode|make\s+windows\s+dark|set\s+dark\s+mode|dark\s+mode\s+on)[.?!]?$", "set_dark_mode", lambda m: {"enabled": True}),
        (r"^(?:turn\s+off\s+dark\s+mode|turn\s+dark\s+mode\s+off|switch\s+to\s+light\s+mode|enable\s+light\s+mode|turn\s+on\s+light\s+mode|turn\s+light\s+mode\s+on|make\s+windows\s+light|set\s+light\s+mode|dark\s+mode\s+off|light\s+mode\s+on)[.?!]?$", "set_dark_mode", lambda m: {"enabled": False}),
        (r"^(?:toggle\s+dark\s+mode|toggle\s+theme|toggle\s+light\s+mode)[.?!]?$", "toggle_dark_mode", lambda m: {}),
        (r"^(?:is\s+dark\s+mode\s+(?:on|enabled)|what\s+theme\s+is\s+windows\s+using|what(?:'s|\s+is)\s+(?:the\s+|my\s+)?(?:current\s+)?theme|get\s+dark\s+mode\s+status|current\s+theme|theme\s+status)[.?!]?$", "get_dark_mode_status", lambda m: {}),

        # Battery / Power
        (r"^(?:what(?:'s| is)\s+(?:my\s+)?battery(?:\s+level|\s+percentage|\s+status)?\??|check\s+battery)$", "get_battery_status", lambda m: {}),
        (r"^(?:switch\s+to\s+|set\s+power\s+mode\s+to\s+|use\s+)(balanced|best\s+performance|better\s+performance|high\s+performance|power\s+saver|battery\s+saver)(?:\s+mode)?$", "set_power_mode", lambda m: {"mode": m.group(1).strip()}),

        # Audio Devices
        (r"^(?:what\s+audio\s+device\s+am\s+i\s+using\??|what(?:'s| is)\s+(?:my\s+)?default\s+audio\s+device\??)$", "get_default_audio_device", lambda m: {}),
        (r"^(?:show\s+(?:my\s+)?speakers|what\s+audio\s+devices\s+are\s+connected\??|list\s+audio\s+devices)$", "get_audio_devices", lambda m: {}),
        (r"^(?:switch\s+to\s+(?:my\s+)?headphones|switch\s+audio\s+to\s+(.+))$", "set_default_audio_device", lambda m: {"device": m.group(1).strip() if m.lastindex else "headphones"}),

        # Microphone
        (r"^(?:mute\s+(?:my\s+|the\s+)?(?:microphone|mic)|can\s+you\s+mute\s+me\??)$", "mute_microphone", lambda m: {}),
        (r"^(?:unmute\s+(?:my\s+|the\s+)?(?:microphone|mic))$", "unmute_microphone", lambda m: {}),
        (r"^(?:toggle\s+(?:my\s+|the\s+)?(?:microphone|mic)\s+mute)$", "toggle_microphone_mute", lambda m: {}),
        (r"^(?:set\s+(?:my\s+|the\s+)?(?:microphone|mic)\s+volume\s+(?:to\s+)?|mic\s+volume\s+to\s+)(\d+)(?:\s*(?:%|percent))?$", "set_microphone_volume", lambda m: {"percentage": int(m.group(1))}),
        (r"^(?:is\s+(?:my\s+|the\s+)?microphone\s+muted\??|mic(?:rophone)?\s+status\??|what(?:'s| is)\s+(?:my\s+|the\s+)?mic\s+volume\??)$", "get_microphone_status", lambda m: {}),

        # Display Information
        (r"^(?:what\s+resolution\s+am\s+i\s+using\??|what(?:'s| is)\s+(?:my\s+)?(?:screen\s+)?resolution\??|what\s+monitors\s+are\s+connected\??|how\s+many\s+monitors\s+are\s+connected\??)$", "get_display_info", lambda m: {}),
        (r"^(?:set\s+resolution\s+(?:to\s+)?|resolution\s+to\s+)(\d+)\s*[xX]\s*(\d+)$", "set_resolution", lambda m: {"width": int(m.group(1)), "height": int(m.group(2))}),
        (r"^(?:set\s+refresh\s+rate\s+(?:to\s+)?|refresh\s+rate\s+to\s+)(\d+)\s*(?:hz)?$", "set_refresh_rate", lambda m: {"hz": int(m.group(1))}),

        # Keyboard Brightness
        (r"^(?:what(?:'s| is)\s+(?:my\s+)?keyboard\s+brightness\??|get\s+keyboard\s+brightness)$", "get_keyboard_brightness", lambda m: {}),
        (r"^(?:set\s+keyboard\s+brightness\s+(?:to\s+)?|keyboard\s+brightness\s+to\s+)(\d+)$", "set_keyboard_brightness", lambda m: {"level": int(m.group(1))}),

        # Bluetooth
        (r"^(?:what(?:'s| is)\s+(?:my\s+|the\s+)?bluetooth\s+status\??|is\s+bluetooth\s+(?:on|enabled)\??|bluetooth\s+status\??|check\s+bluetooth)[.?!]?$", "get_bluetooth_status", lambda m: {}),
        (r"^(?:turn\s+on\s+bluetooth|enable\s+bluetooth|switch\s+on\s+bluetooth|turn\s+bluetooth\s+on|bluetooth\s+on)[.?!]?$", "enable_bluetooth", lambda m: {}),
        (r"^(?:turn\s+off\s+bluetooth|disable\s+bluetooth|switch\s+off\s+bluetooth|turn\s+bluetooth\s+off|bluetooth\s+off)[.?!]?$", "disable_bluetooth", lambda m: {}),
        (r"^(?:list\s+(?:paired\s+)?bluetooth\s+devices|show\s+bluetooth\s+devices|what\s+bluetooth\s+devices\s+are\s+paired\??|get\s+bluetooth\s+devices)[.?!]?$", "get_bluetooth_devices", lambda m: {}),
        (r"^(?:open\s+bluetooth\s+settings|show\s+bluetooth\s+settings)[.?!]?$", "open_bluetooth_settings", lambda m: {}),
        (r"^(?:connect\s+to\s+(?:my\s+|the\s+)?bluetooth\s+(.+)|connect\s+bluetooth\s+(?:device\s+)?(.+)|connect\s+to\s+(?:my\s+|the\s+)?(?!wifi\b|wi-fi\b|internet\b|network\b)(.+))[.?!]?$", "connect_bluetooth_device", lambda m: {"device_name": re.sub(r"^(?:from\s+|to\s+)", "", (m.group(1) or m.group(2) or m.group(3))).strip()}),
        (r"^(?:disconnect\s+(?:from\s+)?(?:my\s+|the\s+)?bluetooth\s+(.+)|disconnect\s+bluetooth\s+(?:device\s+)?(.+)|disconnect\s+(?:from\s+)?(?:my\s+|the\s+)?(?!wifi\b|wi-fi\b|internet\b|network\b)(.+))[.?!]?$", "disconnect_bluetooth_device", lambda m: {"device_name": re.sub(r"^(?:from\s+|to\s+)", "", (m.group(1) or m.group(2) or m.group(3))).strip()}),

        # Overall Status
        (r"^(?:(?:give\s+me\s+(?:my\s+|the\s+)?|get\s+(?:the\s+)?|what(?:'s| is)\s+(?:my\s+|the\s+)?)system\s+status\??|system\s+status)$", "get_system_status", lambda m: {}),
    ]


    @classmethod
    def classify(cls, user_text: str) -> IntentClassification:
        clean = (user_text or "").strip()
        lower = clean.lower()

        # 1. Check for Combined / Multi-Artifact Workflows (Word + Excel + PPT, etc.)
        for pat in cls.COMBINED_WORKFLOW_PATTERNS:
            if re.search(pat, lower):
                topic_match = re.search(r"(?:about|on|regarding)\s+([^,.]+)", lower)
                topic = topic_match.group(1).strip() if topic_match else "the requested data and subject"
                slide_count_m = re.search(r"(\d+)\s*[- ]?slides?", lower)
                slide_count = int(slide_count_m.group(1)) if slide_count_m else 6

                return IntentClassification(
                    complexity=TaskComplexity.COMPLEX,
                    category="combined_workflow",
                    confidence=0.99,
                    detected_requirements={
                        "topic": topic,
                        "slide_count": slide_count,
                        "has_word": True,
                        "has_excel": ("excel" in lower or "data" in lower or "sensor" in lower or "spreadsheet" in lower),
                        "has_ppt": ("powerpoint" in lower or "slide" in lower or "presentation" in lower),
                        "original_prompt": clean,
                    }
                )

        # 2. Check for Complex Presentation Creation
        for pat in cls.PRESENTATION_PATTERNS:
            match = re.search(pat, lower)
            if match:
                # Extract slide count if mentioned
                count_match = re.search(r"(\d+)\s*[- ]?slides?", lower)
                slide_count = int(count_match.group(1)) if count_match else 6

                # Extract topic
                topic_match = re.search(r"(?:about|on|regarding)\s+([^,.]+)", lower)
                topic = topic_match.group(1).strip() if topic_match else "the requested topic"
                topic = re.sub(r"\bwith\b.*$", "", topic).strip()

                # Extract design style preference
                style = "clean_professional"
                if "ocean" in lower or "sea" in lower or "marine" in lower:
                    style = "ocean_blue"
                elif "dark" in lower or "modern" in lower:
                    style = "dark_modern"
                elif "minimal" in lower or "school" in lower:
                    style = "minimal_academic"

                requires_images = ("picture" in lower or "image" in lower or "photo" in lower or "visual" in lower)

                return IntentClassification(
                    complexity=TaskComplexity.COMPLEX,
                    category="presentation",
                    confidence=0.98,
                    detected_requirements={
                        "slide_count": slide_count,
                        "topic": topic,
                        "style": style,
                        "requires_images": requires_images or True,  # Default to true for presentation polish
                        "original_prompt": clean,
                    }
                )

        # 3. Check for Word Document Editing
        for pat in cls.WORD_EDIT_PATTERNS:
            if re.search(pat, lower):
                return IntentClassification(
                    complexity=TaskComplexity.COMPLEX,
                    category="word_edit",
                    confidence=0.97,
                    detected_requirements={
                        "original_prompt": clean,
                    }
                )

        # 4. Check for Word Document Creation
        for pat in cls.WORD_DOCUMENT_PATTERNS:
            match = re.search(pat, lower)
            if match:
                page_match = re.search(r"(\d+)\s*[- ]?pages?", lower)
                page_count = int(page_match.group(1)) if page_match else 4

                topic_match = re.search(r"(?:about|on|regarding)\s+([^,.]+)", lower)
                topic = topic_match.group(1).strip() if topic_match else ""
                if not topic:
                    topic = re.sub(r"^(?:create|make|generate|build|write|prepare)\s+(?:a\s+)?(?:\d+[- ]?page\s+)?(?:word\s+(?:doc|document|report)|technical\s+report|engineering\s+report|report)\s*(?:for)?", "", clean, flags=re.I).strip()
                if not topic:
                    topic = "Professional Technical Report"

                # Style selection
                style = "professional"
                if "engineer" in lower or "tech" in lower or "iot" in lower or "sensor" in lower:
                    style = "engineering"
                elif "acad" in lower or "college" in lower or "school" in lower or "research" in lower or "lab" in lower:
                    style = "academic"
                elif "resume" in lower or "cv" in lower:
                    style = "resume"
                elif "minimal" in lower:
                    style = "minimal"
                elif "report" in lower:
                    style = "report"

                requires_images = ("picture" in lower or "image" in lower or "figure" in lower or "photo" in lower)
                requires_tables = ("table" in lower or "results" in lower or "metric" in lower or "matrix" in lower)

                return IntentClassification(
                    complexity=TaskComplexity.COMPLEX,
                    category="word_document",
                    confidence=0.98,
                    detected_requirements={
                        "topic": topic,
                        "page_count": page_count,
                        "style": style,
                        "requires_images": requires_images,
                        "requires_tables": requires_tables or True,
                        "original_prompt": clean,
                    }
                )

        # 5. Check for Excel Spreadsheet Analysis or Editing
        for pat in cls.EXCEL_EDIT_OR_ANALYZE_PATTERNS:
            if re.search(pat, lower):
                is_analysis = any(w in lower for w in ("analyze", "examine", "summary", "stats", "clean"))
                return IntentClassification(
                    complexity=TaskComplexity.COMPLEX,
                    category="excel_analysis" if is_analysis else "excel_edit",
                    confidence=0.97,
                    detected_requirements={
                        "original_prompt": clean,
                        "requires_charts": ("chart" in lower or "graph" in lower),
                        "requires_formulas": ("formula" in lower or "average" in lower or "percentage" in lower or "total" in lower),
                    }
                )

        # 6. Check for Excel Spreadsheet Creation
        for pat in cls.EXCEL_SPREADSHEET_PATTERNS:
            match = re.search(pat, lower)
            if match:
                topic = ""
                topic_match = re.search(r"(?:for|about|of)\s+([^,.]+)", lower)
                if topic_match:
                    topic = topic_match.group(1).strip()
                else:
                    topic = re.sub(r"^(?:create|make|generate|build|prepare)\s+(?:an?\s+)?(?:excel|spreadsheet|xlsx|workbook|sheet)\s*(?:for)?", "", clean, flags=re.I).strip()
                if not topic:
                    topic = "General Data Spreadsheet"

                # Style
                style = "academic"
                if "attend" in lower:
                    style = "attendance"
                elif "mark" in lower or "grade" in lower or "score" in lower or "student" in lower:
                    style = "marksheet"
                elif "sensor" in lower or "eng" in lower:
                    style = "engineering"
                elif "budget" in lower or "finan" in lower or "expense" in lower or "cost" in lower:
                    style = "financial"
                elif "invent" in lower or "stock" in lower:
                    style = "inventory"
                elif "project" in lower or "track" in lower:
                    style = "project_tracking"

                requires_formulas = True  # Always prefer formulas for reusable spreadsheets!
                requires_charts = ("chart" in lower or "graph" in lower or "plot" in lower)
                highlight_fails = ("fail" in lower or "highlight" in lower or "flag" in lower)

                return IntentClassification(
                    complexity=TaskComplexity.COMPLEX,
                    category="excel_spreadsheet",
                    confidence=0.98,
                    detected_requirements={
                        "topic": topic,
                        "style": style,
                        "requires_formulas": requires_formulas,
                        "requires_charts": requires_charts,
                        "highlight_fails": highlight_fails,
                        "original_prompt": clean,
                    }
                )

        # 7. Check for Multi-Step Coding Pipeline (Phase 9)
        for pat in cls.CODING_PIPELINE_PATTERNS:
            if re.search(pat, lower):
                lang = "c"
                if "python" in lower or "py" in lower:
                    lang = "python"
                elif "arduino" in lower or "ino" in lower:
                    lang = "arduino"
                elif "c++" in lower or "cpp" in lower:
                    lang = "cpp"

                return IntentClassification(
                    complexity=TaskComplexity.COMPLEX,
                    category="coding_pipeline",
                    confidence=0.98,
                    detected_requirements={
                        "language": lang,
                        "original_prompt": clean,
                        "needs_compile": ("compile" in lower or "build" in lower),
                        "needs_run": ("run" in lower or "execute" in lower),
                        "needs_test": ("test" in lower),
                        "needs_vscode": ("vs code" in lower or "vscode" in lower),
                        "needs_explain": ("explain" in lower),
                        "is_debug": ("error" in lower or "fix" in lower or "bug" in lower),
                    }
                )

        # 8. Check for Standalone Code Creation (Phase 9)
        for pat in cls.CODING_CREATION_PATTERNS:
            m = re.search(pat, lower)
            if m:
                lang = "c"
                topic = clean
                if m.lastindex and m.lastindex >= 2:
                    lang = m.group(1).strip().lower()
                    topic = m.group(2).strip()
                elif "arduino" in lower:
                    lang = "arduino"
                    topic = m.group(1).strip() if m.lastindex else clean

                if lang in ("py", "python"):
                    lang = "python"
                elif lang in ("c++", "cpp"):
                    lang = "cpp"
                elif lang in ("ino", "arduino"):
                    lang = "arduino"

                return IntentClassification(
                    complexity=TaskComplexity.COMPLEX,
                    category="coding_create",
                    confidence=0.97,
                    detected_requirements={
                        "language": lang,
                        "topic": topic,
                        "original_prompt": clean,
                        "needs_compile": ("compile" in lower),
                        "needs_run": ("run" in lower),
                        "needs_vscode": ("vscode" in lower or "vs code" in lower),
                        "needs_explain": ("explain" in lower),
                    }
                )

        # 9. Check for Simple Direct Coding Commands (Phase 9)
        for pat, tool_name, arg_extractor in cls.CODING_SIMPLE_COMMANDS:
            m = re.match(pat, lower)
            if m:
                args = arg_extractor(m)
                return IntentClassification(
                    complexity=TaskComplexity.SIMPLE,
                    category="coding_simple",
                    confidence=0.96,
                    detected_requirements={"original_prompt": clean},
                    direct_tool=tool_name,
                    direct_args=args,
                )

        # 10. Check for Multi-Step System Control Pipeline (Phase 10)
        sys_cats = []
        if any(w in lower for w in ("brightness", "brighter", "dim screen")):
            sys_cats.append("brightness")
        if any(w in lower for w in ("volume", "louder", "quieter", "mute", "unmute")):
            sys_cats.append("volume")
        if any(w in lower for w in ("night light", "night mode")):
            sys_cats.append("night_light")
        if any(w in lower for w in ("dark mode", "light mode")):
            sys_cats.append("dark_mode")
        if any(w in lower for w in ("battery", "power mode")):
            sys_cats.append("power")
        if any(w in lower for w in ("microphone", "mic ")):
            sys_cats.append("microphone")
        if any(w in lower for w in ("bluetooth", "bt ")):
            sys_cats.append("bluetooth")

        if len(sys_cats) >= 2 and any(sep in lower for sep in (" and ", ",", " then ")):
            return IntentClassification(
                complexity=TaskComplexity.COMPLEX,
                category="system_control_pipeline",
                confidence=0.98,
                detected_requirements={
                    "original_prompt": clean,
                    "categories": sys_cats,
                }
            )

        # 11. Check for System Control Direct Commands (Phase 10)
        for pat, tool_name, arg_extractor in cls.SYSTEM_CONTROL_DIRECT_COMMANDS:
            m = re.search(pat, lower)
            if m:
                args = arg_extractor(m)
                return IntentClassification(
                    complexity=TaskComplexity.SIMPLE,
                    category="system_control",
                    confidence=0.97,
                    detected_requirements={"original_prompt": clean},
                    direct_tool=tool_name,
                    direct_args=args,
                )

        # 12. Check for Online Physical Browser Tasks
        for pat, tool_name, arg_extractor in cls.ONLINE_BROWSER_PATTERNS:
            m = re.search(pat, lower)
            if m:
                args = arg_extractor(m)
                return IntentClassification(
                    complexity=TaskComplexity.SIMPLE,
                    category="browser_control",
                    confidence=0.96,
                    detected_requirements={"original_prompt": clean, "mode": "PHYSICAL_BROWSER_CONTROL"},
                    direct_tool=tool_name,
                    direct_args=args,
                )

        # 12b. Check for Natural File Create / Modify / VS Code Workflows
        file_intent = cls._classify_file_workflow(clean, lower)
        if file_intent is not None:
            return file_intent

        # 8. Check for Single-Action Direct Tools
        for pat, tool_name, arg_extractor in cls.SIMPLE_PATTERNS:
            m = re.match(pat, lower)
            if m:
                args = arg_extractor(m)
                return IntentClassification(
                    complexity=TaskComplexity.SIMPLE,
                    category="direct_tool",
                    confidence=0.95,
                    detected_requirements={},
                    direct_tool=tool_name,
                    direct_args=args,
                )

        # 9. Default heuristics: length and keyword counts
        words = lower.split()
        if len(words) <= 5 and not any(w in lower for w in ("create", "build", "generate", "analyze", "research", "report", "excel", "word", "sheet")):
            return IntentClassification(
                complexity=TaskComplexity.SIMPLE,
                category="general",
                confidence=0.7,
                detected_requirements={},
            )

        # Multi-clause or generative prompts default to COMPLEX
        return IntentClassification(
            complexity=TaskComplexity.COMPLEX,
            category="general_complex",
            confidence=0.8,
            detected_requirements={"original_prompt": clean},
        )

    @classmethod
    def _classify_file_workflow(cls, clean: str, lower: str) -> Optional[IntentClassification]:
        """
        Matches natural-language file creation and modification requests anywhere on the laptop,
        including opening them in VS Code, e.g.:
        - "open vscode and make a new file and name it 'hi' and save it to my desktop, the code shld be in html"
        - "create a new html file named index on my desktop"
        - "replace foo with bar in hi.html on desktop"
        """
        # A. Replace / modify existing file
        rep_m = re.search(
            r"(?:replace|change)\s+['\"]?(.+?)['\"]?\s+(?:with|to)\s+['\"]?(.+?)['\"]?\s+in\s+['\"]?([a-zA-Z0-9_.\-\\/ :]+?)['\"]?(?:\s+(?:on|in)\s+(?:my\s+)?(desktop|downloads|documents|pictures|home))?$",
            clean,
            flags=re.I,
        )
        if rep_m:
            old_t = rep_m.group(1).strip()
            new_t = rep_m.group(2).strip()
            fname = rep_m.group(3).strip()
            loc   = (rep_m.group(4) or "desktop").strip().lower()
            open_vs = any(w in lower for w in ("vscode", "vs code", "visual studio code"))
            return IntentClassification(
                complexity=TaskComplexity.SIMPLE,
                category="file_control",
                confidence=0.96,
                detected_requirements={"original_prompt": clean},
                direct_tool="file_controller",
                direct_args={
                    "action": "modify",
                    "path": loc,
                    "name": fname,
                    "old_text": old_t,
                    "new_text": new_t,
                    "open_in_vscode": open_vs,
                },
            )

        # B. Create new file (with optional VS Code launch, language, location)
        is_file_create = bool(
            re.search(r"\b(?:make|create|new|save|write)\b.*\bfile\b", lower)
            or re.search(r"\b(?:vscode|vs\s*code)\b.*\b(?:new\s+file|make\s+a\s+file|create\s+a?\s*file)\b", lower)
        )
        if not is_file_create:
            return None

        # Avoid hijacking complex Word/Excel/PowerPoint/multi-step coding pipelines
        if any(w in lower for w in ("powerpoint", "presentation", "spreadsheet", "excel", "word doc", "docx", "report")):
            return None

        open_vs = any(w in lower for w in ("vscode", "vs code", "visual studio code"))

        # Extract location (explicit path or known folder shortcut)
        path_loc = "desktop"
        abs_m = re.search(r"([A-Za-z]:[\\/][^\s,'\"]+)", clean)
        if abs_m:
            path_loc = abs_m.group(1).strip()
        else:
            for folder in ("desktop", "downloads", "documents", "pictures", "music", "videos", "home"):
                if re.search(rf"\b{folder}\b", lower):
                    path_loc = folder
                    break

        # Extract language / extension
        language = ""
        lang_patterns = [
            (r"\b(?:in\s+)?(html|htm)\b", "html"),
            (r"\b(?:in\s+)?(css)\b", "css"),
            (r"\b(?:in\s+)?(javascript|js)\b", "js"),
            (r"\b(?:in\s+)?(typescript|ts)\b", "ts"),
            (r"\b(?:in\s+)?(python|py)\b", "python"),
            (r"\b(?:in\s+)?(c\+\+|cpp)\b", "cpp"),
            (r"\b(?:in\s+)?(java)\b", "java"),
            (r"\b(?:in\s+)?(json)\b", "json"),
            (r"\b(?:in\s+)?(markdown|md)\b", "md"),
            (r"\b(?:in\s+)?(sql)\b", "sql"),
            (r"\b(?:in\s+)?(txt|text)\b", "txt"),
        ]
        for lpat, lval in lang_patterns:
            if re.search(lpat, lower):
                language = lval
                break

        # Extract filename
        filename = ""
        name_patterns = [
            r"(?:name\s+it|named|called)\s+['\"]([^'\"]+)['\"]",
            r"(?:name\s+it|named|called)\s+([A-Za-z0-9_.\-]+)",
            r"file\s+['\"]([^'\"]+)['\"]",
            r"file\s+([A-Za-z0-9_\-]+\.[A-Za-z0-9]+)",
        ]
        for npat in name_patterns:
            nm = re.search(npat, clean, flags=re.I)
            if nm:
                cand = nm.group(1).strip()
                if cand.lower() not in ("on", "in", "to", "at", "and", "with", "for", "my", "the"):
                    filename = cand
                    break

        if not filename:
            filename = "untitled"

        return IntentClassification(
            complexity=TaskComplexity.SIMPLE,
            category="file_control",
            confidence=0.96,
            detected_requirements={"original_prompt": clean},
            direct_tool="file_controller",
            direct_args={
                "action": "create_file",
                "path": path_loc,
                "name": filename,
                "language": language,
                "open_in_vscode": open_vs,
            },
        )

