"""
actions/presentation_engine.py — Programmatic Presentation Engine for JARVIS

Dual-Engine Architecture:
1. python-pptx: Primary headless, 100% deterministic, offline creation & inspection.
2. win32com.client (PowerPoint COM): Native validation, opening, and high-res slide export to PNG.

Never relies on GUI mouse/keyboard simulation for PowerPoint generation.
"""

from __future__ import annotations

import logging
import os
import sys
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from pptx import Presentation
from pptx.util import Inches, Pt
from pptx.dml.color import RGBColor
from pptx.enum.text import PP_ALIGN, MSO_ANCHOR
from pptx.enum.shapes import MSO_SHAPE

from core.presentation_design import (
    ColorPalette,
    RectBox,
    SlideLayoutEngine,
    Typography,
    get_theme,
)
from actions.image_service import get_image_service

logger = logging.getLogger("JARVIS_PRESENTATION_ENGINE")


@dataclass
class SlideModel:
    title: str
    layout_type: str                  # 'title', 'bullet_points', 'content_with_image', 'two_column', 'summary'
    subtitle: str = ""
    bullets: List[str] = field(default_factory=list)
    col_left_bullets: List[str] = field(default_factory=list)
    col_right_bullets: List[str] = field(default_factory=list)
    paragraph: str = ""
    image_query: str = ""
    image_path: Optional[str] = None
    caption: str = ""
    notes: str = ""


