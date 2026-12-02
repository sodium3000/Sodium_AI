"""
specialists/spreadsheet_engine.py — Professional Excel (.xlsx) Specialist for JARVIS

Dual-Engine Architecture:
1. openpyxl: Primary headless, 100% deterministic, offline creation, styling, formulas, charts.
2. pandas: Tabular data analysis, descriptive statistics, and dataset summarization.
3. win32com.client (Excel COM): Native workbook validation and application launching.

Supports:
- Professional spreadsheet styles (academic, engineering, financial, data_analysis, attendance, marksheet, inventory, project_tracking)
- Workbooks, multiple worksheets, sheet renaming, row/column operations
- Advanced cell styling: typography, fills, thin/double borders, alignment, text wrap
- Reusable formulas instead of hard-coded values: SUM, AVERAGE, MIN, MAX, COUNT, COUNTIF, IF, percentages
- Summary/Totals rows with top-thin and bottom-double accounting borders
- Auto column width calculation and frozen header panes
- OpenPyXL charts: BarChart, ColumnChart, LineChart, PieChart with category labels
- Conditional formatting: highlight below/above thresholds, color scales
- Non-destructive editing of existing .xlsx files (default: _updated.xlsx)
- Tabular data analysis via pandas with summary worksheet generation
- Deep structural inspection and verification
"""

from __future__ import annotations

import logging
import os
import sys
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

import openpyxl
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter
from openpyxl.chart import BarChart, LineChart, PieChart, Reference
from openpyxl.formatting.rule import CellIsRule, ColorScaleRule

logger = logging.getLogger("JARVIS_SPREADSHEET_ENGINE")


# =====================================================================
# 1. DESIGN THEMES & STYLES
# =====================================================================

@dataclass(frozen=True)
class SpreadsheetTheme:
    name: str
    font_name: str
    header_fill_hex: str        # e.g. "0F172A" (Slate 900)
    header_font_hex: str        # e.g. "FFFFFF"
    accent_fill_hex: str        # e.g. "0EA5E9"
    zebra_fill_hex: str         # e.g. "F8FAFC"
    title_fill_hex: str         # e.g. "1E293B"
    border_color_hex: str       # e.g. "CBD5E1"
    total_fill_hex: str         # e.g. "F1F5F9"
    highlight_bad_hex: str      # e.g. "FEE2E2" (Soft red)
    highlight_good_hex: str     # e.g. "DCFCE7" (Soft green)


