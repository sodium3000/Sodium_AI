"""
tests/test_spreadsheet_engine.py — Phase 8 Excel Specialist Test Suite

Executes the 10 required Excel test cases:
 1. Create basic workbook
 2. Multi-sheet workbook creation
 3. Data population (mixed data types)
 4. Formula generation (=SUM, =AVERAGE, =COUNTIF, percentages)
 5. Spreadsheet styles & themes (academic, financial, engineering, marksheet)
 6. Summary row styling with accounting borders
 7. Conditional formatting (failing score highlight)
 8. Chart creation (OpenPyXL Column/Bar chart)
 9. Non-destructive workbook editing (_updated.xlsx)
10. End-to-end task orchestrator pipeline with ExcelVerifier
11. Tabular data analysis via pandas
"""

import os
import sys
import tempfile
import unittest
from pathlib import Path

# Add project root to sys.path
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from specialists.spreadsheet_engine import (
    SpreadsheetEngineManager,
    SpreadsheetSession,
    SpreadsheetTheme,
    SPREADSHEET_THEMES,
    get_spreadsheet_manager,
    get_sheet_theme,
)
from agent.verifier import ExcelVerifier, VerificationResult
from agent.task_orchestrator import get_task_orchestrator


class TestSpreadsheetEngine(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.temp_dir = Path(tempfile.mkdtemp(prefix="jarvis_excel_test_"))
        cls.mgr = SpreadsheetEngineManager()

    def test_01_create_basic_workbook(self):
        res = self.mgr.create_workbook(title="Basic Test Workbook", style="financial")
        self.assertTrue(res["success"])
        session_id = res["data"]["session_id"]
        self.assertIn(session_id, self.mgr._sessions)

        session = self.mgr._sessions[session_id]
        out_path = self.temp_dir / "basic_workbook.xlsx"
        save_res = self.mgr.save_workbook(session_id, str(out_path))
        self.assertTrue(save_res["success"])
        self.assertTrue(out_path.exists())
        self.assertGreater(out_path.stat().st_size, 3000)

    def test_02_multiple_worksheets(self):
        session = SpreadsheetSession(session_id="multi_sheet", title="Multi-Sheet Book", style_name="academic")
        ws_overview = session.get_or_create_sheet("Overview")
        ws_q1 = session.get_or_create_sheet("Q1_Data")
        ws_q2 = session.get_or_create_sheet("Q2_Data")

        ws_overview["A1"] = "Executive Summary"
        ws_q1["A1"] = "Q1 Records"
        ws_q2["A1"] = "Q2 Records"

        out_path = self.temp_dir / "multi_sheet.xlsx"
        session.save(out_path)
        self.assertTrue(out_path.exists())

        insp = self.mgr.inspect_workbook(str(out_path))
        self.assertTrue(insp["success"])
        self.assertGreaterEqual(insp["data"]["sheet_count"], 3)
        sheet_names = insp["data"]["sheet_names"]
        self.assertIn("Overview", sheet_names)
        self.assertIn("Q1_Data", sheet_names)
        self.assertIn("Q2_Data", sheet_names)

    def test_03_table_with_data(self):
        session = SpreadsheetSession(session_id="tbl_test", title="Inventory", style_name="inventory")
        headers = ["Item ID", "Item Name", "Category", "Quantity", "Unit Price"]
        data = [
            ["SKU-001", "Industrial Sensor A", "Sensors", 45, 120.50],
            ["SKU-002", "Microcontroller Board", "Electronics", 120, 35.00],
            ["SKU-003", "Lithium Battery Pack", "Power", 80, 55.25],
            ["SKU-004", "Aluminum Enclosure", "Hardware", 200, 14.80],
        ]
        res = session.write_table(
            sheet_name="Stock",
            start_row=1,
            start_col=1,
            headers=headers,
            data=data,
            title="Warehouse Inventory",
            add_summary_row=False,
        )
        self.assertTrue(res["success"])
        self.assertEqual(res["data_rows_count"], 4)

        out_path = self.temp_dir / "table_test.xlsx"
        session.save(out_path)
        self.assertTrue(out_path.exists())

        insp = self.mgr.inspect_workbook(str(out_path))
        self.assertGreaterEqual(insp["data"]["sheets_detail"][1]["rows"], 4)

    def test_04_formulas_generation(self):
        session = SpreadsheetSession(session_id="formula_test", title="Financial Model", style_name="financial")
        headers = ["Quarter", "Revenue ($)", "Expenses ($)", "Net Profit ($)"]
        data = [
            ["Q1", 50000, 32000, 18000],
            ["Q2", 65000, 38000, 27000],
            ["Q3", 72000, 41000, 31000],
            ["Q4", 89000, 48000, 41000],
        ]
        res = session.write_table(
            sheet_name="P&L",
            start_row=1,
            start_col=1,
            headers=headers,
            data=data,
            title="Annual Profit and Loss Statement",
            add_summary_row=True,
            summary_ops={"Revenue ($)": "SUM", "Expenses ($)": "SUM", "Net Profit ($)": "SUM"},
        )
        self.assertTrue(res["success"])
        self.assertGreater(len(res["formulas"]), 0)

        out_path = self.temp_dir / "formula_test.xlsx"
        session.save(out_path)
        self.assertTrue(out_path.exists())

        insp = self.mgr.inspect_workbook(str(out_path))
        self.assertGreater(insp["data"]["total_formulas"], 0)

    def test_05_styles_and_themes(self):
        themes = ["academic", "financial", "engineering", "marksheet", "data_analysis"]
        for t_name in themes:
            theme = get_sheet_theme(t_name)
            self.assertIsNotNone(theme)
            self.assertEqual(theme.name, t_name)
            self.assertTrue(len(theme.header_fill_hex) == 6)
            self.assertTrue(len(theme.total_fill_hex) == 6)

    def test_06_summary_row_and_formatting(self):
        session = SpreadsheetSession(session_id="marks_test", title="Grade Sheet", style_name="marksheet")
        headers = ["Student Name", "Math", "Physics", "Chemistry"]
        data = [
            ["Alice Johnson", 92, 88, 95],
            ["Bob Smith", 78, 65, 80],
            ["Charlie Brown", 55, 48, 62],
            ["Diana Ross", 85, 90, 89],
        ]
        res = session.write_table(
            sheet_name="Grades",
            start_row=1,
            start_col=1,
            headers=headers,
            data=data,
            title="Class Performance",
            add_summary_row=True,
            summary_ops={"Math": "AVERAGE", "Physics": "AVERAGE", "Chemistry": "AVERAGE"},
            number_formats={"Math": "0.0", "Physics": "0.0", "Chemistry": "0.0"},
        )
        self.assertTrue(res["success"])
        self.assertIsNotNone(res["summary_row"])

        out_path = self.temp_dir / "summary_row_test.xlsx"
        session.save(out_path)
        self.assertTrue(out_path.exists())

    def test_07_conditional_formatting(self):
        session = SpreadsheetSession(session_id="cond_test", title="Threshold Alert", style_name="marksheet")
        headers = ["Candidate", "Score", "Remarks"]
        data = [
            ["Candidate A", 85, "Passed"],
            ["Candidate B", 32, "Failed"],
            ["Candidate C", 74, "Passed"],
            ["Candidate D", 28, "Failed"],
        ]
        res = session.write_table(
            sheet_name="Results",
            start_row=1,
            start_col=1,
            headers=headers,
            data=data,
            title="Assessment Results",
            highlight_fails=True,
            fail_threshold=40.0,
            fail_col_name="Score",
        )
        self.assertTrue(res["success"])

        # Verify openpyxl conditional formatting was registered on the sheet
        ws = session.wb["Results"]
        self.assertGreater(len(ws.conditional_formatting), 0)

        out_path = self.temp_dir / "cond_test.xlsx"
        session.save(out_path)
        self.assertTrue(out_path.exists())

    def test_08_charts(self):
        session = SpreadsheetSession(session_id="chart_test", title="Sales Analysis", style_name="financial")
        headers = ["Region", "Q1 Sales", "Q2 Sales"]
        data = [
            ["North", 45000, 52000],
            ["South", 38000, 41000],
            ["East", 61000, 68000],
            ["West", 54000, 59000],
        ]
        session.write_table(
            sheet_name="Sales",
            start_row=1,
            start_col=1,
            headers=headers,
            data=data,
            title="Regional Sales Comparison",
        )
        ok = session.add_chart(
            sheet_name="Sales",
            chart_type="col",
            title="Regional Performance",
            min_col=2,
            min_row=2, # Title banner is row 1, headers row 2
            max_col=3,
            max_row=6,
            cats_min_col=1,
            cats_max_col=1,
            cats_min_row=3,
            cats_max_row=6,
            placement="F2",
        )
        self.assertTrue(ok)

        out_path = self.temp_dir / "chart_test.xlsx"
        session.save(out_path)
        self.assertTrue(out_path.exists())

        insp = self.mgr.inspect_workbook(str(out_path))
        self.assertTrue(insp["success"])
        self.assertGreater(insp["data"]["total_charts"], 0)

    def test_09_edit_workbook_nondestructive(self):
        # First save an initial workbook
        init_path = self.temp_dir / "original_data.xlsx"
        session = SpreadsheetSession(session_id="edit_orig", title="Original Data", style_name="engineering")
        session.write_table(
            sheet_name="Telemetry",
            start_row=1,
            start_col=1,
            headers=["Timestamp", "Temperature", "Voltage"],
            data=[
                ["10:00:00", 24.5, 3.3],
                ["10:01:00", 25.1, 3.28],
            ],
            title="Telemetry Log",
        )
        session.save(init_path)
        orig_size = init_path.stat().st_size

        # Non-destructive edit: append row and set cell
        edit_res = self.mgr.edit_workbook(
            file_path=str(init_path),
            operations=[
                {"op": "append_row", "sheet": "Telemetry", "values": ["10:02:00", 25.8, 3.25]},
                {"op": "add_sheet", "title": "System_Notes"},
                {"op": "update_cell", "sheet": "System_Notes", "cell": "A1", "value": "Calibration passed at 10:02."},
            ]
        )
        self.assertTrue(edit_res["success"])
        updated_path = Path(edit_res["data"]["file_path"])

        # Original file exists and untouched
        self.assertTrue(init_path.exists())
        self.assertEqual(init_path.stat().st_size, orig_size)

        # Updated file exists and has new sheet
        self.assertTrue(updated_path.exists())
        insp = self.mgr.inspect_workbook(str(updated_path))
        self.assertIn("System_Notes", insp["data"]["sheet_names"])

    def test_10_e2e_orchestrator_pipeline(self):
        orchestrator = get_task_orchestrator()
        prompt = "Create an Excel spreadsheet tracking quarterly department budgets with SUM formulas and a column chart."
        result = orchestrator.run_task(prompt, allow_network=False)

        self.assertTrue(result["success"])
        file_path = result["file_path"]
        self.assertTrue(Path(file_path).exists())

        # Verify with ExcelVerifier
        v_res = ExcelVerifier.verify_workbook(
            file_path=file_path,
            min_rows=3,
            require_formulas=True,
            require_charts=True,
            render_com=False,
        )
        self.assertTrue(v_res.passed)
        self.assertGreaterEqual(v_res.score, 0.85)
        self.assertGreater(v_res.evidence["total_formulas"], 0)

    def test_11_pandas_data_analysis(self):
        # Create dataset
        data_path = self.temp_dir / "dataset.xlsx"
        session = SpreadsheetSession(session_id="pandas_data", title="Sensor Dataset", style_name="engineering")
        session.write_table(
            sheet_name="Readings",
            start_row=1,
            start_col=1,
            headers=["Index", "Pressure_psi", "Flow_Rate_lpm"],
            data=[
                [1, 101.3, 14.2],
                [2, 102.1, 15.0],
                [3, 99.8, 13.9],
                [4, 103.5, 15.5],
                [5, 100.9, 14.1],
            ],
            title="Flow Sensor Readings",
        )
        session.save(data_path)

        # Analyze using pandas via SpreadsheetEngineManager
        analysis_res = self.mgr.analyze_workbook(
            file_path=str(data_path),
            sheet_name="Readings",
            create_summary_sheet=True,
        )
        self.assertTrue(analysis_res["success"])
        stats = analysis_res["data"]["statistics"]
        self.assertIn("Pressure_psi", stats)
        self.assertAlmostEqual(stats["Pressure_psi"]["count"], 5)
        self.assertGreater(stats["Pressure_psi"]["mean"], 90.0)
        self.assertTrue(analysis_res["data"]["summary_sheet_created"])


if __name__ == "__main__":
    unittest.main()