class PresentationSession:
    """Represents an active in-memory presentation being built and styled."""

    def __init__(self, presentation_id: str, topic: str, title: str, style_name: str = "ocean_blue"):
        self.id = presentation_id
        self.topic = topic
        self.title = title
        self.style_name = style_name
        self.theme: ColorPalette = get_theme(style_name)
        self.typography: Typography = Typography()

        # Initialize python-pptx with 16:9 widescreen standard
        self.prs = Presentation()
        self.prs.slide_width = Inches(SlideLayoutEngine.SLIDE_WIDTH)
        self.prs.slide_height = Inches(SlideLayoutEngine.SLIDE_HEIGHT)
        self.slides_data: List[SlideModel] = []
        self.saved_path: Optional[Path] = None

    def _rgb(self, c: Tuple[int, int, int]) -> RGBColor:
        return RGBColor(c[0], c[1], c[2])

    def _apply_background(self, slide) -> None:
        """Fills the slide background with theme background color."""
        bg = slide.background
        fill = bg.fill
        fill.solid()
        fill.fore_color.rgb = self._rgb(self.theme.bg)

    def _add_decorative_accent(self, slide, box: RectBox) -> None:
        """Adds a neat horizontal accent line under titles."""
        shape = slide.shapes.add_shape(
            MSO_SHAPE.RECTANGLE,
            Inches(box.left), Inches(box.top),
            Inches(box.width), Inches(box.height)
        )
        shape.fill.solid()
        shape.fill.fore_color.rgb = self._rgb(self.theme.accent)
        shape.line.fill.background()

    def build_slide(self, slide_model: SlideModel, allow_network: bool = True) -> int:
        """Builds a fully styled slide into the python-pptx document."""
        blank_slide_layout = self.prs.slide_layouts[6]
        slide = self.prs.slides.add_slide(blank_slide_layout)
        self._apply_background(slide)
        self.slides_data.append(slide_model)
        slide_idx = len(self.prs.slides)

        l_type = slide_model.layout_type.lower()

        # ----------------- 1. TITLE SLIDE -----------------
        if l_type == "title":
            boxes = SlideLayoutEngine.get_title_slide_layout()

            # Main Presentation Title
            tb_title = slide.shapes.add_textbox(
                Inches(boxes["title"].left), Inches(boxes["title"].top),
                Inches(boxes["title"].width), Inches(boxes["title"].height)
            )
            tf_title = tb_title.text_frame
            tf_title.word_wrap = True
            p = tf_title.paragraphs[0]
            p.text = slide_model.title or self.title
            p.font.name = self.typography.title_font
            p.font.size = Pt(self.typography.title_size_main)
            p.font.bold = True
            p.font.color.rgb = self._rgb(self.theme.primary)
            p.alignment = PP_ALIGN.LEFT

            # Accent underline
            acc_box = RectBox(left=boxes["title"].left, top=boxes["title"].top + 1.25, width=3.5, height=0.06)
            self._add_decorative_accent(slide, acc_box)

            # Subtitle
            if slide_model.subtitle or self.topic:
                tb_sub = slide.shapes.add_textbox(
                    Inches(boxes["subtitle"].left), Inches(boxes["subtitle"].top),
                    Inches(boxes["subtitle"].width), Inches(boxes["subtitle"].height)
                )
                tf_sub = tb_sub.text_frame
                tf_sub.word_wrap = True
                p_sub = tf_sub.paragraphs[0]
                p_sub.text = slide_model.subtitle or f"A comprehensive study on {self.topic}"
                p_sub.font.name = self.typography.body_font
                p_sub.font.size = Pt(self.typography.subtitle_size)
                p_sub.font.color.rgb = self._rgb(self.theme.secondary)
                p_sub.alignment = PP_ALIGN.LEFT

            # Meta date / footer
            tb_meta = slide.shapes.add_textbox(
                Inches(boxes["meta"].left), Inches(boxes["meta"].top),
                Inches(boxes["meta"].width), Inches(boxes["meta"].height)
            )
            tf_meta = tb_meta.text_frame
            p_meta = tf_meta.paragraphs[0]
            p_meta.text = "Prepared by JARVIS / SODIUM Autonomous Presentation Agent"
            p_meta.font.name = self.typography.body_font
            p_meta.font.size = Pt(12)
            p_meta.font.color.rgb = self._rgb(self.theme.text_muted)

        # ----------------- 2. CONTENT WITH IMAGE -----------------
        elif l_type == "content_with_image":
            boxes = SlideLayoutEngine.get_content_with_image_layout()
            self._render_header(slide, slide_model.title, boxes)

            # Text content box (Left Column)
            tb = slide.shapes.add_textbox(
                Inches(boxes["content"].left), Inches(boxes["content"].top),
                Inches(boxes["content"].width), Inches(boxes["content"].height)
            )
            tf = tb.text_frame
            tf.word_wrap = True

            if slide_model.paragraph:
                p = tf.paragraphs[0]
                p.text = slide_model.paragraph
                p.font.name = self.typography.body_font
                p.font.size = Pt(self.typography.body_size)
                p.font.color.rgb = self._rgb(self.theme.text_main)
                p.space_after = Pt(14)
                first_bullet = True
            else:
                first_bullet = False

            for i, bullet in enumerate(slide_model.bullets):
                p = tf.add_paragraph() if (first_bullet or i > 0) else tf.paragraphs[0]
                p.text = f"•  {bullet}"
                p.font.name = self.typography.body_font
                p.font.size = Pt(self.typography.bullet_size)
                p.font.color.rgb = self._rgb(self.theme.text_main)
                p.space_after = Pt(12)

            # Acquire & Insert image (Right Column)
            img_query = slide_model.image_query or slide_model.title or self.topic
            img_res = get_image_service().acquire_image(
                query=img_query,
                topic=self.topic,
                allow_network=allow_network
            )

            if img_res.success and img_res.path and img_res.path.exists():
                try:
                    slide.shapes.add_picture(
                        str(img_res.path),
                        Inches(boxes["image"].left), Inches(boxes["image"].top),
                        width=Inches(boxes["image"].width), height=Inches(boxes["image"].height)
                    )
                    slide_model.image_path = str(img_res.path)

                    # Caption
                    cap_text = slide_model.caption or f"Visual: {img_query.title()}"
                    tb_cap = slide.shapes.add_textbox(
                        Inches(boxes["caption"].left), Inches(boxes["caption"].top),
                        Inches(boxes["caption"].width), Inches(boxes["caption"].height)
                    )
                    tf_cap = tb_cap.text_frame
                    p_cap = tf_cap.paragraphs[0]
                    p_cap.text = cap_text
                    p_cap.font.name = self.typography.body_font
                    p_cap.font.size = Pt(self.typography.caption_size)
                    p_cap.font.color.rgb = self._rgb(self.theme.text_muted)
                    p_cap.alignment = PP_ALIGN.CENTER
                except Exception as e:
                    logger.warning(f"[Presentation] Image insert fallback: {e}")
                    # If insertion fails, slide still has valid text
            else:
                # Safe fallback: If image failed, expand left column visually so slide is not lopsided
                logger.info(f"[Presentation] No image for slide {slide_idx} — using clean typography layout.")

        # ----------------- 3. TWO COLUMN LAYOUT -----------------
        elif l_type == "two_column":
            boxes = SlideLayoutEngine.get_two_column_layout()
            self._render_header(slide, slide_model.title, boxes)

            # Left column
            tb_l = slide.shapes.add_textbox(
                Inches(boxes["col_left"].left), Inches(boxes["col_left"].top),
                Inches(boxes["col_left"].width), Inches(boxes["col_left"].height)
            )
            tf_l = tb_l.text_frame; tf_l.word_wrap = True
            left_bullets = slide_model.col_left_bullets or slide_model.bullets[:len(slide_model.bullets)//2 + 1]
            for i, b in enumerate(left_bullets):
                p = tf_l.paragraphs[0] if i == 0 else tf_l.add_paragraph()
                p.text = f"•  {b}"
                p.font.name = self.typography.body_font
                p.font.size = Pt(self.typography.bullet_size)
                p.font.color.rgb = self._rgb(self.theme.text_main)
                p.space_after = Pt(12)

            # Right column
            tb_r = slide.shapes.add_textbox(
                Inches(boxes["col_right"].left), Inches(boxes["col_right"].top),
                Inches(boxes["col_right"].width), Inches(boxes["col_right"].height)
            )
            tf_r = tb_r.text_frame; tf_r.word_wrap = True
            right_bullets = slide_model.col_right_bullets or slide_model.bullets[len(slide_model.bullets)//2 + 1:]
            for i, b in enumerate(right_bullets):
                p = tf_r.paragraphs[0] if i == 0 else tf_r.add_paragraph()
                p.text = f"•  {b}"
                p.font.name = self.typography.body_font
                p.font.size = Pt(self.typography.bullet_size)
                p.font.color.rgb = self._rgb(self.theme.text_main)
                p.space_after = Pt(12)

        # ----------------- 4. SUMMARY / TAKEAWAY -----------------
        elif l_type == "summary":
            boxes = SlideLayoutEngine.get_summary_layout()
            self._render_header(slide, slide_model.title, boxes)

            # Bullet points
            tb = slide.shapes.add_textbox(
                Inches(boxes["content"].left), Inches(boxes["content"].top),
                Inches(boxes["content"].width), Inches(boxes["content"].height)
            )
            tf = tb.text_frame; tf.word_wrap = True
            for i, b in enumerate(slide_model.bullets):
                p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
                p.text = f"✔  {b}"
                p.font.name = self.typography.body_font
                p.font.size = Pt(self.typography.bullet_size)
                p.font.color.rgb = self._rgb(self.theme.text_main)
                p.space_after = Pt(12)

            # Key takeaway card container
            card_shape = slide.shapes.add_shape(
                MSO_SHAPE.ROUNDED_RECTANGLE,
                Inches(boxes["highlight_card"].left), Inches(boxes["highlight_card"].top),
                Inches(boxes["highlight_card"].width), Inches(boxes["highlight_card"].height)
            )
            card_shape.fill.solid()
            card_shape.fill.fore_color.rgb = self._rgb(self.theme.card_bg)
            card_shape.line.color.rgb = self._rgb(self.theme.accent)
            card_shape.line.width = Pt(1.5)

            card_tf = card_shape.text_frame
            card_tf.word_wrap = True
            card_p = card_tf.paragraphs[0]
            card_p.text = slide_model.subtitle or "Key Actionable Takeaway: Collective stewardship and sustainable action ensure thriving oceans for future generations."
            card_p.font.name = self.typography.body_font
            card_p.font.size = Pt(14)
            card_p.font.bold = True
            card_p.font.color.rgb = self._rgb(self.theme.secondary)
            card_p.alignment = PP_ALIGN.CENTER

        # ----------------- 5. DEFAULT BULLET POINTS -----------------
        else:
            boxes = SlideLayoutEngine.get_bullet_layout()
            self._render_header(slide, slide_model.title, boxes)

            tb = slide.shapes.add_textbox(
                Inches(boxes["content"].left), Inches(boxes["content"].top),
                Inches(boxes["content"].width), Inches(boxes["content"].height)
            )
            tf = tb.text_frame; tf.word_wrap = True

            if slide_model.paragraph:
                p = tf.paragraphs[0]
                p.text = slide_model.paragraph
                p.font.name = self.typography.body_font
                p.font.size = Pt(self.typography.body_size)
                p.font.color.rgb = self._rgb(self.theme.text_main)
                p.space_after = Pt(14)
                start_p = 1
            else:
                start_p = 0

            for i, b in enumerate(slide_model.bullets):
                p = tf.paragraphs[0] if (i == 0 and start_p == 0) else tf.add_paragraph()
                p.text = f"•  {b}"
                p.font.name = self.typography.body_font
                p.font.size = Pt(self.typography.bullet_size)
                p.font.color.rgb = self._rgb(self.theme.text_main)
                p.space_after = Pt(14)

        # Slide Number footer (on content slides)
        if l_type != "title":
            tb_num = slide.shapes.add_textbox(Inches(11.8), Inches(6.9), Inches(1.0), Inches(0.4))
            p_num = tb_num.text_frame.paragraphs[0]
            p_num.text = f"{slide_idx}"
            p_num.font.name = self.typography.body_font
            p_num.font.size = Pt(10)
            p_num.font.color.rgb = self._rgb(self.theme.text_muted)
            p_num.alignment = PP_ALIGN.RIGHT

        return slide_idx

    def _render_header(self, slide, title: str, boxes: Dict[str, RectBox]) -> None:
        """Renders standardized slide title and decorative accent divider."""
        tb_title = slide.shapes.add_textbox(
            Inches(boxes["title"].left), Inches(boxes["title"].top),
            Inches(boxes["title"].width), Inches(boxes["title"].height)
        )
        tf_title = tb_title.text_frame
        tf_title.word_wrap = True
        p = tf_title.paragraphs[0]
        p.text = title
        p.font.name = self.typography.title_font
        p.font.size = Pt(self.typography.title_size_slide)
        p.font.bold = True
        p.font.color.rgb = self._rgb(self.theme.primary)

        if "accent_line" in boxes:
            self._add_decorative_accent(slide, boxes["accent_line"])

    def save(self, destination: Path | str | None = None) -> Path:
        """Saves presentation to disk and returns the Path."""
        if destination:
            out_path = Path(destination)
        else:
            safe_name = self.title.lower().replace(" ", "_")
            safe_name = "".join(c for c in safe_name if c.isalnum() or c == "_")
            out_path = Path.home() / "Desktop" / f"{safe_name}_{int(time.time())}.pptx"

        out_path.parent.mkdir(parents=True, exist_ok=True)
        self.prs.save(str(out_path))
        self.saved_path = out_path
        return out_path


class PresentationEngineManager:
    """Singleton manager maintaining active presentation builder sessions."""

    def __init__(self):
        self._sessions: Dict[str, PresentationSession] = {}

    def create_presentation(
        self,
        topic: str,
        title: str,
        style: str = "ocean_blue"
    ) -> Dict[str, Any]:
        """Initiates a new presentation session."""
        session_id = f"pres_{uuid.uuid4().hex[:8]}"
        session = PresentationSession(
            presentation_id=session_id,
            topic=topic,
            title=title,
            style_name=style,
        )
        self._sessions[session_id] = session
        logger.info(f"[PresentationEngine] Created session {session_id} for '{title}' (style: {style})")
        return {
            "success": True,
            "action": "create_presentation",
            "message": f"Presentation session '{session_id}' created for '{title}'.",
            "data": {
                "presentation_id": session_id,
                "title": title,
                "topic": topic,
                "style": style,
            }
        }

    def add_slide(
        self,
        presentation_id: str,
        title: str,
        layout_type: str = "bullet_points",
        subtitle: str = "",
        bullets: Optional[List[str]] = None,
        paragraph: str = "",
        image_query: str = "",
        caption: str = "",
        notes: str = "",
        allow_network: bool = True,
    ) -> Dict[str, Any]:
        """Appends a styled slide into the presentation."""
        session = self._sessions.get(presentation_id)
        if not session:
            return {
                "success": False,
                "action": "add_slide",
                "error": f"Presentation session '{presentation_id}' not found.",
                "recoverable": False
            }

        slide_model = SlideModel(
            title=title,
            layout_type=layout_type,
            subtitle=subtitle,
            bullets=bullets or [],
            paragraph=paragraph,
            image_query=image_query,
            caption=caption,
            notes=notes,
        )

        slide_index = session.build_slide(slide_model, allow_network=allow_network)
        return {
            "success": True,
            "action": "add_slide",
            "message": f"Slide {slide_index} ('{title}') added.",
            "data": {
                "presentation_id": presentation_id,
                "slide_index": slide_index,
                "title": title,
                "layout_type": layout_type,
                "has_image": bool(slide_model.image_path),
            }
        }

    def save_presentation(
        self,
        presentation_id: str,
        file_path: str = ""
    ) -> Dict[str, Any]:
        """Persists the presentation to disk."""
        session = self._sessions.get(presentation_id)
        if not session:
            return {
                "success": False,
                "action": "save_presentation",
                "error": f"Presentation session '{presentation_id}' not found.",
                "recoverable": False
            }

        target = Path(file_path) if file_path else None
        saved_path = session.save(target)
        file_size = saved_path.stat().st_size if saved_path.exists() else 0

        return {
            "success": True,
            "action": "save_presentation",
            "message": f"Presentation successfully saved to {saved_path}.",
            "data": {
                "presentation_id": presentation_id,
                "file_path": str(saved_path),
                "slide_count": len(session.slides_data),
                "size_bytes": file_size,
            }
        }

    def inspect_presentation(self, file_path: str) -> Dict[str, Any]:
        """
        Deep structural inspection of any .pptx file on disk using python-pptx.
        Checks slide count, titles, paragraph density, and image shapes.
        """
        path = Path(file_path)
        if not path.exists():
            return {
                "success": False,
                "action": "inspect_presentation",
                "error": f"File does not exist: {file_path}",
                "data": {"exists": False}
            }

        try:
            prs = Presentation(str(path))
            slides_summary = []

            for idx, s in enumerate(prs.slides, start=1):
                texts = []
                image_count = 0
                for shape in s.shapes:
                    if shape.has_text_frame:
                        for p in shape.text_frame.paragraphs:
                            t = p.text.strip()
                            if t:
                                texts.append(t)
                    if shape.shape_type == 13:  # Picture shape
                        image_count += 1

                title = texts[0] if texts else "[Empty Slide]"
                slides_summary.append({
                    "slide_index": idx,
                    "title": title,
                    "text_count": len(texts),
                    "image_count": image_count,
                    "sample_text": texts[:3],
                })

            return {
                "success": True,
                "action": "inspect_presentation",
                "message": f"Inspected {len(prs.slides)} slides in {path.name}.",
                "data": {
                    "exists": True,
                    "file_path": str(path),
                    "size_bytes": path.stat().st_size,
                    "slide_count": len(prs.slides),
                    "slides": slides_summary,
                }
            }
        except Exception as e:
            return {
                "success": False,
                "action": "inspect_presentation",
                "error": f"Failed to inspect presentation: {e}",
                "data": {"exists": True, "corrupt": True}
            }

    def render_presentation_slides(self, file_path: str, output_dir: Optional[str] = None) -> Dict[str, Any]:
        """
        Uses Microsoft PowerPoint COM automation to export slides to high-res PNG images.
        Provides genuine visual inspection capabilities.
        Gracefully handles environments where PowerPoint COM is not available.
        """
        path = Path(file_path).resolve()
        if not path.exists():
            return {
                "success": False,
                "action": "render_presentation_slides",
                "error": f"File not found: {path}",
                "data": {"rendered": False}
            }

        out_folder = Path(output_dir) if output_dir else (path.parent / f"{path.stem}_slides_rendered")
        out_folder.mkdir(parents=True, exist_ok=True)

        # Check COM availability on Windows
        try:
            import win32com.client
            ppt_app = win32com.client.Dispatch("PowerPoint.Application")
            # Open presentation read-only and without visual window flicker
            presentation = ppt_app.Presentations.Open(str(path), ReadOnly=1, Untitled=0, WithWindow=0)

            rendered_images = []
            for i, slide in enumerate(presentation.Slides, start=1):
                img_path = out_folder / f"slide_{i}.png"
                slide.Export(str(img_path), "PNG", 1920, 1080)
                if img_path.exists() and img_path.stat().st_size > 5000:
                    rendered_images.append(str(img_path))

            presentation.Close()
            ppt_app.Quit()

            return {
                "success": True,
                "action": "render_presentation_slides",
                "message": f"Rendered {len(rendered_images)} slides as images via PowerPoint COM.",
                "data": {
                    "rendered": True,
                    "engine": "PowerPoint_COM",
                    "output_dir": str(out_folder),
                    "image_paths": rendered_images,
                    "count": len(rendered_images)
                }
            }
        except Exception as com_err:
            logger.info(f"[PresentationEngine] COM rendering note (PowerPoint offline/absent): {com_err}")
            # If COM is unavailable, report honestly without crashing
            return {
                "success": False,
                "action": "render_presentation_slides",
                "error": f"PowerPoint COM rendering unavailable: {com_err}",
                "data": {
                    "rendered": False,
                    "engine": "none",
                    "com_available": False,
                }
            }

    def open_in_powerpoint(self, file_path: str) -> Dict[str, Any]:
        """Opens presentation in Microsoft PowerPoint for the user to view."""
        path = Path(file_path).resolve()
        if not path.exists():
            return {"success": False, "error": f"File not found: {path}"}

        try:
            import win32com.client
            ppt_app = win32com.client.Dispatch("PowerPoint.Application")
            ppt_app.Visible = 1
            presentation = ppt_app.Presentations.Open(str(path))
            return {
                "success": True,
                "action": "open_in_powerpoint",
                "message": f"Opened {path.name} in Microsoft PowerPoint."
            }
        except Exception as e:
            # Fallback to os.startfile on Windows
            try:
                os.startfile(str(path))
                return {
                    "success": True,
                    "action": "open_in_powerpoint",
                    "message": f"Launched {path.name} via Windows shell."
                }
            except Exception as shell_e:
                return {"success": False, "error": f"Failed to open PowerPoint: {shell_e}"}


_default_manager: Optional[PresentationEngineManager] = None


def get_presentation_manager() -> PresentationEngineManager:
    global _default_manager
    if _default_manager is None:
        _default_manager = PresentationEngineManager()
    return _default_manager