SPREADSHEET_THEMES: Dict[str, SpreadsheetTheme] = {
    "academic": SpreadsheetTheme(
        name="academic",
        font_name="Calibri",
        header_fill_hex="1E3A8A",      # Deep blue 900
        header_font_hex="FFFFFF",
        accent_fill_hex="2563EB",
        zebra_fill_hex="F0F7FF",
        title_fill_hex="172554",
        border_color_hex="BFDBFE",
        total_fill_hex="DBEAFE",
        highlight_bad_hex="FEE2E2",
        highlight_good_hex="DCFCE7",
    ),
    "marksheet": SpreadsheetTheme(
        name="marksheet",
        font_name="Segoe UI",
        header_fill_hex="1E293B",      # Slate 800
        header_font_hex="FFFFFF",
        accent_fill_hex="3B82F6",
        zebra_fill_hex="F8FAFC",
        title_fill_hex="0F172A",
        border_color_hex="CBD5E1",
        total_fill_hex="E2E8F0",
        highlight_bad_hex="FEE2E2",
        highlight_good_hex="DCFCE7",
    ),
    "engineering": SpreadsheetTheme(
        name="engineering",
        font_name="Segoe UI",
        header_fill_hex="0F172A",      # High contrast slate
        header_font_hex="FFFFFF",
        accent_fill_hex="0E7490",      # Cyan 700
        zebra_fill_hex="F0F9FF",      # Alice/cyan tint
        title_fill_hex="082F49",      # Dark cyan
        border_color_hex="94A3B8",
        total_fill_hex="E0F2FE",
        highlight_bad_hex="FEE2E2",
        highlight_good_hex="CCFBF1",
    ),
    "financial": SpreadsheetTheme(
        name="financial",
        font_name="Calibri",
        header_fill_hex="064E3B",      # Deep emerald 900
        header_font_hex="FFFFFF",
        accent_fill_hex="059669",      # Emerald 600
        zebra_fill_hex="F0FDF4",      # Soft mint tint
        title_fill_hex="022C22",
        border_color_hex="A7F3D0",
        total_fill_hex="D1FAE5",
        highlight_bad_hex="FEE2E2",
        highlight_good_hex="DCFCE7",
    ),
    "data_analysis": SpreadsheetTheme(
        name="data_analysis",
        font_name="Segoe UI",
        header_fill_hex="312E81",      # Indigo 900
        header_font_hex="FFFFFF",
        accent_fill_hex="4F46E5",      # Indigo 600
        zebra_fill_hex="EEF2FF",      # Soft indigo tint
        title_fill_hex="1E1B4B",
        border_color_hex="C7D2FE",
        total_fill_hex="E0E7FF",
        highlight_bad_hex="FEE2E2",
        highlight_good_hex="DCFCE7",
    ),
    "attendance": SpreadsheetTheme(
        name="attendance",
        font_name="Calibri",
        header_fill_hex="0369A1",      # Sky 700
        header_font_hex="FFFFFF",
        accent_fill_hex="0284C7",
        zebra_fill_hex="F0F9FF",
        title_fill_hex="0C4A6E",
        border_color_hex="BAE6FD",
        total_fill_hex="E0F2FE",
        highlight_bad_hex="FEE2E2",
        highlight_good_hex="DCFCE7",
    ),
    "inventory": SpreadsheetTheme(
        name="inventory",
        font_name="Segoe UI",
        header_fill_hex="334155",      # Slate 700
        header_font_hex="FFFFFF",
        accent_fill_hex="0D9488",      # Teal 600
        zebra_fill_hex="F8FAFC",
        title_fill_hex="1E293B",
        border_color_hex="CBD5E1",
        total_fill_hex="E2E8F0",
        highlight_bad_hex="FEE2E2",
        highlight_good_hex="DCFCE7",
    ),
    "project_tracking": SpreadsheetTheme(
        name="project_tracking",
        font_name="Segoe UI",
        header_fill_hex="1E293B",      # Slate 800
        header_font_hex="FFFFFF",
        accent_fill_hex="6366F1",      # Indigo
        zebra_fill_hex="F8FAFC",
        title_fill_hex="0F172A",
        border_color_hex="CBD5E1",
        total_fill_hex="EEF2FF",
        highlight_bad_hex="FEE2E2",
        highlight_good_hex="DCFCE7",
    ),
}


def get_sheet_theme(style_name: str) -> SpreadsheetTheme:
    clean = (style_name or "").strip().lower()
    for k, v in SPREADSHEET_THEMES.items():
        if k in clean:
            return v
    if "mark" in clean or "grade" in clean or "score" in clean:
        return SPREADSHEET_THEMES["marksheet"]
    if "attend" in clean:
        return SPREADSHEET_THEMES["attendance"]
    if "finan" in clean or "budget" in clean or "money" in clean or "cost" in clean or "expens" in clean:
        return SPREADSHEET_THEMES["financial"]
    if "eng" in clean or "sensor" in clean or "tech" in clean:
        return SPREADSHEET_THEMES["engineering"]
    if "invent" in clean or "stock" in clean:
        return SPREADSHEET_THEMES["inventory"]
    if "analy" in clean or "data" in clean or "metric" in clean:
        return SPREADSHEET_THEMES["data_analysis"]
    if "project" in clean or "track" in clean or "task" in clean:
        return SPREADSHEET_THEMES["project_tracking"]
    return SPREADSHEET_THEMES["academic"]


# =====================================================================
# 2. SPREADSHEET SESSION
# =====================================================================

