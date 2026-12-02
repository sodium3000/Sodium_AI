"""
specialists/document_engine.py — Professional Word (.docx) Specialist for JARVIS

Dual-Engine Architecture:
1. python-docx: Primary headless, 100% deterministic, offline creation, styling, and editing.
2. win32com.client (Word COM): Native validation, page count inspection, and application launching.

Supports:
- Professional cover pages, headers, footers, page numbers
- Curated design themes (academic, engineering, professional, minimal, report, resume)
- Hierarchical headings, paragraphs, bullet/numbered lists, callout boxes
- Formatted tables with headers, zebra striping, cell padding, auto-fit widths
- Image acquisition, optimization, embedding, and captions via image_service
- Structured DocumentPlan rendering (title -> sections -> tables -> figures -> references)
- Non-destructive editing of existing .docx files (default: _updated.docx)
- Deep structural inspection and verification
"""

from __future__ import annotations

import io
import logging
import os
import sys
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

import docx
from docx import Document
from docx.shared import Inches, Pt, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.table import WD_TABLE_ALIGNMENT, WD_ALIGN_VERTICAL
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn

from actions.image_service import get_image_service, ImageResult

logger = logging.getLogger("JARVIS_DOCUMENT_ENGINE")


# =====================================================================
# 1. DESIGN THEMES & STYLES
# =====================================================================

@dataclass(frozen=True)
class DocumentTheme:
    name: str
    title_font: str
    body_font: str
    primary_rgb: Tuple[int, int, int]      # Headings, banner fills
    secondary_rgb: Tuple[int, int, int]    # Subheadings, accents
    accent_rgb: Tuple[int, int, int]       # Highlights, callout borders
    text_rgb: Tuple[int, int, int]         # Main body text
    muted_rgb: Tuple[int, int, int]        # Captions, footers
    table_header_rgb: Tuple[int, int, int] # Table header background
    table_zebra_rgb: Tuple[int, int, int]  # Table alternate row background
    callout_bg_rgb: Tuple[int, int, int]   # Callout box fill
    line_spacing: float = 1.15
    space_after_p: float = 6.0             # Points
    margin_inches: float = 1.0


def _rgb_to_hex(rgb: Tuple[int, int, int]) -> str:
    return f"{rgb[0]:02X}{rgb[1]:02X}{rgb[2]:02X}"


DOCUMENT_THEMES: Dict[str, DocumentTheme] = {
    "academic": DocumentTheme(
        name="academic",
        title_font="Times New Roman",
        body_font="Times New Roman",
        primary_rgb=(15, 23, 42),          # Deep slate navy
        secondary_rgb=(51, 65, 85),        # Slate 700
        accent_rgb=(153, 27, 27),          # Academic crimson
        text_rgb=(17, 24, 39),             # Slate 900
        muted_rgb=(100, 116, 139),         # Muted slate
        table_header_rgb=(30, 41, 59),     # Slate 800
        table_zebra_rgb=(248, 250, 252),   # Slate 50
        callout_bg_rgb=(241, 245, 249),    # Light slate
        line_spacing=1.35,
        space_after_p=6.0,
        margin_inches=1.0,
    ),
    "engineering": DocumentTheme(
        name="engineering",
        title_font="Segoe UI",
        body_font="Segoe UI",
        primary_rgb=(15, 23, 42),          # High-contrast slate 900
        secondary_rgb=(30, 41, 59),        # Slate 800
        accent_rgb=(14, 116, 144),         # Engineering cyan
        text_rgb=(30, 41, 59),             # Slate 800
        muted_rgb=(100, 116, 139),         # Slate 500
        table_header_rgb=(15, 23, 42),     # Slate 900
        table_zebra_rgb=(240, 249, 255),   # Soft cyan tint
        callout_bg_rgb=(240, 249, 255),    # Soft cyan callout
        line_spacing=1.15,
        space_after_p=6.0,
        margin_inches=1.0,
    ),
    "professional": DocumentTheme(
        name="professional",
        title_font="Calibri",
        body_font="Calibri",
        primary_rgb=(30, 58, 138),         # Executive blue 900
        secondary_rgb=(37, 99, 235),       # Blue 600
        accent_rgb=(14, 165, 233),         # Sky blue accent
        text_rgb=(31, 41, 55),             # Gray 800
        muted_rgb=(107, 114, 128),         # Gray 500
        table_header_rgb=(30, 58, 138),    # Executive blue
        table_zebra_rgb=(248, 250, 252),   # Crisp off-white
        callout_bg_rgb=(239, 246, 255),    # Soft blue tint
        line_spacing=1.15,
        space_after_p=6.0,
        margin_inches=1.0,
    ),
    "minimal": DocumentTheme(
        name="minimal",
        title_font="Georgia",
        body_font="Arial",
        primary_rgb=(24, 24, 27),          # Zinc 900
        secondary_rgb=(63, 63, 70),        # Zinc 700
        accent_rgb=(82, 82, 91),           # Zinc 600
        text_rgb=(39, 39, 42),             # Zinc 800
        muted_rgb=(113, 113, 122),         # Zinc 500
        table_header_rgb=(39, 39, 42),     # Charcoal
        table_zebra_rgb=(250, 250, 250),   # Lightest zinc
        callout_bg_rgb=(244, 244, 245),    # Light zinc
        line_spacing=1.2,
        space_after_p=6.0,
        margin_inches=1.0,
    ),
    "report": DocumentTheme(
        name="report",
        title_font="Calibri",
        body_font="Calibri",
        primary_rgb=(7, 42, 74),           # Deep navy
        secondary_rgb=(11, 79, 108),       # Mid blue
        accent_rgb=(0, 168, 150),          # Teal
        text_rgb=(24, 43, 73),             # Slate blue
        muted_rgb=(90, 115, 138),          # Coastal gray
        table_header_rgb=(7, 42, 74),      # Deep navy
        table_zebra_rgb=(240, 248, 255),   # Alice blue
        callout_bg_rgb=(240, 253, 250),    # Soft mint/teal
        line_spacing=1.15,
        space_after_p=6.0,
        margin_inches=1.0,
    ),
    "resume": DocumentTheme(
        name="resume",
        title_font="Segoe UI",
        body_font="Segoe UI",
        primary_rgb=(15, 23, 42),          # Slate 900
        secondary_rgb=(51, 65, 85),        # Slate 700
        accent_rgb=(2, 132, 199),          # Sky 600
        text_rgb=(30, 41, 59),             # Slate 800
        muted_rgb=(100, 116, 139),         # Slate 500
        table_header_rgb=(30, 41, 59),     # Slate 800
        table_zebra_rgb=(248, 250, 252),   # White/slate
        callout_bg_rgb=(241, 245, 249),    # Light slate
        line_spacing=1.1,
        space_after_p=4.0,
        margin_inches=0.75,
    ),
}


