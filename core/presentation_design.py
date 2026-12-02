"""
core/presentation_design.py — Reusable Design System & Layout Geometry for Presentations

Defines:
- 16:9 Widescreen slide geometry (13.333" x 7.5")
- Modern color palettes & themes
- Typographic hierarchy
- Collision-free coordinate calculation for slide layouts
"""

from __future__ import annotations
from dataclasses import dataclass, field
from typing import Dict, Tuple, Any, List


@dataclass(frozen=True)
class ColorPalette:
    name: str
    bg: Tuple[int, int, int]          # RGB
    card_bg: Tuple[int, int, int]     # Card/container RGB
    primary: Tuple[int, int, int]     # Title/header RGB
    secondary: Tuple[int, int, int]   # Subtitles/secondary headers
    accent: Tuple[int, int, int]      # Highlights, accents, decorative lines
    text_main: Tuple[int, int, int]   # Main paragraph/bullet text
    text_muted: Tuple[int, int, int]  # Footers, captions, minor labels
    is_dark: bool = False


# Curated, professional design palettes
THEMES: Dict[str, ColorPalette] = {
    "clean_professional": ColorPalette(
        name="clean_professional",
        bg=(248, 250, 252),           # Slate 50
        card_bg=(255, 255, 255),      # Pure white
        primary=(15, 23, 42),         # Slate 900
        secondary=(30, 41, 59),       # Slate 800
        accent=(14, 116, 144),        # Cyan 700
        text_main=(51, 65, 85),       # Slate 700
        text_muted=(100, 116, 139),   # Slate 500
        is_dark=False,
    ),
    "ocean_blue": ColorPalette(
        name="ocean_blue",
        bg=(240, 248, 255),           # Alice Blue
        card_bg=(255, 255, 255),      # White
        primary=(7, 42, 74),          # Deep ocean navy
        secondary=(11, 79, 108),      # Mid ocean blue
        accent=(0, 168, 150),         # Seafoam teal
        text_main=(24, 43, 73),       # Deep slate blue
        text_muted=(90, 115, 138),    # Coastal gray
        is_dark=False,
    ),
    "dark_modern": ColorPalette(
        name="dark_modern",
        bg=(10, 15, 26),              # Midnight obsidian
        card_bg=(19, 28, 48),         # Dark card navy
        primary=(255, 255, 255),      # Crisp white
        secondary=(0, 212, 255),      # JARVIS cyan
        accent=(255, 107, 0),         # Stark orange
        text_main=(203, 213, 225),    # Slate 300
        text_muted=(148, 163, 184),   # Slate 400
        is_dark=True,
    ),
    "minimal_academic": ColorPalette(
        name="minimal_academic",
        bg=(255, 255, 255),           # White
        card_bg=(245, 245, 245),      # Light gray card
        primary=(33, 37, 41),         # Charcoal
        secondary=(73, 80, 87),       # Dark gray
        accent=(166, 28, 28),         # Crimson
        text_main=(52, 58, 64),       # Graphite
        text_muted=(108, 117, 125),   # Muted gray
        is_dark=False,
    ),
}


@dataclass(frozen=True)
class Typography:
    title_font: str = "Segoe UI"
    body_font: str = "Segoe UI"
    title_size_main: float = 38.0     # Presentation main title
    title_size_slide: float = 26.0    # Slide title
    subtitle_size: float = 18.0       # Subtitle
    body_size: float = 15.0           # Body text / bullet text
    bullet_size: float = 15.0         # Bullet text
    caption_size: float = 11.0        # Image caption
    line_spacing: float = 1.25


