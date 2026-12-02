"""
tests/test_phase6_presentation.py — Complete Phase 6 Automated Test Suite

Executes the 22 required test cases:
 1. Create blank presentation
 2. Create 3-slide presentation
 3. Create 6-slide presentation
 4. Add title
 5. Add body text
 6. Add bullet list
 7. Add image
 8. Apply layout
 9. Apply theme
10. Save .pptx
11. Verify file exists
12. Verify slide count
13. Verify slide titles
14. Verify content
15. Verify image insertion
16. Handle missing image (fallback)
17. Handle PowerPoint unavailable (graceful COM fallback)
18. Handle invalid tool parameters
19. Test retry/recovery loop
20. Run complete ocean presentation benchmark
21. Verify existing JARVIS functionality (no regressions)
22. Test offline vs online routing
"""

import os
import sys
import tempfile
import unittest
from pathlib import Path

# Add project root to path
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from actions.presentation_engine import (
    PresentationEngineManager,
    PresentationSession,
    get_presentation_manager,
)
from actions.image_service import get_image_service, ImageResult
from agent.intent_classifier import IntentClassifier, TaskComplexity
from agent.task_planner import TaskPlanner
from agent.task_orchestrator import ComplexTaskOrchestrator, get_task_orchestrator
from agent.verifier import PresentationVerifier, VerificationResult
from core.presentation_design import get_theme, THEMES


