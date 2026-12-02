"""
actions/image_service.py — Fault-Tolerant Image Acquisition & Validation Service

Provides:
- Safe image acquisition for presentations (Online public sources + offline fallback)
- Pillow (PIL) format, dimension, and integrity validation
- Automatic aspect ratio cropping and resizing
- Clean fallback layouts when images are unavailable (zero crashing)
"""

from __future__ import annotations

import hashlib
import io
import json
import logging
import os
import re
import urllib.parse
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import requests
from PIL import Image, ImageDraw, ImageFont

logger = logging.getLogger("JARVIS_IMAGE_SERVICE")

# Cache directory for retrieved & validated images
IMAGE_CACHE_DIR = Path.home() / ".jarvis_cache" / "images"
IMAGE_CACHE_DIR.mkdir(parents=True, exist_ok=True)


@dataclass
class ImageResult:
    success: bool
    path: Optional[Path] = None
    query: str = ""
    source: str = "none"         # 'online', 'local', 'generated_card', 'none'
    error: str = ""
    is_fallback: bool = False


class ImageAcquisitionService:
    """
    Acquires, validates, and optimizes images for slide presentation inclusion.
    Operates safely in both online and 100% offline environments.
    """

    def __init__(self, timeout: int = 10):
        self.timeout = timeout

    def acquire_image(
        self,
        query: str,
        topic: str = "",
        allow_network: bool = True,
        preferred_aspect: float = 1.333,  # 4:3 width/height
        target_width: int = 1200,
        target_height: int = 900,
    ) -> ImageResult:
        """
        Main entrypoint to find or generate an image for a slide.
        Never throws exceptions — returns structured ImageResult.
        """
        clean_query = query.strip()
        if not clean_query:
            return ImageResult(success=False, query=query, error="Empty image query.")

        # Cache key based on query
        cache_hash = hashlib.md5(f"{clean_query.lower()}_{target_width}x{target_height}".encode()).hexdigest()[:12]
        cached_file = IMAGE_CACHE_DIR / f"img_{cache_hash}.jpg"
        fallback_file = IMAGE_CACHE_DIR / f"fallback_{cache_hash}.jpg"

        if cached_file.exists() and cached_file.stat().st_size > 5000:
            if self._validate_image_file(cached_file):
                return ImageResult(success=True, path=cached_file, query=clean_query, source="local_cache")

        if fallback_file.exists() and fallback_file.stat().st_size > 5000:
            if self._validate_image_file(fallback_file):
                return ImageResult(success=True, path=fallback_file, query=clean_query, source="generated_card", is_fallback=True)

        # 1. Try online search if network is allowed
        if allow_network:
            try:
                online_img = self._fetch_online_image(clean_query, cached_file, target_width, target_height)
                if online_img and online_img.exists():
                    return ImageResult(success=True, path=online_img, query=clean_query, source="online")
            except Exception as e:
                logger.debug(f"[ImageService] Online search note for '{clean_query}': {e}")

        # 2. Try finding existing relevant image on local system (Pictures folder or assets)
        local_img = self._find_local_image(clean_query, topic)
        if local_img and local_img.exists():
            return ImageResult(success=True, path=local_img, query=clean_query, source="local")

        # 3. If offline and no image found, generate an elegant thematic visual infographic card
        fallback_img = self._generate_thematic_visual_card(clean_query, topic, fallback_file, target_width, target_height)
        if fallback_img and fallback_img.exists():
            return ImageResult(success=True, path=fallback_img, query=clean_query, source="generated_card", is_fallback=True)

        return ImageResult(success=False, query=clean_query, error="No suitable image found.", is_fallback=True)

    def _fetch_online_image(self, query: str, dest_path: Path, width: int, height: int) -> Optional[Path]:
        """
        Fetches high-quality public domain / CC images via Wikimedia Commons API.
        Safe, reliable, requires no authentication keys.
        """
        # Search Wikimedia Commons for freely usable educational/scientific imagery
        search_terms = re.sub(r"[^\w\s]", " ", query).strip()
        api_url = "https://commons.wikimedia.org/w/api.php"
        params = {
            "action": "query",
            "format": "json",
            "generator": "search",
            "gsrsearch": f"{search_terms} filetype:bitmap",
            "gsrlimit": "4",
            "prop": "imageinfo",
            "iiprop": "url|mime|size",
            "iiurlwidth": str(width),
        }
        headers = {"User-Agent": "JARVIS-PresentationAgent/1.0 (Education; Contact: admin@local)"}

        resp = requests.get(api_url, params=params, headers=headers, timeout=self.timeout)
        if resp.status_code != 200:
            return None

        data = resp.json()
        pages = data.get("query", {}).get("pages", {})
        if not pages:
            return None

        # Pick the first valid image
        for _, page_info in pages.items():
            imageinfo = page_info.get("imageinfo", [])
            if not imageinfo:
                continue
            info = imageinfo[0]
            thumb_url = info.get("thumburl") or info.get("url")
            mime = info.get("mime", "")
            if not thumb_url or not ("jpeg" in mime or "png" in mime or "jpg" in mime):
                continue

            # Download the image
            img_resp = requests.get(thumb_url, headers=headers, timeout=self.timeout)
            if img_resp.status_code == 200 and len(img_resp.content) > 4000:
                return self._optimize_and_save(img_resp.content, dest_path, width, height)

        return None

    def _find_local_image(self, query: str, topic: str) -> Optional[Path]:
        """Looks for existing images in user Pictures or project directories."""
        candidate_dirs = [
            Path.home() / "Pictures",
            Path.home() / "Desktop",
            Path(__file__).resolve().parent.parent / "assets",
        ]
        q_tokens = set(re.findall(r"\w+", f"{query} {topic}".lower()))

        for folder in candidate_dirs:
            if not folder.exists():
                continue
            for ext in ("*.jpg", "*.jpeg", "*.png"):
                for p in folder.glob(ext):
                    if any(tok in p.name.lower() for tok in q_tokens if len(tok) > 3):
                        if self._validate_image_file(p):
                            return p
        return None

    def _generate_thematic_visual_card(
        self, query: str, topic: str, dest_path: Path, width: int = 1200, height: int = 900
    ) -> Path:
        """
        Creates an elegant aesthetic vector-style graphic card for offline presentation use.
        Ensures the presentation remains visually balanced even with zero internet.
        """
        # Theme colors: ocean teal / navy gradient
        is_ocean = "ocean" in query.lower() or "ocean" in topic.lower() or "marine" in query.lower() or "sea" in query.lower()
        if is_ocean:
            top_color = (6, 40, 61)       # Deep ocean blue
            bottom_color = (19, 99, 137)  # Sea surface teal
            accent_color = (87, 197, 182) # Foam cyan
        else:
            top_color = (15, 23, 42)      # Slate 900
            bottom_color = (30, 41, 59)   # Slate 800
            accent_color = (14, 116, 144) # Cyan accent

        img = Image.new("RGB", (width, height), top_color)
        draw = ImageDraw.Draw(img)

        # Draw smooth vertical color gradient
        for y in range(height):
            ratio = y / float(height)
            r = int(top_color[0] + (bottom_color[0] - top_color[0]) * ratio)
            g = int(top_color[1] + (bottom_color[1] - top_color[1]) * ratio)
            b = int(top_color[2] + (bottom_color[2] - top_color[2]) * ratio)
            draw.line([(0, y), (width, y)], fill=(r, g, b))

        # Decorative geometric card frame
        margin = 36
        draw.rounded_rectangle(
            [(margin, margin), (width - margin, height - margin)],
            radius=20,
            outline=accent_color,
            width=3,
        )

        # Inner decorative wave / accent line
        mid_y = int(height * 0.58)
        draw.line([(margin + 60, mid_y), (width - margin - 60, mid_y)], fill=accent_color, width=2)

        # Labels
        header_text = (topic or "Visual Overview").upper()
        main_text = query.title()
        if len(main_text) > 42:
            main_text = main_text[:40] + "..."

        try:
            font_title = ImageFont.truetype("arial.ttf", 46)
            font_sub = ImageFont.truetype("arial.ttf", 22)
        except Exception:
            font_title = ImageFont.load_default()
            font_sub = ImageFont.load_default()

        # Draw centered title
        draw.text((width // 2, int(height * 0.42)), main_text, fill=(255, 255, 255), font=font_title, anchor="mm")
        draw.text((width // 2, int(height * 0.68)), header_text, fill=accent_color, font=font_sub, anchor="mm")

        img.save(dest_path, "JPEG", quality=92)
        return dest_path

    def _optimize_and_save(self, data: bytes, dest_path: Path, max_w: int, max_h: int) -> Optional[Path]:
        """Validates, crops/rescales to fit target aspect ratio, and saves as JPEG."""
        try:
            img = Image.open(io.BytesIO(data))
            if img.mode in ("RGBA", "P"):
                img = img.convert("RGB")

            # Aspect ratio crop
            target_ratio = max_w / float(max_h)
            orig_w, orig_h = img.size
            orig_ratio = orig_w / float(orig_h)

            if orig_ratio > target_ratio:
                # Image is wider: crop sides
                new_w = int(orig_h * target_ratio)
                left = (orig_w - new_w) // 2
                img = img.crop((left, 0, left + new_w, orig_h))
            else:
                # Image is taller: crop top/bottom
                new_h = int(orig_w / target_ratio)
                top = (orig_h - new_h) // 2
                img = img.crop((0, top, orig_w, top + new_h))

            # Resize with Lanczos filtering
            img = img.resize((max_w, max_h), Image.Resampling.LANCZOS)
            dest_path.parent.mkdir(parents=True, exist_ok=True)
            img.save(dest_path, "JPEG", quality=88, optimize=True)
            return dest_path
        except Exception as e:
            logger.warning(f"[ImageService] Optimization error: {e}")
            return None

    def _validate_image_file(self, path: Path) -> bool:
        """Verifies file is an authentic, readable, non-corrupt image."""
        try:
            with Image.open(path) as img:
                img.verify()
            return True
        except Exception:
            return False


_default_service: Optional[ImageAcquisitionService] = None


def get_image_service() -> ImageAcquisitionService:
    global _default_service
    if _default_service is None:
        _default_service = ImageAcquisitionService()
    return _default_service
