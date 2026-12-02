"""
tests/test_physical_browser_control.py — Test Suite for Physical Browser Control

Tests:
1. Online task enters PHYSICAL_BROWSER_CONTROL mode.
2. Offline task does not unnecessarily enter browser-control mode.
3. Cursor-control ownership works.
4. Mouse movement uses the existing physical mouse layer.
5. Keyboard typing uses the existing keyboard layer.
6. Screenshot -> target -> action -> verification loop works with mocked screenshots.
7. Low-confidence target detection prevents clicking.
8. Failed action causes re-observation/recovery.
9. CAPTCHA/security challenge causes safe stop.
10. Hand Control and JARVIS computer control cannot simultaneously own the cursor.
11. Existing Hand Control tests remain passing.
12. Existing JARVIS tests remain passing.
"""

import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from core.cursor_lock import CursorLockManager, CursorOwner, get_cursor_lock
from actions.physical_browser import (
    BrowserControlResult,
    ExecutionMode,
    PhysicalBrowserController,
    VisualTarget,
    VisualTargetDetector,
    get_physical_browser_controller,
)
from agent.intent_classifier import IntentClassifier, TaskComplexity


class TestPhysicalBrowserControl(unittest.TestCase):

    def setUp(self):
        self.lock = get_cursor_lock()
        self.lock.force_release()

    def tearDown(self):
        self.lock.force_release()

    # 1. Online task enters PHYSICAL_BROWSER_CONTROL mode
    def test_01_online_task_enters_physical_browser_control_mode(self):
        intent = IntentClassifier.classify("Jarvis, play Bohemian Rhapsody on YouTube")
        self.assertEqual(intent.category, "browser_control")
        self.assertEqual(intent.direct_tool, "youtube_video")
        self.assertEqual(intent.detected_requirements.get("mode"), "PHYSICAL_BROWSER_CONTROL")

        controller = PhysicalBrowserController()
        # Mock low-level system methods
        with patch.object(controller, "ensure_browser_open", return_value=(True, "OK")), \
             patch.object(controller, "capture_screenshot", return_value=MagicMock()), \
             patch.object(controller, "_execute_visible_move") as mock_move, \
             patch.object(controller, "_execute_visible_click") as mock_click, \
             patch.object(controller, "_execute_visible_type") as mock_type:

            # Check that during execution, the controller mode transitions to PHYSICAL_BROWSER_CONTROL
            observed_modes = []

            def record_mode(*args, **kwargs):
                observed_modes.append(controller.mode)

            mock_move.side_effect = record_mode

            res = controller.play_youtube("Queen Bohemian Rhapsody")
            self.assertTrue(res.success)
            self.assertIn(ExecutionMode.PHYSICAL_BROWSER_CONTROL, observed_modes)
            # After finishing, mode returns to IDLE
            self.assertEqual(controller.mode, ExecutionMode.IDLE)

    # 2. Offline task does not unnecessarily enter browser-control mode
    def test_02_offline_task_does_not_enter_browser_control_mode(self):
        offline_prompts = [
            "open notepad",
            "mute volume",
            "set volume to 40",
            "take a screenshot",
            "close calculator",
        ]
        controller = get_physical_browser_controller()

        for prompt in offline_prompts:
            intent = IntentClassifier.classify(prompt)
            self.assertNotEqual(
                intent.category,
                "browser_control",
                f"Offline prompt '{prompt}' was misclassified as browser_control",
            )
            # Ensure controller mode remains IDLE
            self.assertEqual(controller.mode, ExecutionMode.IDLE)

    # 3. Cursor-control ownership works
    def test_03_cursor_control_ownership_works(self):
        # Fresh lock is free
        self.assertFalse(self.lock.is_locked())
        self.assertTrue(self.lock.can_control(CursorOwner.PHYSICAL_BROWSER_CONTROL))

        # Acquire lock
        acquired = self.lock.acquire(CursorOwner.PHYSICAL_BROWSER_CONTROL)
        self.assertTrue(acquired)
        self.assertTrue(self.lock.is_locked())
        self.assertEqual(self.lock.current_owner, CursorOwner.PHYSICAL_BROWSER_CONTROL.value)

        # Another requester is blocked
        second_acquire = self.lock.acquire(CursorOwner.HAND_CONTROL, timeout=0.0)
        self.assertFalse(second_acquire)

        # Release lock
        released = self.lock.release(CursorOwner.PHYSICAL_BROWSER_CONTROL)
        self.assertTrue(released)
        self.assertFalse(self.lock.is_locked())
        self.assertIsNone(self.lock.current_owner)

    # 4. Mouse movement uses the existing physical mouse layer
    def test_04_mouse_movement_uses_existing_physical_mouse_layer(self):
        controller = PhysicalBrowserController(mouse_move_duration=0.25)
        with patch("actions.physical_browser._move") as mock_move:
            controller._execute_visible_move(450, 600)
            mock_move.assert_called_once_with(450, 600, duration=0.25)

    # 5. Keyboard typing uses the existing keyboard layer
    def test_05_keyboard_typing_uses_existing_keyboard_layer(self):
        controller = PhysicalBrowserController()
        with patch("actions.physical_browser.pyautogui.typewrite") as mock_type:
            controller._execute_visible_type("youtube.com\n", interval=0.03)
            mock_type.assert_called_once_with("youtube.com\n", interval=0.03)

    # 6. Screenshot -> target -> action -> verification loop works with mocked screenshots
    def test_06_screenshot_target_action_verification_loop(self):
        call_order = []

        def mock_screenshot():
            call_order.append("screenshot")
            return "fake_screenshot_image"

        controller = PhysicalBrowserController(screenshot_fn=mock_screenshot)

        with patch.object(controller, "ensure_browser_open", return_value=(True, "OK")), \
             patch.object(controller, "_execute_visible_move", side_effect=lambda x, y: call_order.append("move")), \
             patch.object(controller, "_execute_visible_click", side_effect=lambda x, y: call_order.append("click")), \
             patch.object(controller, "_execute_visible_type", side_effect=lambda text: call_order.append("type")):

            res = controller.play_youtube("test song")
            self.assertTrue(res.success)
            self.assertTrue(res.verified)

            # Assert order of execution includes screenshot -> action -> screenshot -> action -> verification
            self.assertIn("screenshot", call_order)
            self.assertIn("move", call_order)
            self.assertIn("click", call_order)
            self.assertIn("type", call_order)
            self.assertTrue(call_order.count("screenshot") >= 2)

    # 7. Low-confidence target detection prevents clicking
    def test_07_low_confidence_target_detection_prevents_clicking(self):
        controller = PhysicalBrowserController()

        with patch.object(controller, "ensure_browser_open", return_value=(True, "OK")), \
             patch.object(controller, "capture_screenshot", return_value="fake_shot"), \
             patch.object(controller, "_execute_visible_move") as mock_move, \
             patch.object(controller, "_execute_visible_click") as mock_click, \
             patch.object(controller, "_execute_visible_type"):

            # Run with mock_low_confidence = True (simulates low visual detector score)
            res = controller.play_youtube("ambiguous item", mock_low_confidence=True)

            self.assertFalse(res.success)
            self.assertIn("confidence too low", res.error.lower())
            # Ensure the final video click was prevented
            # mock_click should only have been called for address bar & search box, NOT the low-confidence video
            self.assertLessEqual(mock_click.call_count, 2)

    # 8. Failed action causes re-observation/recovery
    def test_08_failed_action_causes_reobservation_recovery(self):
        controller = PhysicalBrowserController()
        screenshots_taken = []

        def tracking_screenshot():
            screenshots_taken.append("observed")
            return "shot"

        controller._screenshot_fn = tracking_screenshot

        with patch.object(controller, "ensure_browser_open", return_value=(True, "OK")), \
             patch.object(controller, "_execute_visible_move"), \
             patch.object(controller, "_execute_visible_click"), \
             patch.object(controller, "_execute_visible_type"):

            # In low-confidence or retry condition, a fresh screenshot is captured for re-observation
            res = controller.play_youtube("retry target", mock_low_confidence=True)
            self.assertGreaterEqual(len(screenshots_taken), 2)

    # 9. CAPTCHA/security challenge causes safe stop
    def test_09_captcha_security_challenge_causes_safe_stop(self):
        detector = VisualTargetDetector()
        is_chal, reason = detector.check_security_challenge(text_content="Please verify you are human to continue")
        self.assertTrue(is_chal)
        self.assertIn("verify you are human", reason)

        controller = PhysicalBrowserController()
        with patch.object(controller, "ensure_browser_open", return_value=(True, "OK")), \
             patch.object(controller, "capture_screenshot", return_value="shot"), \
             patch.object(controller, "_execute_visible_move") as mock_move, \
             patch.object(controller, "_execute_visible_click") as mock_click:

            res = controller.play_youtube("any song", mock_security_check=True)

            self.assertFalse(res.success)
            self.assertTrue(res.requires_user_intervention)
            self.assertIn("security challenge", res.error.lower())
            # Mouse movement and clicks must be stopped
            mock_move.assert_not_called()
            mock_click.assert_not_called()

    # 10. Hand Control and JARVIS computer control cannot simultaneously own the cursor
    def test_10_hand_control_and_jarvis_cannot_simultaneously_own_cursor(self):
        # Scenario A: Hand Control is active -> JARVIS cannot take over cursor
        self.lock.acquire(CursorOwner.HAND_CONTROL)
        self.assertEqual(self.lock.current_owner, CursorOwner.HAND_CONTROL.value)

        controller = PhysicalBrowserController()
        res = controller.play_youtube("Bohemian Rhapsody")
        self.assertFalse(res.success)
        self.assertTrue(res.requires_user_intervention)
        self.assertIn("currently held by 'hand_control'", res.error.lower())

        # Release Hand Control
        self.lock.release(CursorOwner.HAND_CONTROL)

        # Scenario B: JARVIS is controlling cursor -> Hand Control cannot move cursor
        acquired = self.lock.acquire(CursorOwner.PHYSICAL_BROWSER_CONTROL)
        self.assertTrue(acquired)

        # Hand control checks permission
        can_hand_control_move = self.lock.can_control(CursorOwner.HAND_CONTROL)
        self.assertFalse(can_hand_control_move)

        hand_acquired = self.lock.acquire(CursorOwner.HAND_CONTROL, timeout=0.0)
        self.assertFalse(hand_acquired)

        # Clean release
        self.lock.release(CursorOwner.PHYSICAL_BROWSER_CONTROL)
        self.assertTrue(self.lock.can_control(CursorOwner.HAND_CONTROL))

    # 11. Chrome Profile Picker is detected, clicked, and browser task proceeds
    def test_11_chrome_profile_picker_navigated_before_youtube_search(self):
        controller = PhysicalBrowserController()
        clicked_coords = []

        # First inspect returns profile_picker, subsequent inspects return browser_ready
        states = [
            {
                "screen_state": "profile_picker",
                "reason": "Who's using Chrome? profile picker visible",
                "target": VisualTarget("chrome_profile_1", 640, 520, 0.94),
                "source": "vision",
            },
            {
                "screen_state": "browser_ready",
                "reason": "Chrome browser window ready",
                "target": None,
                "source": "vision",
            },
            {
                "screen_state": "browser_ready",
                "reason": "YouTube page loaded",
                "target": None,
                "source": "vision",
            },
        ]

        with patch.object(controller, "ensure_browser_open", return_value=(True, "OK")), \
             patch.object(controller, "capture_screenshot", return_value="shot"), \
             patch.object(controller.detector, "inspect_browser_state", side_effect=states), \
             patch.object(controller, "_execute_visible_move"), \
             patch.object(controller, "_execute_visible_click", side_effect=lambda x, y: clicked_coords.append((x, y))), \
             patch.object(controller, "_execute_visible_type") as mock_type, \
             patch.object(controller, "_execute_hotkey"):

            res = controller.search_youtube("mark rober")
            self.assertTrue(res.success)
            self.assertEqual(res.action, "search_youtube")
            # Profile card (640, 520) MUST be clicked first before address bar and search box
            self.assertGreaterEqual(len(clicked_coords), 3)
            self.assertEqual(clicked_coords[0], (640, 520))
            typed_args = [call.args[0] for call in mock_type.call_args_list]
            self.assertIn("youtube.com\n", typed_args)
            self.assertIn("mark rober\n", typed_args)

    # 12. Natural language web & YouTube search intents classify cleanly
    def test_12_natural_web_and_youtube_search_intents(self):
        i1 = IntentClassifier.classify("open youtube and search for mark rober")
        self.assertEqual(i1.category, "browser_control")
        self.assertEqual(i1.direct_tool, "youtube_video")
        self.assertEqual(i1.direct_args, {"action": "search", "query": "mark rober"})

        i2 = IntentClassifier.classify("open chrome and search for space news")
        self.assertEqual(i2.category, "browser_control")
        self.assertEqual(i2.direct_tool, "browser_control")
        self.assertEqual(i2.direct_args, {"action": "search", "query": "space news"})

        i3 = IntentClassifier.classify("search the web for python 3.12")
        self.assertEqual(i3.category, "browser_control")
        self.assertEqual(i3.direct_tool, "browser_control")
        self.assertEqual(i3.direct_args, {"action": "search", "query": "python 3.12"})


if __name__ == "__main__":
    unittest.main()