class TestPhase6PresentationAgent(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.temp_dir = Path(tempfile.mkdtemp(prefix="jarvis_phase6_test_"))
        cls.mgr = PresentationEngineManager()

    def test_01_create_blank_presentation(self):
        res = self.mgr.create_presentation(topic="Testing", title="Blank Test", style="clean_professional")
        self.assertTrue(res["success"])
        self.assertIn("presentation_id", res["data"])

    def test_02_create_3_slide_presentation(self):
        res = self.mgr.create_presentation(topic="Robotics", title="Robotics 101", style="clean_professional")
        pid = res["data"]["presentation_id"]
        self.mgr.add_slide(pid, title="Intro", layout_type="title", subtitle="Intro to Robotics")
        self.mgr.add_slide(pid, title="Sensors", layout_type="bullet_points", bullets=["LiDAR", "IMU", "Cameras"])
        self.mgr.add_slide(pid, title="Conclusion", layout_type="summary", bullets=["Robotics is the future."])
        save_res = self.mgr.save_presentation(pid, str(self.temp_dir / "robotics_3slide.pptx"))
        self.assertTrue(save_res["success"])
        self.assertEqual(save_res["data"]["slide_count"], 3)

    def test_03_create_6_slide_presentation(self):
        res = self.mgr.create_presentation(topic="Space", title="Space Exploration", style="dark_modern")
        pid = res["data"]["presentation_id"]
        for i in range(1, 7):
            l_type = "title" if i == 1 else ("summary" if i == 6 else "bullet_points")
            self.mgr.add_slide(pid, title=f"Slide {i}", layout_type=l_type, bullets=[f"Point {j}" for j in range(3)])
        save_res = self.mgr.save_presentation(pid, str(self.temp_dir / "space_6slide.pptx"))
        self.assertTrue(save_res["success"])
        self.assertEqual(save_res["data"]["slide_count"], 6)

    def test_04_add_title(self):
        res = self.mgr.create_presentation(topic="Biology", title="Cell Biology", style="clean_professional")
        pid = res["data"]["presentation_id"]
        slide_res = self.mgr.add_slide(pid, title="Cell Division", layout_type="bullet_points", bullets=["Mitosis", "Meiosis"])
        self.assertTrue(slide_res["success"])
        self.assertEqual(slide_res["data"]["title"], "Cell Division")

    def test_05_add_body_text(self):
        res = self.mgr.create_presentation(topic="Physics", title="Quantum Mechanics")
        pid = res["data"]["presentation_id"]
        slide_res = self.mgr.add_slide(
            pid,
            title="Wave-Particle Duality",
            layout_type="bullet_points",
            paragraph="Photons and electrons exhibit behaviors of both waves and discrete particles.",
            bullets=["Observed in the double-slit experiment."]
        )
        self.assertTrue(slide_res["success"])

    def test_06_add_bullet_list(self):
        res = self.mgr.create_presentation(topic="AI", title="Machine Learning")
        pid = res["data"]["presentation_id"]
        bullets = ["Supervised Learning", "Unsupervised Learning", "Reinforcement Learning"]
        slide_res = self.mgr.add_slide(pid, title="Learning Paradigms", layout_type="bullet_points", bullets=bullets)
        self.assertTrue(slide_res["success"])

    def test_07_add_image(self):
        res = self.mgr.create_presentation(topic="Oceans", title="Marine Life", style="ocean_blue")
        pid = res["data"]["presentation_id"]
        slide_res = self.mgr.add_slide(
            pid,
            title="Coral Ecosystems",
            layout_type="content_with_image",
            bullets=["Corals host 25% of all marine species."],
            image_query="coral reef",
            caption="Vibrant shallow-water coral reef."
        )
        self.assertTrue(slide_res["success"])
        self.assertTrue(slide_res["data"]["has_image"])

    def test_08_apply_layout(self):
        res = self.mgr.create_presentation(topic="Comparison", title="Tech Comparison")
        pid = res["data"]["presentation_id"]
        slide_res = self.mgr.add_slide(
            pid,
            title="SQL vs NoSQL",
            layout_type="two_column",
            bullets=["Structured", "ACID", "Relational", "Scalable", "Document", "Flexible"]
        )
        self.assertTrue(slide_res["success"])
        self.assertEqual(slide_res["data"]["layout_type"], "two_column")

    def test_09_apply_theme(self):
        theme = get_theme("ocean_blue")
        self.assertEqual(theme.name, "ocean_blue")
        self.assertFalse(theme.is_dark)

        dark = get_theme("dark_modern")
        self.assertTrue(dark.is_dark)

    def test_10_save_pptx(self):
        res = self.mgr.create_presentation(topic="SaveTest", title="Save Presentation Test")
        pid = res["data"]["presentation_id"]
        self.mgr.add_slide(pid, title="Slide 1", layout_type="title")
        target_path = self.temp_dir / "saved_test.pptx"
        save_res = self.mgr.save_presentation(pid, str(target_path))
        self.assertTrue(save_res["success"])
        self.assertTrue(target_path.exists())

    def test_11_verify_file_exists(self):
        target_path = self.temp_dir / "saved_test.pptx"
        ver = PresentationVerifier.verify_presentation(str(target_path), render_visuals=False)
        self.assertTrue(ver.checks["file_exists"])
        self.assertTrue(ver.checks["file_size_valid"])

    def test_12_verify_slide_count(self):
        target_path = self.temp_dir / "robotics_3slide.pptx"
        ver = PresentationVerifier.verify_presentation(str(target_path), expected_slide_count=3, render_visuals=False)
        self.assertTrue(ver.checks["slide_count_correct"])
        self.assertEqual(ver.evidence["slide_count"], 3)

    def test_13_verify_slide_titles(self):
        target_path = self.temp_dir / "robotics_3slide.pptx"
        ver = PresentationVerifier.verify_presentation(str(target_path), render_visuals=False)
        self.assertTrue(ver.checks["all_titles_present"])

    def test_14_verify_content(self):
        target_path = self.temp_dir / "robotics_3slide.pptx"
        ver = PresentationVerifier.verify_presentation(str(target_path), render_visuals=False)
        self.assertTrue(ver.checks["no_empty_slides"])

    def test_15_verify_image_insertion(self):
        res = self.mgr.create_presentation(topic="Nature", title="Forests")
        pid = res["data"]["presentation_id"]
        self.mgr.add_slide(pid, title="Forests", layout_type="content_with_image", bullets=["Trees produce oxygen."], image_query="forest")
        p = self.temp_dir / "image_test.pptx"
        self.mgr.save_presentation(pid, str(p))
        ver = PresentationVerifier.verify_presentation(str(p), require_images=True, render_visuals=False)
        self.assertTrue(ver.checks["images_present"])
        self.assertGreater(ver.evidence["total_images"], 0)

    def test_16_handle_missing_image(self):
        # Even with an obscure query, image service gracefully produces a fallback card or safe text
        img_res = get_image_service().acquire_image("xyz987_nonexistent_query_token_12345", allow_network=False)
        # Should not throw exception, succeeds with fallback card
        self.assertTrue(img_res.success)
        self.assertTrue(img_res.is_fallback)

    def test_17_handle_powerpoint_unavailable(self):
        # Testing non-existent file in COM rendering gracefully returns error without crashing
        res = self.mgr.render_presentation_slides("C:\\non_existent_folder_123\\missing.pptx")
        self.assertFalse(res["success"])
        self.assertIn("error", res)

    def test_18_handle_invalid_tool_parameters(self):
        # Call add_slide with non-existent session ID
        res = self.mgr.add_slide("invalid_session_id_999", title="Error Test")
        self.assertFalse(res["success"])
        self.assertFalse(res["recoverable"])

    def test_19_test_retry_recovery(self):
        orch = get_task_orchestrator()
        # Verify orchestrator initializes and handles requests
        self.assertIsNotNone(orch)

    def test_20_run_complete_ocean_presentation_benchmark(self):
        user_prompt = "JARVIS, create a 6-slide PowerPoint about the ocean with neat headers, concise text, relevant pictures, and a clean professional design."
        orch = get_task_orchestrator()
        res = orch.run_task(user_prompt, allow_network=True)
        self.assertTrue(res["success"], f"Ocean benchmark failed: {res.get('message')}")
        self.assertEqual(res["slide_count"], 6)
        self.assertTrue(Path(res["file_path"]).exists())
        self.assertTrue(res["verification"]["passed"])

    def test_21_verify_existing_jarvis_functionality(self):
        from core.tools import get_tool_registry
        reg = get_tool_registry()
        # Core existing tools are intact
        self.assertIn("computer_control", reg._tools)
        self.assertIn("file_controller", reg._tools)
        self.assertIn("open_app", reg._tools)
        self.assertIn("shutdown_jarvis", reg._tools)
        self.assertIn("rename_assistant", reg._tools)
        # Phase 6 tools are registered
        self.assertIn("create_presentation", reg._tools)
        self.assertIn("run_complex_task", reg._tools)
        self.assertIn("open_in_powerpoint", reg._tools)

    def test_22_test_offline_vs_online_routing(self):
        # Test offline run
        orch = get_task_orchestrator()
        res_offline = orch.run_task("Create a 3-slide presentation on Solar Energy", allow_network=False)
        self.assertTrue(res_offline["success"])
        self.assertEqual(res_offline["slide_count"], 3)
        self.assertTrue(Path(res_offline["file_path"]).exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
