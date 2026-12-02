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
        (r"(?:play|put on|start|watch)\s+(.+?)\s+(?:on|in)\s+youtube", "youtube_video", lambda m: {"action": "play", "query": m.group(1).strip()}),
        (r"(?:search\s+youtube\s+for|search\s+on\s+youtube\s+for)\s+(.+)", "youtube_video", lambda m: {"action": "play", "query": m.group(1).strip()}),
        (r"^(?:open|go\s+to|launch)\s+youtube$", "browser_control", lambda m: {"action": "go_to", "url": "youtube.com"}),
        (r"^(?:search\s+google\s+for|google\s+search\s+for)\s+(.+)", "browser_control", lambda m: {"action": "search", "query": m.group(1).strip()}),
        (r"^(?:search\s+for\s+)(.+?)(?:\s+online)$", "browser_control", lambda m: {"action": "search", "query": m.group(1).strip()}),
        (r"^(?:go\s+to|navigate\s+to)\s+(?:the\s+)?(?:official\s+)?(.+?)(?:\s+website|\s+site)$", "browser_control", lambda m: {"action": "go_to", "url": m.group(1).strip()}),
        (r"^(?:open\s+this\s+website|open\s+website)\s*(.+)?$", "browser_control", lambda m: {"action": "go_to", "url": (m.group(1) or "").strip()}),
    ]

    SIMPLE_PATTERNS = [
        (r"^(?:open|launch|start)\s+(.+)$", "open_app", lambda m: {"app_name": m.group(1).strip()}),
        (r"^(?:close|quit|exit)\s+(.+)$", "computer_settings", lambda m: {"action": "close", "target": m.group(1).strip()}),
        (r"^(?:mute|unmute)$", "computer_settings", lambda m: {"action": m.group(0).lower()}),
        (r"^(?:set\s+volume|volume\s+to)\s+(\d+)", "computer_settings", lambda m: {"action": "set_volume", "value": m.group(1)}),
        (r"^(?:take\s+a\s+)?screenshot$", "computer_settings", lambda m: {"action": "screenshot"}),
        (r"^(?:what(?:'s| is) the )?weather(?: in (.+))?$", "weather_report", lambda m: {"city": (m.group(1) or "").strip()}),
    ]

    @classmethod
    def classify(cls, user_text: str) -> IntentClassification:
        clean = (user_text or "").strip()
        lower = clean.lower()

        # 1. Check for Complex Presentation Creation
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

        # 2. Check for Online Physical Browser Tasks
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

        # 3. Check for Single-Action Direct Tools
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

        # 3. Default heuristics: length and keyword counts
        words = lower.split()
        if len(words) <= 5 and not any(w in lower for w in ("create", "build", "generate", "analyze", "research")):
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