def get_doc_theme(style_name: str) -> DocumentTheme:
    clean = (style_name or "").strip().lower()
    for k, v in DOCUMENT_THEMES.items():
        if k in clean:
            return v
    if "eng" in clean or "tech" in clean:
        return DOCUMENT_THEMES["engineering"]
    if "acad" in clean or "school" in clean or "college" in clean or "research" in clean or "lab" in clean:
        return DOCUMENT_THEMES["academic"]
    if "min" in clean or "simple" in clean:
        return DOCUMENT_THEMES["minimal"]
    if "resum" in clean or "cv" in clean:
        return DOCUMENT_THEMES["resume"]
    if "report" in clean:
        return DOCUMENT_THEMES["report"]
    return DOCUMENT_THEMES["professional"]


# =====================================================================
# 2. XML FORMATTING HELPERS
# =====================================================================

def _set_cell_background(cell, hex_color: str) -> None:
    """Sets the background fill color of a docx table cell via XML."""
    tcPr = cell._tc.get_or_add_tcPr()
    shd_xml = f'<w:shd {nsdecls("w")} w:fill="{hex_color}"/>'
    tcPr.append(parse_xml(shd_xml))


def _set_cell_margins(cell, top: int = 120, bottom: int = 120, left: int = 160, right: int = 160) -> None:
    """Sets internal padding (in dxa: 20 dxa = 1 pt) for a docx table cell."""
    tcPr = cell._tc.get_or_add_tcPr()
    mar_xml = (
        f'<w:tcMar {nsdecls("w")}>'
        f'<w:top w:w="{top}" w:type="dxa"/>'
        f'<w:bottom w:w="{bottom}" w:type="dxa"/>'
        f'<w:left w:w="{left}" w:type="dxa"/>'
        f'<w:right w:w="{right}" w:type="dxa"/>'
        f'</w:tcMar>'
    )
    tcPr.append(parse_xml(mar_xml))


def _set_table_borders(table, hex_color: str = "CBD5E1") -> None:
    """Applies clean subtle borders to all cells in a table."""
    tblPr = table._tbl.tblPr
    borders_xml = (
        f'<w:tblBorders {nsdecls("w")}>'
        f'<w:top w:val="single" w:sz="4" w:space="0" w:color="{hex_color}"/>'
        f'<w:bottom w:val="single" w:sz="6" w:space="0" w:color="{hex_color}"/>'
        f'<w:insideH w:val="single" w:sz="4" w:space="0" w:color="{hex_color}"/>'
        f'<w:insideV w:val="none"/>'
        f'<w:left w:val="none"/>'
        f'<w:right w:val="none"/>'
        f'</w:tblBorders>'
    )
    tblPr.append(parse_xml(borders_xml))


def _add_page_number(run) -> None:
    """Appends a dynamic Word page number field to a run."""
    fldSimple = OxmlElement('w:fldSimple')
    fldSimple.set(qn('w:instr'), 'PAGE')
    run._r.append(fldSimple)


def _add_total_pages(run) -> None:
    """Appends a dynamic Word total pages field to a run."""
    fldSimple = OxmlElement('w:fldSimple')
    fldSimple.set(qn('w:instr'), 'NUMPAGES')
    run._r.append(fldSimple)


# =====================================================================
# 3. DOCUMENT SESSION
# =====================================================================

