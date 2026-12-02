"""
tests/test_document_engine.py — Phase 8 Word Specialist Test Suite

Executes the 10 required Word test cases:
 1. Create basic document
 2. Create multi-section document
 3. Create headings (hierarchical levels 1, 2, 3)
 4. Create tables (formatted header, zebra striping, borders)
 5. Add image (via image_service with caption)
 6. Apply styles (academic, engineering, professional, minimal, report, resume)
 7. Edit existing document (non-destructive _updated.docx)
 8. Verify generated document (WordVerifier structural checks)
 9. Failure handling (missing files, corrupt data, non-existent sessions)
10. Offline generation (100% network-disconnected file creation)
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

from specialists.document_engine import (
    DocumentEngineManager,
    DocumentSession,
    DocumentTheme,
    DOCUMENT_THEMES,
    get_document_manager,
    get_doc_theme,
)
from agent.verifier import WordVerifier, VerificationResult
from agent.task_orchestrator import get_task_orchestrator


class TestWordDocumentEngine(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.temp_dir = Path(tempfile.mkdtemp(prefix="jarvis_word_test_"))
        cls.mgr = DocumentEngineManager()

    def test_01_create_basic_document(self):
        res = self.mgr.create_document(title="Basic Test Doc", style="professional")
        self.assertTrue(res["success"])
        session_id = res["data"]["session_id"]
        self.assertIn(session_id, self.mgr._sessions)

        # Add single paragraph and save
        session = self.mgr._sessions[session_id]
        session.add_paragraph("This is a basic paragraph test.")
        out_path = self.temp_dir / "basic_doc.docx"
        save_res = self.mgr.save_document(session_id, str(out_path))
        self.assertTrue(save_res["success"])
        self.assertTrue(out_path.exists())
        self.assertGreater(out_path.stat().st_size, 3000)

    def test_02_create_multi_section_document(self):
        res = self.mgr.create_document(title="Multi-Section Report", style="engineering")
        sid = res["data"]["session_id"]

        # Add sections
        s1 = self.mgr.add_section(
            sid,
            title="1. Introduction",
            paragraphs=["Paragraph 1 in introduction.", "Paragraph 2 in introduction."],
            bullets=["Point A", "Point B"],
        )
        self.assertTrue(s1["success"])

        s2 = self.mgr.add_section(
            sid,
            title="2. System Architecture",
            paragraphs=["Architecture overview."],
            callout="Architecture is designed for high availability.",
            page_break_after=True,
        )
        self.assertTrue(s2["success"])

        s3 = self.mgr.add_section(
            sid,
            title="3. Results and Benchmarks",
            paragraphs=["Empirical benchmarking findings."],
        )
        self.assertTrue(s3["success"])

        out_path = self.temp_dir / "multi_section.docx"
        save_res = self.mgr.save_document(sid, str(out_path))
        self.assertTrue(save_res["success"])
        self.assertTrue(out_path.exists())

        # Inspect
        insp = self.mgr.inspect_document(str(out_path))
        self.assertTrue(insp["success"])
        self.assertGreaterEqual(insp["data"]["heading_count"], 3)
        self.assertGreaterEqual(insp["data"]["paragraph_count"], 4)

    def test_03_create_headings(self):
        session = DocumentSession(session_id="test_head", title="Headings Test", style_name="academic")
        h1 = session.add_heading("Level 1 Main Heading", level=1)
        h2 = session.add_heading("Level 2 Subheading", level=2)
        h3 = session.add_heading("Level 3 Detail", level=3)

        self.assertIsNotNone(h1)
        self.assertIsNotNone(h2)
        self.assertIsNotNone(h3)

        out_path = self.temp_dir / "headings_test.docx"
        session.save(out_path)
        self.assertTrue(out_path.exists())

        insp = self.mgr.inspect_document(str(out_path))
        self.assertEqual(insp["data"]["heading_count"], 3)

    def test_04_create_tables(self):
        session = DocumentSession(session_id="test_tbl", title="Table Test", style_name="professional")
        headers = ["Sensor ID", "Location", "pH Value", "Status"]
        rows = [
            ["SNS-01", "Reservoir A", 7.2, "Nominal"],
            ["SNS-02", "Inflow Pipe", 6.8, "Nominal"],
            ["SNS-03", "Effluent Stream", 8.4, "Alert"],
        ]
        tbl = session.add_table(headers=headers, rows=rows, title="Water Quality Sensor Log")
        self.assertIsNotNone(tbl)

        out_path = self.temp_dir / "table_test.docx"
        session.save(out_path)
        self.assertTrue(out_path.exists())

        insp = self.mgr.inspect_document(str(out_path))
        self.assertEqual(insp["data"]["table_count"], 1)
        self.assertEqual(insp["data"]["tables"][0]["rows"], 4)  # 1 header + 3 data rows
        self.assertEqual(insp["data"]["tables"][0]["cols"], 4)

    def test_05_add_image(self):
        session = DocumentSession(session_id="test_img", title="Image Test", style_name="report")
        # Adds an image (generates fallback card safely if network offline)
        ok = session.add_image("water purification filter", caption="Dual-stage nanofiltration module", allow_network=False)
        self.assertTrue(ok)

        out_path = self.temp_dir / "image_test.docx"
        session.save(out_path)
        self.assertTrue(out_path.exists())

        insp = self.mgr.inspect_document(str(out_path))
        self.assertGreaterEqual(insp["data"]["image_count"], 1)

    def test_06_apply_styles(self):
        for style_name in ["academic", "engineering", "professional", "minimal", "report", "resume"]:
            theme = get_doc_theme(style_name)
            self.assertIsNotNone(theme)
            self.assertEqual(theme.name, style_name)

            session = DocumentSession(session_id=f"test_{style_name}", title=f"Style {style_name}", style_name=style_name)
            session.add_heading(f"{style_name.title()} Heading", level=1)
            session.add_paragraph(f"This document demonstrates the {style_name} typography and palette.")
            out_p = self.temp_dir / f"style_{style_name}.docx"
            session.save(out_p)
            self.assertTrue(out_p.exists())

    def test_07_edit_existing_document(self):
        # Create initial document
        orig_path = self.temp_dir / "original_report.docx"
        session = DocumentSession(session_id="orig_doc", title="Initial Draft", style_name="professional")
        session.add_heading("Section 1: Initial Findings", level=1)
        session.add_paragraph("Preliminary telemetry shows consistent results.")
        session.save(orig_path)
        self.assertTrue(orig_path.exists())

        # Edit non-destructively: add conclusion section and a results table
        ops = [
            {
                "op": "append_section",
                "title": "Conclusion",
                "paragraphs": ["The final analysis confirms all engineering hypotheses."],
                "bullets": ["Action item 1: Deploy across site B.", "Action item 2: Calibrate weekly."]
            },
            {
                "op": "add_table",
                "headers": ["Trial", "Result"],
                "rows": [["Trial 1", "Pass"], ["Trial 2", "Pass"]]
            }
        ]

        edit_res = self.mgr.edit_document(str(orig_path), operations=ops, overwrite=False)
        self.assertTrue(edit_res["success"])

        updated_path = Path(edit_res["data"]["file_path"])
        self.assertTrue(updated_path.exists())
        self.assertIn("_updated", updated_path.name)
        # Verify original was preserved!
        self.assertTrue(orig_path.exists())

        # Verify new content exists in updated file
        insp = self.mgr.inspect_document(str(updated_path))
        self.assertEqual(insp["data"]["heading_count"], 2)
        self.assertEqual(insp["data"]["table_count"], 1)

    def test_08_verify_generated_document(self):
        # Create rich multi-page document
        doc_path = self.temp_dir / "verified_report.docx"
        session = DocumentSession(session_id="ver_doc", title="IoT Water Study", style_name="engineering")
        session.add_cover_page(
            title="IoT Water-Quality Monitoring",
            subtitle="Autonomous Telemetry Report",
            author="JARVIS Autonomous Specialist",
            organization="Environmental Cyber-Physical Systems",
            abstract="Executive summary of water sensor network deployment."
        )
        session.add_heading("1. Methodology", level=1)
        session.add_paragraph("Detailed methodology paragraph explaining probe calibration.")
        session.add_paragraph("Second paragraph detailing telemetry link budget and solar power budget.")
        session.add_table(headers=["Sensor", "Value"], rows=[["pH", 7.2], ["Turbidity", 3.1]])
        session.add_image("water sensor", caption="Submersible probe assembly", allow_network=False)
        session.add_references(["Ref 1: Autonomous Sensors in Hydrology, 2024."])
        session.save(doc_path)

        ver = WordVerifier.verify_document(
            file_path=str(doc_path),
            expected_title="IoT Water",
            expected_sections=["Methodology"],
            min_paragraphs=2,
            require_tables=True,
            require_images=True,
            render_com=False,
        )
        self.assertTrue(ver.passed, f"Word verification failed: {ver.errors}")
        self.assertGreaterEqual(ver.score, 0.85)
        self.assertTrue(ver.checks["file_exists"])
        self.assertTrue(ver.checks["can_open"])
        self.assertTrue(ver.checks["tables_present"])
        self.assertTrue(ver.checks["images_present"])

    def test_09_failure_handling(self):
        # Missing file inspection
        res_missing = self.mgr.inspect_document("C:\\non_existent_folder_999\\missing.docx")
        self.assertFalse(res_missing["success"])
        self.assertIn("does not exist", res_missing["error"])

        # Invalid session ID
        res_sec = self.mgr.add_section("invalid_session_id_xyz", title="Error Test")
        self.assertFalse(res_sec["success"])

        # Verification on non-existent file
        ver = WordVerifier.verify_document("C:\\non_existent_path\\doc.docx", render_com=False)
        self.assertFalse(ver.passed)
        self.assertEqual(ver.score, 0.0)

    def test_10_offline_generation(self):
        # Orchestrator offline run
        orch = get_task_orchestrator()
        prompt = "Create a 4-page engineering report about IoT water-quality monitoring."
        res = orch.run_task(prompt, allow_network=False)
        self.assertTrue(res["success"], f"Offline Word task failed: {res.get('message')}")
        self.assertTrue(Path(res["file_path"]).exists())
        self.assertTrue(res["verification"]["passed"])
        self.assertGreater(res["table_count"], 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