class SpreadsheetSession:
    """
    Active builder session managing an openpyxl workbook with rich styling,
    formulas, charts, and sheet management.
    """

    def __init__(
        self,
        session_id: str,
        title: str,
        style_name: str = "academic",
        workbook_path: Optional[Path] = None,
    ):
        self.id = session_id
        self.title = title
        self.style_name = style_name
        self.theme = get_sheet_theme(style_name)
        self.saved_path: Optional[Path] = None

        if workbook_path and Path(workbook_path).exists():
            self.wb = load_workbook(str(workbook_path))
            self.is_new = False
        else:
            self.wb = Workbook()
            self.is_new = True
            # Setup default initial sheet
            ws = self.wb.active
            ws.title = "Overview"

    def get_or_create_sheet(self, sheet_name: str):
        """Returns the requested worksheet, creating it if absent."""
        clean_name = sheet_name.strip()[:31]  # Excel 31-char sheet name limit
        if clean_name in self.wb.sheetnames:
            return self.wb[clean_name]
        ws = self.wb.create_sheet(title=clean_name)
        return ws

    def rename_sheet(self, old_name: str, new_name: str) -> bool:
        """Renames an existing sheet."""
        if old_name in self.wb.sheetnames:
            self.wb[old_name].title = new_name.strip()[:31]
            return True
        return False

    def write_table(
        self,
        sheet_name: str,
        start_row: int,
        start_col: int,
        headers: List[str],
        data: List[List[Any]],
        title: str = "",
        add_summary_row: bool = False,
        summary_ops: Optional[Dict[str, str]] = None,  # e.g. {"Marks": "AVERAGE", "Total": "SUM"}
        number_formats: Optional[Dict[str, str]] = None,  # e.g. {"Percentage": "0.0%", "Amount": "$#,##0.00"}
        highlight_fails: bool = False,
        fail_threshold: float = 40.0,
        fail_col_name: str = "",
    ) -> Dict[str, Any]:
        """
        Builds a complete, professionally formatted table with:
        - Title banner (merged, styled font, accent background)
        - Header row (dark theme fill, white bold text, center/left alignment, borders)
        - Data rows (proper data types, optional zebra striping, borders)
        - Summary/Totals row with EXCEL FORMULAS (=SUM, =AVERAGE, etc.) and accounting double-underline
        - Auto-width columns with safety padding
        - Frozen header panes
        - Conditional formatting (e.g. failing scores highlighted)
        """
        ws = self.get_or_create_sheet(sheet_name)
        num_cols = len(headers)
        current_row = start_row

        # Border styles
        thin_side = Side(style='thin', color=self.theme.border_color_hex)
        cell_border = Border(left=thin_side, right=thin_side, top=thin_side, bottom=thin_side)

        double_bottom = Side(style='double', color="0F172A")
        thin_top = Side(style='thin', color="0F172A")
        summary_border = Border(top=thin_top, bottom=double_bottom, left=thin_side, right=thin_side)

        # ----------------- 1. TITLE BANNER -----------------
        if title:
            end_col = start_col + num_cols - 1
            ws.merge_cells(
                start_row=current_row, start_column=start_col,
                end_row=current_row, end_column=end_col
            )
            title_cell = ws.cell(row=current_row, column=start_col, value=title.upper())
            title_cell.font = Font(name=self.theme.font_name, size=13, bold=True, color="FFFFFF")
            title_cell.fill = PatternFill(start_color=self.theme.title_fill_hex, end_color=self.theme.title_fill_hex, fill_type="solid")
            title_cell.alignment = Alignment(horizontal="center", vertical="center")
            ws.row_dimensions[current_row].height = 28

            # Fill borders across merged title cells
            for c in range(start_col, end_col + 1):
                ws.cell(row=current_row, column=c).border = cell_border
                ws.cell(row=current_row, column=c).fill = PatternFill(start_color=self.theme.title_fill_hex, end_color=self.theme.title_fill_hex, fill_type="solid")

            current_row += 1

        # ----------------- 2. HEADER ROW -----------------
        header_row_idx = current_row
        ws.row_dimensions[header_row_idx].height = 24

        for c_idx, h_text in enumerate(headers):
            col = start_col + c_idx
            cell = ws.cell(row=header_row_idx, column=col, value=str(h_text))
            cell.font = Font(name=self.theme.font_name, size=11, bold=True, color=self.theme.header_font_hex)
            cell.fill = PatternFill(start_color=self.theme.header_fill_hex, end_color=self.theme.header_fill_hex, fill_type="solid")
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            cell.border = cell_border

        current_row += 1
        data_start_row = current_row

        # ----------------- 3. DATA ROWS -----------------
        for r_offset, row_values in enumerate(data):
            r_num = current_row
            is_zebra = (r_offset % 2 == 1)
            row_fill_hex = self.theme.zebra_fill_hex if is_zebra else "FFFFFF"
            ws.row_dimensions[r_num].height = 20

            for c_offset, val in enumerate(row_values[:num_cols]):
                c_num = start_col + c_offset
                cell = ws.cell(row=r_num, column=c_num)

                # Set value (detect formula strings)
                if isinstance(val, str) and val.startswith("="):
                    cell.value = val
                else:
                    cell.value = val

                cell.font = Font(name=self.theme.font_name, size=10.5)
                cell.fill = PatternFill(start_color=row_fill_hex, end_color=row_fill_hex, fill_type="solid")
                cell.border = cell_border

                # Alignment & Number Formatting
                h_name = headers[c_offset]
                fmt = number_formats.get(h_name) if number_formats else None

                if fmt:
                    cell.number_format = fmt

                if isinstance(val, (int, float)):
                    cell.alignment = Alignment(horizontal="right", vertical="center")
                else:
                    cell.alignment = Alignment(horizontal="left" if c_offset > 0 else "center", vertical="center")

            current_row += 1

        data_end_row = current_row - 1

        # ----------------- 4. SUMMARY / FORMULA TOTALS ROW -----------------
        summary_row_idx = None
        formulas_written = []

        if add_summary_row and len(data) > 0:
            summary_row_idx = current_row
            ws.row_dimensions[summary_row_idx].height = 22

            # First column label
            first_cell = ws.cell(row=summary_row_idx, column=start_col, value="Summary / Total")
            first_cell.font = Font(name=self.theme.font_name, size=11, bold=True, color="0F172A")
            first_cell.fill = PatternFill(start_color=self.theme.total_fill_hex, end_color=self.theme.total_fill_hex, fill_type="solid")
            first_cell.border = summary_border
            first_cell.alignment = Alignment(horizontal="left", vertical="center")

            for c_offset in range(1, num_cols):
                c_num = start_col + c_offset
                h_name = headers[c_offset]
                col_letter = get_column_letter(c_num)
                cell = ws.cell(row=summary_row_idx, column=c_num)
                cell.font = Font(name=self.theme.font_name, size=11, bold=True, color="0F172A")
                cell.fill = PatternFill(start_color=self.theme.total_fill_hex, end_color=self.theme.total_fill_hex, fill_type="solid")
                cell.border = summary_border

                op_type = None
                if summary_ops and h_name in summary_ops:
                    op_type = summary_ops[h_name].upper()
                else:
                    # Heuristic detection for numeric columns
                    sample_vals = [r[c_offset] for r in data if len(r) > c_offset]
                    has_numbers = any(isinstance(v, (int, float)) for v in sample_vals)
                    if has_numbers:
                        if any(k in h_name.lower() for k in ("avg", "average", "mean", "rate", "percent", "%")):
                            op_type = "AVERAGE"
                        else:
                            op_type = "SUM"

                if op_type:
                    formula_str = f"={op_type}({col_letter}{data_start_row}:{col_letter}{data_end_row})"
                    cell.value = formula_str
                    formulas_written.append(formula_str)

                    fmt = number_formats.get(h_name) if number_formats else None
                    if fmt:
                        cell.number_format = fmt
                    elif op_type == "AVERAGE":
                        cell.number_format = "0.00"

                    cell.alignment = Alignment(horizontal="right", vertical="center")
                else:
                    cell.value = ""

            current_row += 1

        # ----------------- 5. AUTO-ADJUST COLUMN WIDTHS -----------------
        for c_offset in range(num_cols):
            c_num = start_col + c_offset
            col_letter = get_column_letter(c_num)
            max_len = len(str(headers[c_offset]))
            for r in range(data_start_row, (summary_row_idx or data_end_row) + 1):
                val = ws.cell(row=r, column=c_num).value
                if val:
                    max_len = max(max_len, len(str(val)))
            ws.column_dimensions[col_letter].width = max(max_len + 4, 12)

        # ----------------- 6. FREEZE PANES -----------------
        # Freeze below the header row so header stays fixed on scroll
        freeze_cell = f"A{header_row_idx + 1}"
        ws.freeze_panes = ws[freeze_cell]

        # ----------------- 7. CONDITIONAL FORMATTING -----------------
        if highlight_fails and fail_col_name in headers:
            fail_idx = headers.index(fail_col_name)
            fail_col_letter = get_column_letter(start_col + fail_idx)
            cell_range = f"{fail_col_letter}{data_start_row}:{fail_col_letter}{data_end_row}"

            red_fill = PatternFill(start_color=self.theme.highlight_bad_hex, end_color=self.theme.highlight_bad_hex, fill_type="solid")
            red_font = Font(name=self.theme.font_name, color="991B1B", bold=True)
            ws.conditional_formatting.add(
                cell_range,
                CellIsRule(operator='lessThan', formula=[str(fail_threshold)], stopIfTrue=True, fill=red_fill, font=red_font)
            )

        return {
            "success": True,
            "sheet_name": sheet_name,
            "header_row": header_row_idx,
            "data_rows_count": len(data),
            "data_start_row": data_start_row,
            "data_end_row": data_end_row,
            "summary_row": summary_row_idx,
            "formulas": formulas_written,
        }

    def add_chart(
        self,
        sheet_name: str,
        chart_type: str = "bar",           # 'bar', 'col', 'line', 'pie'
        title: str = "Data Chart",
        data_sheet: Optional[str] = None,
        min_col: int = 2,
        min_row: int = 1,
        max_col: int = 2,
        max_row: int = 10,
        cats_min_col: int = 1,
        cats_max_col: int = 1,
        cats_min_row: int = 2,
        cats_max_row: int = 10,
        placement: str = "H2",
        width: int = 16,
        height: int = 10,
    ) -> bool:
        """
        Creates and positions an OpenPyXL chart on the specified worksheet.
        """
        target_ws = self.get_or_create_sheet(sheet_name)
        source_ws = self.get_or_create_sheet(data_sheet) if data_sheet else target_ws

        c_type = chart_type.lower()
        if c_type in ("bar", "horizontal_bar"):
            chart = BarChart()
            chart.type = "bar"
        elif c_type in ("col", "column", "column_bar"):
            chart = BarChart()
            chart.type = "col"
        elif c_type in ("line", "lines"):
            chart = LineChart()
        elif c_type in ("pie", "pie_chart"):
            chart = PieChart()
        else:
            chart = BarChart()
            chart.type = "col"

        chart.title = title
        chart.style = 10
        chart.width = width
        chart.height = height

        data_ref = Reference(source_ws, min_col=min_col, min_row=min_row, max_col=max_col, max_row=max_row)
        chart.add_data(data_ref, titles_from_data=True)

        if cats_min_col and cats_min_row:
            cats_ref = Reference(source_ws, min_col=cats_min_col, min_row=cats_min_row, max_col=cats_max_col, max_row=cats_max_row)
            chart.set_categories(cats_ref)

        target_ws.add_chart(chart, placement)
        logger.info(f"[SpreadsheetEngine] Added {c_type} chart '{title}' at {placement} on sheet '{sheet_name}'.")
        return True

    def save(self, destination: Optional[Union[str, Path]] = None) -> Path:
        """Persists the workbook to disk."""
        if destination:
            out_path = Path(destination).resolve()
        else:
            safe_name = self.title.lower().replace(" ", "_")
            safe_name = "".join(c for c in safe_name if c.isalnum() or c == "_")[:40]
            out_path = Path.home() / "Desktop" / f"{safe_name}_{int(time.time())}.xlsx"

        out_path.parent.mkdir(parents=True, exist_ok=True)
        self.wb.save(str(out_path))
        self.saved_path = out_path
        logger.info(f"[SpreadsheetEngine] Saved workbook to {out_path} ({out_path.stat().st_size} bytes)")
        return out_path


