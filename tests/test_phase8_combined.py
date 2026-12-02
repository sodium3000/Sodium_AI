"""
tests/test_phase8_combined.py — Multi-Specialist Combined Workflows Test Suite

Tests cross-specialist generation, coordination, and verification:
 1. Word + Excel Combined Workflow: Generates both .xlsx data model and .docx report
 2. Word + PowerPoint Combined Workflow: Generates both .docx comprehensive report and .pptx slide deck
 3. Complete Corporate Bundle (Excel + Word + PowerPoint): Full multi-artifact enterprise pipeline
 4. Multi-tier cross-artifact verification: All generated files pass their respective verifiers
"""

import os
import sys
import unittest
from pathlib import Path

# Add project root to sys.path
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from agent.task_orchestrator import get_task_orchestrator
from agent.verifier import WordVerifier, ExcelVerifier, PresentationVerifier


class TestPhase8CombinedWorkflows(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.orchestrator = get_task_orchestrator()

    def test_01_word_and_excel_combined(self):
        prompt = "Create an excel spreadsheet and word report about renewable solar energy performance data."
        res = self.orchestrator.run_task(prompt, allow_network=False)

        self.assertTrue(res["success"], f"Task failed: {res.get('message')}")
        self.assertTrue(res.get("is_complex"))

        # Verify Excel artifact
        excel_path = res.get("excel_path")
        self.assertIsNotNone(excel_path)
        self.assertTrue(Path(excel_path).exists())
        excel_ver = ExcelVerifier.verify_workbook(excel_path, min_rows=2, require_formulas=True, render_com=False)
        self.assertTrue(excel_ver.passed)
        self.assertGreater(excel_ver.evidence["total_formulas"], 0)

        # Verify Word artifact
        word_path = res.get("word_path")
        self.assertIsNotNone(word_path)
        self.assertTrue(Path(word_path).exists())
        word_ver = WordVerifier.verify_document(word_path, min_paragraphs=3, render_com=False)
        self.assertTrue(word_ver.passed)
        self.assertGreater(word_ver.evidence["paragraph_count"], 3)

    def test_02_word_and_powerpoint_combined(self):
        prompt = "Create a word report and powerpoint presentation with 4 slides about autonomous drone navigation systems."
        res = self.orchestrator.run_task(prompt, allow_network=False)

        self.assertTrue(res["success"], f"Task failed: {res.get('message')}")

        # Verify Word artifact
        word_path = res.get("word_path")
        self.assertIsNotNone(word_path)
        self.assertTrue(Path(word_path).exists())
        word_ver = WordVerifier.verify_document(word_path, min_paragraphs=3, render_com=False)
        self.assertTrue(word_ver.passed)

        # Verify PPT artifact
        ppt_path = res.get("ppt_path")
        self.assertIsNotNone(ppt_path)
        self.assertTrue(Path(ppt_path).exists())
        ppt_ver = PresentationVerifier.verify_presentation(ppt_path, render_visuals=False)
        self.assertTrue(ppt_ver.passed)

    def test_03_complete_enterprise_bundle_excel_word_ppt(self):
        prompt = "Create an excel budget spreadsheet, word report, and powerpoint presentation about quantum computing research."
        res = self.orchestrator.run_task(prompt, allow_network=False)

        self.assertTrue(res["success"], f"Task failed: {res.get('message')}")

        excel_path = res.get("excel_path")
        word_path = res.get("word_path")
        ppt_path = res.get("ppt_path")

        # All 3 files must exist and be distinct
        self.assertTrue(excel_path and Path(excel_path).exists())
        self.assertTrue(word_path and Path(word_path).exists())
        self.assertTrue(ppt_path and Path(ppt_path).exists())
        self.assertNotEqual(excel_path, word_path)
        self.assertNotEqual(word_path, ppt_path)

        # Multi-tier verification checks
        v_excel = ExcelVerifier.verify_workbook(excel_path, min_rows=2, require_formulas=True, render_com=False)
        self.assertTrue(v_excel.passed)

        v_word = WordVerifier.verify_document(word_path, min_paragraphs=3, render_com=False)
        self.assertTrue(v_word.passed)

        v_ppt = PresentationVerifier.verify_presentation(ppt_path, render_visuals=False)
        self.assertTrue(v_ppt.passed)

        # Overall verification data in result
        self.assertTrue(res["verification"]["passed"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