@dataclass
class RectBox:
    left: float      # Inches
    top: float       # Inches
    width: float     # Inches
    height: float    # Inches

    @property
    def right(self) -> float:
        return self.left + self.width

    @property
    def bottom(self) -> float:
        return self.top + self.height

    def intersects(self, other: "RectBox", margin: float = 0.05) -> bool:
        """Returns True if this box overlaps another box (with safety margin)."""
        return not (
            self.right + margin <= other.left or
            self.left >= other.right + margin or
            self.bottom + margin <= other.top or
            self.top >= other.bottom + margin
        )

    def is_within_bounds(self, max_w: float = 13.333, max_h: float = 7.5, min_pad: float = 0.2) -> bool:
        """Ensures box does not clip outside slide boundary."""
        return (
            self.left >= min_pad and
            self.top >= min_pad and
            self.right <= max_w - min_pad and
            self.bottom <= max_h - min_pad
        )


class SlideLayoutEngine:
    """
    Computes mathematically non-overlapping, aesthetic bounding boxes for slide elements.
    Widescreen standard: 13.333" x 7.5".
    """
    SLIDE_WIDTH = 13.333
    SLIDE_HEIGHT = 7.5

    @classmethod
    def get_title_slide_layout(cls) -> Dict[str, RectBox]:
        return {
            "title": RectBox(left=1.2, top=2.2, width=10.9, height=1.6),
            "subtitle": RectBox(left=1.2, top=3.9, width=10.9, height=1.0),
            "meta": RectBox(left=1.2, top=5.2, width=10.9, height=0.6),
        }

    @classmethod
    def get_bullet_layout(cls) -> Dict[str, RectBox]:
        return {
            "title": RectBox(left=0.9, top=0.6, width=11.5, height=0.9),
            "accent_line": RectBox(left=0.9, top=1.55, width=11.5, height=0.04),
            "content": RectBox(left=0.9, top=1.8, width=11.5, height=5.0),
        }

    @classmethod
    def get_content_with_image_layout(cls) -> Dict[str, RectBox]:
        """Left column text (6.2"), Right column image (4.8"). Clear 0.5" gap."""
        return {
            "title": RectBox(left=0.9, top=0.6, width=11.5, height=0.9),
            "accent_line": RectBox(left=0.9, top=1.55, width=11.5, height=0.04),
            "content": RectBox(left=0.9, top=1.8, width=6.2, height=5.0),
            "image": RectBox(left=7.6, top=1.8, width=4.8, height=4.5),
            "caption": RectBox(left=7.6, top=6.4, width=4.8, height=0.5),
        }

    @classmethod
    def get_two_column_layout(cls) -> Dict[str, RectBox]:
        """Two balanced text columns."""
        return {
            "title": RectBox(left=0.9, top=0.6, width=11.5, height=0.9),
            "accent_line": RectBox(left=0.9, top=1.55, width=11.5, height=0.04),
            "col_left": RectBox(left=0.9, top=1.8, width=5.5, height=5.0),
            "col_right": RectBox(left=6.9, top=1.8, width=5.5, height=5.0),
        }

    @classmethod
    def get_summary_layout(cls) -> Dict[str, RectBox]:
        return {
            "title": RectBox(left=0.9, top=0.6, width=11.5, height=0.9),
            "accent_line": RectBox(left=0.9, top=1.55, width=11.5, height=0.04),
            "content": RectBox(left=1.2, top=1.8, width=10.9, height=3.2),
            "highlight_card": RectBox(left=1.2, top=5.2, width=10.9, height=1.6),
        }


def get_theme(theme_name: str | None) -> ColorPalette:
    """Returns the requested theme or falls back to 'ocean_blue' / 'clean_professional'."""
    if not theme_name:
        return THEMES["clean_professional"]
    key = theme_name.strip().lower().replace("-", "_").replace(" ", "_")
    if key in THEMES:
        return THEMES[key]
    if "ocean" in key or "sea" in key:
        return THEMES["ocean_blue"]
    if "dark" in key or "night" in key:
        return THEMES["dark_modern"]
    if "academic" in key or "school" in key:
        return THEMES["minimal_academic"]
    return THEMES["clean_professional"]