# =====================================================================
# 3. SPREADSHEET ENGINE MANAGER
# =====================================================================

class SpreadsheetEngineManager:
    """
    Singleton manager maintaining spreadsheet builder sessions,
    editing existing .xlsx files, data analysis via pandas, and inspection.
    """

    def __init__(self):
        self._sessions: Dict[str, SpreadsheetSession] = {}

    def create_workbook(
        self,
        title: str,
        style: str = "academic",
    ) -> Dict[str, Any]:
        """Creates a new workbook authoring session."""
        session_id = f"sheet_{uuid.uuid4().hex[:8]}"
        session = SpreadsheetSession(
            session_id=session_id,
            title=title,
            style_name=style,
        )
        self._sessions[session_id] = session
        logger.info(f"[SpreadsheetEngine] Created session '{session_id}' for '{title}' (style: {style})")
        return {
            "success": True,
            "action": "create_workbook",
            "message": f"Spreadsheet session '{session_id}' created for '{title}'.",
            "data": {
                "session_id": session_id,
                "title": title,
                "style": session.theme.name,
            }
        }

    def add_table(
        self,
        session_id: str,
        sheet_name: str,
        headers: List[str],
        data: List[List[Any]],
        title: str = "",
        start_row: int = 1,
        start_col: int = 1,
        add_summary_row: bool = False,
        summary_ops: Optional[Dict[str, str]] = None,
        number_formats: Optional[Dict[str, str]] = None,
        highlight_fails: bool = False,
        fail_threshold: float = 40.0,
        fail_col_name: str = "",
    ) -> Dict[str, Any]:
        """Adds a styled table to an active session sheet."""
        session = self._sessions.get(session_id)
        if not session:
            return {"success": False, "action": "add_table", "error": f"Session '{session_id}' not found."}

        res = session.write_table(
            sheet_name=sheet_name,
            start_row=start_row,
            start_col=start_col,
            headers=headers,
            data=data,
            title=title,
            add_summary_row=add_summary_row,
            summary_ops=summary_ops,
            number_formats=number_formats,
            highlight_fails=highlight_fails,
            fail_threshold=fail_threshold,
            fail_col_name=fail_col_name,
        )
        return {
            "success": True,
            "action": "add_table",
            "message": f"Table '{title or sheet_name}' written ({len(data)} rows).",
            "data": res,
        }

    def add_chart(
        self,
        session_id: str,
        sheet_name: str,
        chart_type: str = "col",
        title: str = "Chart",
        data_sheet: Optional[str] = None,
        min_col: int = 2,
        min_row: int = 1,
        max_col: int = 2,
        max_row: int = 10,
        cats_min_col: int = 1,
        cats_max_col: int = 1,
        cats_min_row: int = 2,
        cats_max_row: int = 10,
        placement: str = "H2",
    ) -> Dict[str, Any]:
        """Inserts a chart into an active session worksheet."""
        session = self._sessions.get(session_id)
        if not session:
            return {"success": False, "action": "add_chart", "error": f"Session '{session_id}' not found."}

        ok = session.add_chart(
            sheet_name=sheet_name,
            chart_type=chart_type,
            title=title,
            data_sheet=data_sheet,
            min_col=min_col,
            min_row=min_row,
            max_col=max_col,
            max_row=max_row,
            cats_min_col=cats_min_col,
            cats_max_col=cats_max_col,
            cats_min_row=cats_min_row,
            cats_max_row=cats_max_row,
            placement=placement,
        )
        return {
            "success": ok,
            "action": "add_chart",
            "message": f"Chart '{title}' ({chart_type}) added at {placement}.",
            "data": {"chart_title": title, "placement": placement}
        }

    def save_workbook(
        self,
        session_id: str,
        file_path: str = "",
    ) -> Dict[str, Any]:
        """Saves active workbook session to disk."""
        session = self._sessions.get(session_id)
        if not session:
            return {"success": False, "action": "save_workbook", "error": f"Session '{session_id}' not found."}

        saved_path = session.save(file_path if file_path else None)
        size_bytes = saved_path.stat().st_size if saved_path.exists() else 0

        return {
            "success": True,
            "action": "save_workbook",
            "message": f"Workbook saved successfully to {saved_path}.",
            "data": {
                "session_id": session_id,
                "file_path": str(saved_path),
                "sheets": session.wb.sheetnames,
                "size_bytes": size_bytes,
            }
        }

    def edit_workbook(
        self,
        file_path: str,
        operations: List[Dict[str, Any]],
        output_path: Optional[str] = None,
        overwrite: bool = False,
    ) -> Dict[str, Any]:
        """
        Modifies an existing Excel workbook safely without corrupting formulas.
        Saves to _updated.xlsx by default.
        """
        src = Path(file_path).resolve()
        if not src.exists():
            return {"success": False, "action": "edit_workbook", "error": f"File not found: {file_path}"}

        try:
            wb = load_workbook(str(src))

            for op in operations:
                op_type = op.get("op", op.get("action", "")).lower()
                sheet_name = op.get("sheet", wb.active.title)
                ws = wb[sheet_name] if sheet_name in wb.sheetnames else wb.create_sheet(title=sheet_name)

                if op_type in ("append_row", "add_row"):
                    row_vals = op.get("values", [])
                    ws.append(row_vals)

                elif op_type in ("update_cell", "set_cell"):
                    cell_coord = op.get("cell", "A1")
                    val = op.get("value")
                    ws[cell_coord].value = val

                elif op_type in ("add_sheet", "create_sheet"):
                    new_title = op.get("title", "New Sheet")[:31]
                    if new_title not in wb.sheetnames:
                        wb.create_sheet(title=new_title)

                elif op_type in ("rename_sheet",):
                    old_name = op.get("old_name", "")
                    new_name = op.get("new_name", "")[:31]
                    if old_name in wb.sheetnames:
                        wb[old_name].title = new_name

                elif op_type in ("add_formula",):
                    cell_coord = op.get("cell", "A1")
                    formula = op.get("formula", "")
                    if formula:
                        ws[cell_coord].value = formula if formula.startswith("=") else f"={formula}"

            # Target destination
            if output_path:
                dest = Path(output_path).resolve()
            elif overwrite:
                dest = src
            else:
                dest = src.parent / f"{src.stem}_updated{src.suffix}"

            dest.parent.mkdir(parents=True, exist_ok=True)
            wb.save(str(dest))

            return {
                "success": True,
                "action": "edit_workbook",
                "message": f"Workbook updated successfully: {dest.name}",
                "data": {
                    "source_path": str(src),
                    "file_path": str(dest),
                    "operations_applied": len(operations),
                    "sheets": wb.sheetnames,
                    "size_bytes": dest.stat().st_size,
                }
            }
        except Exception as e:
            logger.error(f"[SpreadsheetEngine] Edit failed on {src}: {e}")
            return {
                "success": False,
                "action": "edit_workbook",
                "error": f"Failed to edit workbook: {e}"
            }

    def analyze_workbook(
        self,
        file_path: str,
        sheet_name: Optional[str] = None,
        create_summary_sheet: bool = False,
    ) -> Dict[str, Any]:
        """
        Uses pandas for tabular analysis, computing descriptive stats,
        column breakdowns, and optional summary worksheet injection.
        """
        src = Path(file_path).resolve()
        if not src.exists():
            return {"success": False, "action": "analyze_workbook", "error": f"File not found: {file_path}"}

        try:
            import pandas as pd
            excel_file = pd.ExcelFile(str(src))
            target_sheet = sheet_name if (sheet_name and sheet_name in excel_file.sheet_names) else excel_file.sheet_names[0]

            # Read raw to dynamically detect header row if title banner is present
            df_raw = pd.read_excel(str(src), sheet_name=target_sheet, header=None)
            best_header_idx = 0
            max_headers = 0
            for idx in range(min(5, len(df_raw))):
                row_vals = df_raw.iloc[idx].dropna().tolist()
                str_count = sum(1 for v in row_vals if isinstance(v, str) and len(v.strip()) > 0)
                if str_count > max_headers:
                    max_headers = str_count
                    best_header_idx = idx

            if best_header_idx > 0:
                df = pd.read_excel(str(src), sheet_name=target_sheet, header=best_header_idx)
            else:
                df = pd.read_excel(str(src), sheet_name=target_sheet)

            # Attempt numeric coercion on columns
            for col in df.columns:
                try:
                    converted = pd.to_numeric(df[col], errors='coerce')
                    if converted.notna().sum() > 0:
                        df[col] = converted
                except Exception:
                    pass

            # Descriptive statistics
            num_rows, num_cols = df.shape
            numeric_cols = list(df.select_dtypes(include=['number']).columns)

            stats_summary = {}
            for col in numeric_cols:
                stats_summary[str(col)] = {
                    "mean": round(float(df[col].mean()), 2) if not pd.isna(df[col].mean()) else 0.0,
                    "min": round(float(df[col].min()), 2) if not pd.isna(df[col].min()) else 0.0,
                    "max": round(float(df[col].max()), 2) if not pd.isna(df[col].max()) else 0.0,
                    "std": round(float(df[col].std()), 2) if not pd.isna(df[col].std()) else 0.0,
                    "count": int(df[col].count()),
                }

            # If summary sheet requested, add it via openpyxl
            summary_added = False
            if create_summary_sheet and numeric_cols:
                wb = load_workbook(str(src))
                sum_sheet_title = "Analysis_Summary"
                if sum_sheet_title in wb.sheetnames:
                    del wb[sum_sheet_title]
                sws = wb.create_sheet(title=sum_sheet_title)

                # Write Summary Table
                sws.append(["Metric", "Column", "Count", "Mean", "Min", "Max", "StdDev"])
                for col in numeric_cols:
                    s = stats_summary[str(col)]
                    sws.append([
                        "Summary", col, s["count"], s["mean"], s["min"], s["max"], s["std"]
                    ])
                wb.save(str(src))
                summary_added = True

            return {
                "success": True,
                "action": "analyze_workbook",
                "message": f"Analyzed sheet '{target_sheet}' in {src.name} ({num_rows} rows, {num_cols} cols).",
                "data": {
                    "sheet_analyzed": target_sheet,
                    "rows": num_rows,
                    "columns": list(df.columns),
                    "numeric_columns": numeric_cols,
                    "statistics": stats_summary,
                    "summary_sheet_created": summary_added,
                }
            }
        except Exception as e:
            logger.error(f"[SpreadsheetEngine] Analysis failed on {src}: {e}")
            return {
                "success": False,
                "action": "analyze_workbook",
                "error": f"Failed to analyze spreadsheet: {e}"
            }

    def inspect_workbook(self, file_path: str) -> Dict[str, Any]:
        """
        Deep structural inspection of any .xlsx file using openpyxl.
        Extracts sheets, row/col counts, formulas detected, charts, and sample values.
        """
        path = Path(file_path).resolve()
        if not path.exists():
            return {
                "success": False,
                "action": "inspect_workbook",
                "error": f"File does not exist: {file_path}",
                "data": {"exists": False}
            }

        try:
            wb = load_workbook(str(path), data_only=False)
            sheets_data = []
            total_formulas = 0
            total_charts = 0

            for s_name in wb.sheetnames:
                ws = wb[s_name]
                max_r = ws.max_row
                max_c = ws.max_column
                formulas_in_sheet = 0

                # Count formulas
                for row in ws.iter_rows(min_row=1, max_row=min(max_r, 100), min_col=1, max_col=min(max_c, 30)):
                    for cell in row:
                        if isinstance(cell.value, str) and cell.value.startswith("="):
                            formulas_in_sheet += 1

                chart_count = len(getattr(ws, "_charts", []))
                total_formulas += formulas_in_sheet
                total_charts += chart_count

                # Extract header sample
                header_vals = [str(ws.cell(1, c).value or "") for c in range(1, min(max_c + 1, 15))]

                sheets_data.append({
                    "sheet_name": s_name,
                    "rows": max_r,
                    "columns": max_c,
                    "formulas_count": formulas_in_sheet,
                    "charts_count": chart_count,
                    "headers_sample": header_vals,
                })

            return {
                "success": True,
                "action": "inspect_workbook",
                "message": f"Inspected {path.name}: {len(wb.sheetnames)} sheets, {total_formulas} formulas, {total_charts} charts.",
                "data": {
                    "exists": True,
                    "file_path": str(path),
                    "size_bytes": path.stat().st_size,
                    "sheet_names": wb.sheetnames,
                    "sheet_count": len(wb.sheetnames),
                    "total_sheets": len(wb.sheetnames),
                    "total_formulas": total_formulas,
                    "total_charts": total_charts,
                    "sheets": sheets_data,
                    "sheets_detail": sheets_data,
                }
            }
        except Exception as e:
            return {
                "success": False,
                "action": "inspect_workbook",
                "error": f"Failed to inspect workbook: {e}",
                "data": {"exists": True, "corrupt": True}
            }

    def open_in_excel(self, file_path: str) -> Dict[str, Any]:
        """Opens the Excel workbook in Microsoft Excel for the user."""
        path = Path(file_path).resolve()
        if not path.exists():
            return {"success": False, "error": f"File not found: {path}"}

        try:
            import win32com.client
            excel_app = win32com.client.Dispatch("Excel.Application")
            excel_app.Visible = True
            excel_app.Workbooks.Open(str(path))
            return {
                "success": True,
                "action": "open_in_excel",
                "message": f"Opened {path.name} in Microsoft Excel.",
            }
        except Exception as com_err:
            try:
                os.startfile(str(path))
                return {
                    "success": True,
                    "action": "open_in_excel",
                    "message": f"Launched {path.name} via Windows shell.",
                }
            except Exception as shell_err:
                return {
                    "success": False,
                    "action": "open_in_excel",
                    "error": f"Could not launch Excel: {com_err} / {shell_err}",
                }

    def validate_via_excel_com(self, file_path: str) -> Dict[str, Any]:
        """
        Optional native Excel validation via COM.
        Verifies that Microsoft Excel can parse the workbook and inspect sheet count.
        """
        path = Path(file_path).resolve()
        if not path.exists():
            return {"success": False, "error": f"File not found: {path}"}

        try:
            import win32com.client
            excel_app = win32com.client.Dispatch("Excel.Application")
            excel_app.Visible = False
            wb = excel_app.Workbooks.Open(str(path), ReadOnly=True)
            sheet_count = wb.Sheets.Count
            wb.Close(False)
            excel_app.Quit()

            return {
                "success": True,
                "action": "validate_via_excel_com",
                "message": f"Excel COM verified: {sheet_count} worksheets.",
                "data": {
                    "sheet_count": sheet_count,
                    "com_verified": True,
                }
            }
        except Exception as e:
            return {
                "success": False,
                "action": "validate_via_excel_com",
                "error": f"Excel COM unavailable or failed: {e}",
                "data": {"com_verified": False}
            }


# Singleton accessor
_default_sheet_manager: Optional[SpreadsheetEngineManager] = None


def get_spreadsheet_manager() -> SpreadsheetEngineManager:
    global _default_sheet_manager
    if _default_sheet_manager is None:
        _default_sheet_manager = SpreadsheetEngineManager()
    return _default_sheet_manager