class DocumentSession:
    """
    Active builder session for creating and styling a Word document.
    """

    def __init__(
        self,
        session_id: str,
        title: str,
        style_name: str = "professional",
        author: str = "JARVIS",
        organization: str = "",
        document_path: Optional[Path] = None,
    ):
        self.id = session_id
        self.title = title
        self.style_name = style_name
        self.theme = get_doc_theme(style_name)
        self.author = author
        self.organization = organization
        self.saved_path: Optional[Path] = None

        if document_path and Path(document_path).exists():
            self.doc = Document(str(document_path))
            self.is_new = False
        else:
            self.doc = Document()
            self.is_new = True
            self._setup_page_layout()

    def _rgb(self, c: Tuple[int, int, int]) -> RGBColor:
        return RGBColor(c[0], c[1], c[2])

    def _setup_page_layout(self) -> None:
        """Sets standard margins, headers, and footers."""
        for section in self.doc.sections:
            margin = Inches(self.theme.margin_inches)
            section.top_margin = margin
            section.bottom_margin = margin
            section.left_margin = margin
            section.right_margin = margin
            section.page_width = Inches(8.5)
            section.page_height = Inches(11.0)

            # Header: Subtle title right-aligned
            header = section.header
            if header.paragraphs:
                hp = header.paragraphs[0]
                hp.alignment = WD_ALIGN_PARAGRAPH.RIGHT
                hr = hp.add_run(self.title)
                hr.font.name = self.theme.body_font
                hr.font.size = Pt(8.5)
                hr.font.color.rgb = self._rgb(self.theme.muted_rgb)

            # Footer: Document notice on left, Page X of Y on right
            footer = section.footer
            if footer.paragraphs:
                fp = footer.paragraphs[0]
                fp.alignment = WD_ALIGN_PARAGRAPH.RIGHT
                left_text = f"{self.organization or self.author} | Confidential" if self.organization else f"Prepared by {self.author}"
                fl_run = fp.add_run(f"{left_text}    |    Page ")
                fl_run.font.name = self.theme.body_font
                fl_run.font.size = Pt(9.0)
                fl_run.font.color.rgb = self._rgb(self.theme.muted_rgb)

                # Page number
                _add_page_number(fp.add_run())

                f_mid = fp.add_run(" of ")
                f_mid.font.name = self.theme.body_font
                f_mid.font.size = Pt(9.0)
                f_mid.font.color.rgb = self._rgb(self.theme.muted_rgb)

                _add_total_pages(fp.add_run())

    # ----------------- SECTION / HEADING METHODS -----------------

    def add_cover_page(
        self,
        title: str,
        subtitle: str = "",
        author: Optional[str] = None,
        date_str: Optional[str] = None,
        organization: Optional[str] = None,
        abstract: Optional[str] = None,
    ) -> None:
        """Creates an elegant, professional cover page followed by a page break."""
        author = author or self.author
        organization = organization or self.organization
        date_str = date_str or time.strftime("%B %d, %Y")

        # Top spacing
        p_top = self.doc.add_paragraph()
        p_top.paragraph_format.space_before = Pt(72)

        # Main Title
        p_title = self.doc.add_paragraph()
        p_title.alignment = WD_ALIGN_PARAGRAPH.LEFT
        p_title.paragraph_format.space_after = Pt(8)
        p_title.paragraph_format.line_spacing = 1.15
        r_title = p_title.add_run(title or self.title)
        r_title.font.name = self.theme.title_font
        r_title.font.size = Pt(28.0)
        r_title.font.bold = True
        r_title.font.color.rgb = self._rgb(self.theme.primary_rgb)

        # Accent Bar Divider
        p_bar = self.doc.add_paragraph()
        p_bar.paragraph_format.space_after = Pt(12)
        r_bar = p_bar.add_run("―" * 28)
        r_bar.font.name = self.theme.title_font
        r_bar.font.size = Pt(14.0)
        r_bar.font.bold = True
        r_bar.font.color.rgb = self._rgb(self.theme.accent_rgb)

        # Subtitle
        if subtitle:
            p_sub = self.doc.add_paragraph()
            p_sub.alignment = WD_ALIGN_PARAGRAPH.LEFT
            p_sub.paragraph_format.space_after = Pt(36)
            r_sub = p_sub.add_run(subtitle)
            r_sub.font.name = self.theme.body_font
            r_sub.font.size = Pt(13.5)
            r_sub.font.color.rgb = self._rgb(self.theme.secondary_rgb)

        # Abstract Callout Box on Cover (if provided)
        if abstract:
            self.add_callout(abstract, title="Executive Overview")
            p_sep = self.doc.add_paragraph()
            p_sep.paragraph_format.space_after = Pt(36)

        # Metadata Footer Block on Cover
        p_meta = self.doc.add_paragraph()
        p_meta.paragraph_format.space_before = Pt(48)
        p_meta.paragraph_format.space_after = Pt(4)

        if organization:
            r_org = p_meta.add_run(f"ORGANIZATION: {organization.upper()}\n")
            r_org.font.name = self.theme.body_font
            r_org.font.size = Pt(9.5)
            r_org.font.bold = True
            r_org.font.color.rgb = self._rgb(self.theme.muted_rgb)

        r_auth = p_meta.add_run(f"AUTHOR: {author}\n")
        r_auth.font.name = self.theme.body_font
        r_auth.font.size = Pt(10.5)
        r_auth.font.bold = True
        r_auth.font.color.rgb = self._rgb(self.theme.primary_rgb)

        r_date = p_meta.add_run(f"DATE: {date_str}")
        r_date.font.name = self.theme.body_font
        r_date.font.size = Pt(9.5)
        r_date.font.color.rgb = self._rgb(self.theme.muted_rgb)

        # Page break after cover page
        self.doc.add_page_break()

    def add_heading(
        self,
        text: str,
        level: int = 1,
        prefix: str = "",
    ) -> Any:
        """Appends a styled heading matching the theme hierarchy."""
        display_text = f"{prefix} {text}".strip() if prefix else text.strip()
        try:
            p = self.doc.add_paragraph(style=f"Heading {min(level, 9)}")
        except Exception:
            p = self.doc.add_paragraph()
        p.paragraph_format.keep_with_next = True

        if level == 1:
            p.paragraph_format.space_before = Pt(18)
            p.paragraph_format.space_after = Pt(6)
            run = p.add_run(display_text)
            run.font.name = self.theme.title_font
            run.font.size = Pt(18.0)
            run.font.bold = True
            run.font.color.rgb = self._rgb(self.theme.primary_rgb)
        elif level == 2:
            p.paragraph_format.space_before = Pt(14)
            p.paragraph_format.space_after = Pt(4)
            run = p.add_run(display_text)
            run.font.name = self.theme.title_font
            run.font.size = Pt(14.0)
            run.font.bold = True
            run.font.color.rgb = self._rgb(self.theme.secondary_rgb)
        else:
            p.paragraph_format.space_before = Pt(10)
            p.paragraph_format.space_after = Pt(2)
            run = p.add_run(display_text)
            run.font.name = self.theme.title_font
            run.font.size = Pt(12.0)
            run.font.bold = True
            run.font.italic = True
            run.font.color.rgb = self._rgb(self.theme.secondary_rgb)

        return p

    def add_paragraph(
        self,
        text: str,
        bold: bool = False,
        italic: bool = False,
        underline: bool = False,
        align: str = "left",
        space_after: Optional[float] = None,
    ) -> Any:
        """Appends a styled body paragraph."""
        p = self.doc.add_paragraph()
        p.paragraph_format.line_spacing = self.theme.line_spacing
        p.paragraph_format.space_after = Pt(space_after if space_after is not None else self.theme.space_after_p)

        align_map = {
            "left": WD_ALIGN_PARAGRAPH.LEFT,
            "center": WD_ALIGN_PARAGRAPH.CENTER,
            "right": WD_ALIGN_PARAGRAPH.RIGHT,
            "justify": WD_ALIGN_PARAGRAPH.JUSTIFY,
        }
        p.alignment = align_map.get(align.lower(), WD_ALIGN_PARAGRAPH.LEFT)

        run = p.add_run(text)
        run.font.name = self.theme.body_font
        run.font.size = Pt(11.0 if self.theme.name != "academic" else 12.0)
        run.font.bold = bold
        run.font.italic = italic
        run.font.underline = underline
        run.font.color.rgb = self._rgb(self.theme.text_rgb)
        return p

    def add_bullet_list(self, items: List[str]) -> None:
        """Appends formatted bullet points."""
        for item in items:
            p = self.doc.add_paragraph(style='List Bullet')
            p.paragraph_format.line_spacing = self.theme.line_spacing
            p.paragraph_format.space_after = Pt(3.0)
            run = p.add_run(item)
            run.font.name = self.theme.body_font
            run.font.size = Pt(10.5)
            run.font.color.rgb = self._rgb(self.theme.text_rgb)

    def add_numbered_list(self, items: List[str]) -> None:
        """Appends formatted numbered list items."""
        for item in items:
            p = self.doc.add_paragraph(style='List Number')
            p.paragraph_format.line_spacing = self.theme.line_spacing
            p.paragraph_format.space_after = Pt(3.0)
            run = p.add_run(item)
            run.font.name = self.theme.body_font
            run.font.size = Pt(10.5)
            run.font.color.rgb = self._rgb(self.theme.text_rgb)

    def add_table(
        self,
        headers: List[str],
        rows: List[List[Any]],
        title: str = "",
        col_widths: Optional[List[float]] = None,
        alignment: str = "center",
    ) -> Any:
        """
        Builds a professionally styled table with header coloring,
        subtle borders, cell padding, and alternating row shading.
        """
        if title:
            tp = self.doc.add_paragraph()
            tp.paragraph_format.space_before = Pt(10)
            tp.paragraph_format.space_after = Pt(4)
            tp.paragraph_format.keep_with_next = True
            trun = tp.add_run(f"Table: {title}")
            trun.font.name = self.theme.title_font
            trun.font.size = Pt(10.5)
            trun.font.bold = True
            trun.font.color.rgb = self._rgb(self.theme.secondary_rgb)

        num_cols = len(headers)
        table = self.doc.add_table(rows=len(rows) + 1, cols=num_cols)
        table.alignment = WD_TABLE_ALIGNMENT.CENTER

        # Table borders
        _set_table_borders(table, hex_color="CBD5E1")

        header_hex = _rgb_to_hex(self.theme.table_header_rgb)
        zebra_hex = _rgb_to_hex(self.theme.table_zebra_rgb)

        # Style Header Row
        hdr_cells = table.rows[0].cells
        for col_idx, text in enumerate(headers):
            cell = hdr_cells[col_idx]
            cell.text = str(text)
            _set_cell_background(cell, header_hex)
            _set_cell_margins(cell, top=140, bottom=140, left=160, right=160)

            for p in cell.paragraphs:
                p.alignment = WD_ALIGN_PARAGRAPH.LEFT
                for r in p.runs:
                    r.font.name = self.theme.title_font
                    r.font.size = Pt(10.0)
                    r.font.bold = True
                    r.font.color.rgb = RGBColor(255, 255, 255)

        # Repeat header on new pages
        trPr = table.rows[0]._tr.get_or_add_trPr()
        trPr.append(parse_xml(f'<w:tblHeader {nsdecls("w")}/>'))

        # Style Data Rows
        for r_idx, row_data in enumerate(rows, start=1):
            row_cells = table.rows[r_idx].cells
            is_zebra = (r_idx % 2 == 0)
            fill_color = zebra_hex if is_zebra else "FFFFFF"

            for c_idx, val in enumerate(row_data[:num_cols]):
                cell = row_cells[c_idx]
                cell.text = str(val) if val is not None else ""
                _set_cell_background(cell, fill_color)
                _set_cell_margins(cell, top=100, bottom=100, left=140, right=140)

                for p in cell.paragraphs:
                    p.paragraph_format.line_spacing = 1.1
                    p.paragraph_format.space_after = Pt(0)
                    for r in p.runs:
                        r.font.name = self.theme.body_font
                        r.font.size = Pt(9.5)
                        r.font.color.rgb = self._rgb(self.theme.text_rgb)

        # Column widths
        if col_widths and len(col_widths) == num_cols:
            for row in table.rows:
                for c_idx, w in enumerate(col_widths):
                    row.cells[c_idx].width = Inches(w)
        else:
            # Distribute equally based on 6.5 inch printable width
            default_w = Inches(6.5 / max(num_cols, 1))
            for row in table.rows:
                for cell in row.cells:
                    cell.width = default_w

        # Space after table
        p_after = self.doc.add_paragraph()
        p_after.paragraph_format.space_after = Pt(8)

        return table

    def add_image(
        self,
        query_or_path: str,
        caption: str = "",
        width_inches: float = 5.2,
        allow_network: bool = True,
    ) -> bool:
        """
        Inserts an image into the document centered with an italic caption.
        Returns True if image was successfully acquired and inserted.
        """
        path_obj = Path(query_or_path)
        img_path: Optional[Path] = None

        if path_obj.exists() and path_obj.is_file():
            img_path = path_obj
        else:
            img_service = get_image_service()
            res: ImageResult = img_service.acquire_image(
                query=query_or_path,
                topic=self.title,
                allow_network=allow_network,
                target_width=1200,
                target_height=800,
            )
            if res.success and res.path and res.path.exists():
                img_path = res.path

        if not img_path:
            logger.warning(f"[DocumentEngine] Image could not be acquired for '{query_or_path}'.")
            return False

        try:
            # Center paragraph for picture
            p_img = self.doc.add_paragraph()
            p_img.alignment = WD_ALIGN_PARAGRAPH.CENTER
            p_img.paragraph_format.space_before = Pt(12)
            p_img.paragraph_format.space_after = Pt(4)
            p_img.paragraph_format.keep_with_next = True

            run_img = p_img.add_run()
            run_img.add_picture(str(img_path), width=Inches(width_inches))

            # Caption paragraph
            if caption:
                p_cap = self.doc.add_paragraph()
                p_cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
                p_cap.paragraph_format.space_before = Pt(0)
                p_cap.paragraph_format.space_after = Pt(12)
                r_cap = p_cap.add_run(f"Figure: {caption}")
                r_cap.font.name = self.theme.body_font
                r_cap.font.size = Pt(9.0)
                r_cap.font.italic = True
                r_cap.font.color.rgb = self._rgb(self.theme.muted_rgb)

            return True
        except Exception as e:
            logger.error(f"[DocumentEngine] Failed to embed image {img_path}: {e}")
            return False

    def add_callout(self, text: str, title: str = "Key Note") -> Any:
        """Builds a single-cell callout box with an accent border and soft fill."""
        table = self.doc.add_table(rows=1, cols=1)
        table.alignment = WD_TABLE_ALIGNMENT.CENTER
        cell = table.cell(0, 0)
        cell.width = Inches(6.5)

        # Style box: thick left border, soft fill
        accent_hex = _rgb_to_hex(self.theme.accent_rgb)
        bg_hex = _rgb_to_hex(self.theme.callout_bg_rgb)
        _set_cell_background(cell, bg_hex)
        _set_cell_margins(cell, top=140, bottom=140, left=200, right=160)

        tblPr = table._tbl.tblPr
        borders_xml = (
            f'<w:tblBorders {nsdecls("w")}>'
            f'<w:left w:val="single" w:sz="24" w:space="0" w:color="{accent_hex}"/>'
            f'<w:top w:val="none"/>'
            f'<w:bottom w:val="none"/>'
            f'<w:right w:val="none"/>'
            f'</w:tblBorders>'
        )
        tblPr.append(parse_xml(borders_xml))

        p = cell.paragraphs[0]
        p.paragraph_format.space_after = Pt(2)
        r_title = p.add_run(f"[{title.upper()}]\n")
        r_title.font.name = self.theme.title_font
        r_title.font.size = Pt(9.5)
        r_title.font.bold = True
        r_title.font.color.rgb = self._rgb(self.theme.accent_rgb)

        r_body = p.add_run(text)
        r_body.font.name = self.theme.body_font
        r_body.font.size = Pt(10.0)
        r_body.font.italic = True
        r_body.font.color.rgb = self._rgb(self.theme.text_rgb)

        p_after = self.doc.add_paragraph()
        p_after.paragraph_format.space_after = Pt(6)
        return table

    def add_references(self, references: List[str]) -> None:
        """Appends formatted bibliography / references section."""
        self.add_heading("References", level=1)
        for idx, ref in enumerate(references, start=1):
            p = self.doc.add_paragraph()
            p.paragraph_format.space_after = Pt(4)
            p.paragraph_format.line_spacing = 1.15
            r_num = p.add_run(f"[{idx}] ")
            r_num.font.name = self.theme.body_font
            r_num.font.size = Pt(9.5)
            r_num.font.bold = True
            r_num.font.color.rgb = self._rgb(self.theme.primary_rgb)

            r_text = p.add_run(ref)
            r_text.font.name = self.theme.body_font
            r_text.font.size = Pt(9.5)
            r_text.font.color.rgb = self._rgb(self.theme.text_rgb)

    def add_page_break(self) -> None:
        """Inserts a clean page break."""
        self.doc.add_page_break()

    # ----------------- PLAN RENDERER -----------------

    def render_plan(self, plan: Dict[str, Any], allow_network: bool = True) -> int:
        """
        Renders a structured DocumentPlan into the Word document.
        Returns total sections built.
        """
        # 1. Cover Page
        include_cover = plan.get("include_cover", True)
        if include_cover:
            self.add_cover_page(
                title=plan.get("title", self.title),
                subtitle=plan.get("subtitle", ""),
                author=plan.get("author", self.author),
                date_str=plan.get("date"),
                organization=plan.get("organization", self.organization),
                abstract=plan.get("abstract"),
            )

        sections = plan.get("sections", [])
        total_sections = len(sections)

        for s_idx, sec in enumerate(sections, start=1):
            sec_title = sec.get("title", f"Section {s_idx}")
            level = sec.get("level", 1)
            self.add_heading(sec_title, level=level, prefix=sec.get("prefix", ""))

            # Paragraphs
            for para in sec.get("paragraphs", []):
                self.add_paragraph(para)

            # Bullets
            if sec.get("bullets"):
                self.add_bullet_list(sec["bullets"])

            # Numbered list
            if sec.get("numbered"):
                self.add_numbered_list(sec["numbered"])

            # Callout
            if sec.get("callout"):
                self.add_callout(sec["callout"], title=sec.get("callout_title", "Key Insight"))

            # Table
            if sec.get("table"):
                tbl_spec = sec["table"]
                self.add_table(
                    headers=tbl_spec.get("headers", []),
                    rows=tbl_spec.get("rows", []),
                    title=tbl_spec.get("title", ""),
                    col_widths=tbl_spec.get("col_widths"),
                )

            # Image
            if sec.get("image_query"):
                self.add_image(
                    query_or_path=sec["image_query"],
                    caption=sec.get("image_caption", ""),
                    allow_network=allow_network,
                )

            # Page break after section if specified
            if sec.get("page_break_after", False) and s_idx < total_sections:
                self.add_page_break()

        # References
        if plan.get("references"):
            self.add_references(plan["references"])

        return total_sections

    # ----------------- SAVE -----------------

    def save(self, destination: Optional[Union[str, Path]] = None) -> Path:
        """Saves the document to the specified or default Desktop path."""
        if destination:
            out_path = Path(destination).resolve()
        else:
            safe_name = self.title.lower().replace(" ", "_")
            safe_name = "".join(c for c in safe_name if c.isalnum() or c == "_")[:40]
            out_path = Path.home() / "Desktop" / f"{safe_name}_{int(time.time())}.docx"

        out_path.parent.mkdir(parents=True, exist_ok=True)
        self.doc.save(str(out_path))
        self.saved_path = out_path
        logger.info(f"[DocumentEngine] Saved document to {out_path} ({out_path.stat().st_size} bytes)")
        return out_path


# =====================================================================
# 4. DOCUMENT ENGINE MANAGER
# =====================================================================

class DocumentEngineManager:
    """
    Singleton manager managing document builder sessions, editing,
    inspection, and optional Office COM integration.
    """

    def __init__(self):
        self._sessions: Dict[str, DocumentSession] = {}

    def create_document(
        self,
        title: str,
        style: str = "professional",
        author: str = "JARVIS",
        organization: str = "",
    ) -> Dict[str, Any]:
        """Starts a new document authoring session."""
        session_id = f"doc_{uuid.uuid4().hex[:8]}"
        session = DocumentSession(
            session_id=session_id,
            title=title,
            style_name=style,
            author=author,
            organization=organization,
        )
        self._sessions[session_id] = session
        logger.info(f"[DocumentEngine] Created session '{session_id}' for '{title}' (style: {style})")
        return {
            "success": True,
            "action": "create_document",
            "message": f"Document session '{session_id}' created for '{title}'.",
            "data": {
                "session_id": session_id,
                "title": title,
                "style": session.theme.name,
                "author": author,
            }
        }

    def add_section(
        self,
        session_id: str,
        title: str,
        level: int = 1,
        paragraphs: Optional[List[str]] = None,
        bullets: Optional[List[str]] = None,
        table_headers: Optional[List[str]] = None,
        table_rows: Optional[List[List[Any]]] = None,
        table_title: str = "",
        image_query: str = "",
        image_caption: str = "",
        callout: str = "",
        page_break_after: bool = False,
        allow_network: bool = True,
    ) -> Dict[str, Any]:
        """Appends a section to an active document session."""
        session = self._sessions.get(session_id)
        if not session:
            return {"success": False, "action": "add_section", "error": f"Session '{session_id}' not found."}

        session.add_heading(title, level=level)

        if paragraphs:
            for p in paragraphs:
                session.add_paragraph(p)

        if bullets:
            session.add_bullet_list(bullets)

        if callout:
            session.add_callout(callout)

        table_created = False
        if table_headers and table_rows:
            session.add_table(headers=table_headers, rows=table_rows, title=table_title)
            table_created = True

        image_created = False
        if image_query:
            image_created = session.add_image(
                query_or_path=image_query,
                caption=image_caption,
                allow_network=allow_network,
            )

        if page_break_after:
            session.add_page_break()

        return {
            "success": True,
            "action": "add_section",
            "message": f"Section '{title}' added to session '{session_id}'.",
            "data": {
                "session_id": session_id,
                "title": title,
                "table_created": table_created,
                "image_created": image_created,
            }
        }

    def render_plan(
        self,
        session_id: str,
        plan: Dict[str, Any],
        allow_network: bool = True,
    ) -> Dict[str, Any]:
        """Renders an entire structured plan into an active session."""
        session = self._sessions.get(session_id)
        if not session:
            return {"success": False, "action": "render_plan", "error": f"Session '{session_id}' not found."}

        total_sections = session.render_plan(plan, allow_network=allow_network)
        return {
            "success": True,
            "action": "render_plan",
            "message": f"Rendered plan with {total_sections} sections.",
            "data": {
                "session_id": session_id,
                "sections_count": total_sections,
            }
        }

    def save_document(
        self,
        session_id: str,
        file_path: str = "",
    ) -> Dict[str, Any]:
        """Persists document to disk."""
        session = self._sessions.get(session_id)
        if not session:
            return {"success": False, "action": "save_document", "error": f"Session '{session_id}' not found."}

        saved_path = session.save(file_path if file_path else None)
        size_bytes = saved_path.stat().st_size if saved_path.exists() else 0

        return {
            "success": True,
            "action": "save_document",
            "message": f"Document saved successfully to {saved_path}.",
            "data": {
                "session_id": session_id,
                "file_path": str(saved_path),
                "size_bytes": size_bytes,
            }
        }

    def edit_document(
        self,
        file_path: str,
        operations: List[Dict[str, Any]],
        output_path: Optional[str] = None,
        overwrite: bool = False,
    ) -> Dict[str, Any]:
        """
        Applies modifications to an existing .docx file.
        Safely saves to _updated.docx by default unless overwrite is True.
        """
        src = Path(file_path).resolve()
        if not src.exists():
            return {"success": False, "action": "edit_document", "error": f"File does not exist: {file_path}"}

        try:
            doc = Document(str(src))
            theme = get_doc_theme("professional")

            for op in operations:
                op_type = op.get("op", op.get("action", "")).lower()

                if op_type in ("append_section", "add_section"):
                    sec_title = op.get("title", "")
                    if sec_title:
                        p = doc.add_paragraph()
                        p.paragraph_format.space_before = Pt(16)
                        p.paragraph_format.space_after = Pt(4)
                        p.paragraph_format.keep_with_next = True
                        r = p.add_run(sec_title)
                        r.font.name = theme.title_font
                        r.font.size = Pt(16.0)
                        r.font.bold = True
                        r.font.color.rgb = RGBColor(15, 23, 42)

                    for para_text in op.get("paragraphs", []):
                        p = doc.add_paragraph()
                        p.paragraph_format.line_spacing = 1.15
                        p.paragraph_format.space_after = Pt(6)
                        r = p.add_run(para_text)
                        r.font.name = theme.body_font
                        r.font.size = Pt(11.0)

                    for bullet_text in op.get("bullets", []):
                        p = doc.add_paragraph(style='List Bullet')
                        p.paragraph_format.space_after = Pt(3)
                        r = p.add_run(bullet_text)
                        r.font.name = theme.body_font
                        r.font.size = Pt(10.5)

                elif op_type in ("replace_text", "find_and_replace"):
                    find_str = op.get("find", "")
                    replace_str = op.get("replace", "")
                    if find_str:
                        # Replace in paragraphs
                        for p in doc.paragraphs:
                            if find_str in p.text:
                                p.text = p.text.replace(find_str, replace_str)
                        # Replace in tables
                        for table in doc.tables:
                            for row in table.rows:
                                for cell in row.cells:
                                    if find_str in cell.text:
                                        cell.text = cell.text.replace(find_str, replace_str)

                elif op_type in ("add_table", "append_table"):
                    headers = op.get("headers", [])
                    rows = op.get("rows", [])
                    if headers:
                        table = doc.add_table(rows=len(rows) + 1, cols=len(headers))
                        table.alignment = WD_TABLE_ALIGNMENT.CENTER
                        _set_table_borders(table)
                        hdr_cells = table.rows[0].cells
                        for c_idx, h in enumerate(headers):
                            hdr_cells[c_idx].text = str(h)
                            _set_cell_background(hdr_cells[c_idx], "0F172A")
                            for p in hdr_cells[c_idx].paragraphs:
                                for r in p.runs:
                                    r.font.bold = True
                                    r.font.color.rgb = RGBColor(255, 255, 255)
                        for r_idx, rdata in enumerate(rows, start=1):
                            row_cells = table.rows[r_idx].cells
                            for c_idx, val in enumerate(rdata[:len(headers)]):
                                row_cells[c_idx].text = str(val)

                elif op_type in ("add_page_break", "page_break"):
                    doc.add_page_break()

            # Determine destination
            if output_path:
                dest = Path(output_path).resolve()
            elif overwrite:
                dest = src
            else:
                dest = src.parent / f"{src.stem}_updated{src.suffix}"

            dest.parent.mkdir(parents=True, exist_ok=True)
            doc.save(str(dest))

            return {
                "success": True,
                "action": "edit_document",
                "message": f"Document updated successfully: {dest.name}",
                "data": {
                    "source_path": str(src),
                    "file_path": str(dest),
                    "operations_applied": len(operations),
                    "size_bytes": dest.stat().st_size,
                }
            }
        except Exception as e:
            logger.error(f"[DocumentEngine] Edit failed on {src}: {e}")
            return {
                "success": False,
                "action": "edit_document",
                "error": f"Failed to edit document: {e}",
            }

    def inspect_document(self, file_path: str) -> Dict[str, Any]:
        """
        Deep structural inspection of any .docx file using python-docx.
        Extracts paragraph counts, heading hierarchy, tables, images, and words.
        """
        path = Path(file_path).resolve()
        if not path.exists():
            return {
                "success": False,
                "action": "inspect_document",
                "error": f"File does not exist: {file_path}",
                "data": {"exists": False}
            }

        try:
            doc = Document(str(path))
            paragraphs = []
            headings = []
            word_count = 0
            image_count = 0

            # Count inline pictures in docx XML
            for rel in doc.part.rels.values():
                if "image" in rel.target_ref:
                    image_count += 1

            for p in doc.paragraphs:
                txt = p.text.strip()
                if txt:
                    paragraphs.append(txt)
                    word_count += len(txt.split())
                    # Detect headings
                    is_heading = (
                        (p.style and p.style.name.startswith("Heading"))
                        or (p.runs and any(
                            r.bold and r.font.size and r.font.size.pt >= 11.5
                            for r in p.runs
                        ))
                    )
                    if is_heading:
                        headings.append({
                            "text": txt,
                            "style": p.style.name if p.style else "Normal",
                        })

            tables_info = []
            for t_idx, tbl in enumerate(doc.tables, start=1):
                tables_info.append({
                    "table_index": t_idx,
                    "rows": len(tbl.rows),
                    "cols": len(tbl.columns),
                })

            return {
                "success": True,
                "action": "inspect_document",
                "message": f"Inspected {path.name}: {len(paragraphs)} paragraphs, {len(headings)} headings, {len(tables_info)} tables, {image_count} images.",
                "data": {
                    "exists": True,
                    "file_path": str(path),
                    "size_bytes": path.stat().st_size,
                    "paragraph_count": len(paragraphs),
                    "heading_count": len(headings),
                    "headings": [h["text"] for h in headings],
                    "table_count": len(tables_info),
                    "tables": tables_info,
                    "image_count": image_count,
                    "word_count": word_count,
                    "sample_paragraphs": paragraphs[:4],
                }
            }
        except Exception as e:
            return {
                "success": False,
                "action": "inspect_document",
                "error": f"Failed to inspect document: {e}",
                "data": {"exists": True, "corrupt": True}
            }

    def open_in_word(self, file_path: str) -> Dict[str, Any]:
        """Opens the Word document in Microsoft Word for the user."""
        path = Path(file_path).resolve()
        if not path.exists():
            return {"success": False, "error": f"File not found: {path}"}

        try:
            import win32com.client
            word_app = win32com.client.Dispatch("Word.Application")
            word_app.Visible = True
            word_app.Documents.Open(str(path))
            return {
                "success": True,
                "action": "open_in_word",
                "message": f"Opened {path.name} in Microsoft Word.",
            }
        except Exception as com_err:
            try:
                os.startfile(str(path))
                return {
                    "success": True,
                    "action": "open_in_word",
                    "message": f"Launched {path.name} via Windows shell.",
                }
            except Exception as shell_err:
                return {
                    "success": False,
                    "action": "open_in_word",
                    "error": f"Could not launch Word: {com_err} / {shell_err}",
                }

    def validate_via_word_com(self, file_path: str) -> Dict[str, Any]:
        """
        Optional native Word validation via COM.
        Verifies that Microsoft Word can parse the file and extracts genuine page count.
        """
        path = Path(file_path).resolve()
        if not path.exists():
            return {"success": False, "error": f"File not found: {path}"}

        try:
            import win32com.client
            word_app = win32com.client.Dispatch("Word.Application")
            word_app.Visible = False
            doc = word_app.Documents.Open(str(path), ReadOnly=True, Visible=False)
            pages = doc.ComputeStatistics(2)  # wdStatisticPages = 2
            words = doc.ComputeStatistics(0)  # wdStatisticWords = 0
            doc.Close(False)
            word_app.Quit()

            return {
                "success": True,
                "action": "validate_via_word_com",
                "message": f"Word COM verified: {pages} pages, {words} words.",
                "data": {
                    "pages": pages,
                    "words": words,
                    "com_verified": True,
                }
            }
        except Exception as e:
            return {
                "success": False,
                "action": "validate_via_word_com",
                "error": f"Word COM unavailable or failed: {e}",
                "data": {"com_verified": False}
            }


# Singleton accessor
_default_doc_manager: Optional[DocumentEngineManager] = None


def get_document_manager() -> DocumentEngineManager:
    global _default_doc_manager
    if _default_doc_manager is None:
        _default_doc_manager = DocumentEngineManager()
    return _default_doc_manager
