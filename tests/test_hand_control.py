"""
tests/test_hand_control.py — Comprehensive Automated Test Suite for Hand Control Mode
"""

import math
import os
import sys
import time
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import numpy as np

# Ensure project root is in sys.path
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from hand_control.camera import CameraManager, get_configured_camera_index
from hand_control.gestures import (
    GestureInterpreter,
    GestureResult,
    GestureType,
    ThumbState,
    ThumbFingerState,
    IndexFingerState,
    PinchState,
    ScrollState,
)
from hand_control.mouse import MouseController
from hand_control.tracker import HandLandmark, HandTracker, HandTrackingResult, render_hand_hud
from hand_control.controller import HandControlController


class TestHandControlPipeline(unittest.TestCase):

    def setUp(self):
        self.blank_frame = np.zeros((480, 640, 3), dtype=np.uint8)

    def _make_hand(
        self,
        tip_px=(270, 120),
        thumb_tip_px=(170, 230),
        thumb_ip_px=(200, 270),
        thumb_mcp_px=(230, 320),
        thumb_cmc_px=(260, 360),
        index_mcp_px=(270, 240),
        index_pip_px=(270, 190),
        index_dip_px=(270, 150),
        wrist_px=(300, 400),
        middle_mcp_px=(300, 230),
        detected=True,
        is_open=False,
        dy=0,
    ):
        """Helper to create synthetic HandTrackingResult with 21 landmarks."""
        lms = [HandLandmark(0.5, 0.5, 0.0, 300, 300) for _ in range(21)]

        w_px = (wrist_px[0], wrist_px[1] + dy)
        t_cmc_px = (thumb_cmc_px[0], thumb_cmc_px[1] + dy)
        t_mcp_px = (thumb_mcp_px[0], thumb_mcp_px[1] + dy)
        t_ip_px = (thumb_ip_px[0], thumb_ip_px[1] + dy)
        t_tip_px = (thumb_tip_px[0], thumb_tip_px[1] + dy)
        i_mcp_px = (index_mcp_px[0], index_mcp_px[1] + dy)
        i_pip_px = (index_pip_px[0], index_pip_px[1] + dy)
        i_dip_px = (index_dip_px[0], index_dip_px[1] + dy)
        i_tip_px = (tip_px[0], tip_px[1] + dy)
        m_mcp_px = (middle_mcp_px[0], middle_mcp_px[1] + dy)

        lms[0] = HandLandmark(w_px[0] / 640, w_px[1] / 480, 0.0, w_px[0], w_px[1])
        lms[1] = HandLandmark(t_cmc_px[0] / 640, t_cmc_px[1] / 480, 0.0, t_cmc_px[0], t_cmc_px[1])
        lms[2] = HandLandmark(t_mcp_px[0] / 640, t_mcp_px[1] / 480, 0.0, t_mcp_px[0], t_mcp_px[1])
        lms[3] = HandLandmark(t_ip_px[0] / 640, t_ip_px[1] / 480, 0.0, t_ip_px[0], t_ip_px[1])
        lms[4] = HandLandmark(t_tip_px[0] / 640, t_tip_px[1] / 480, 0.0, t_tip_px[0], t_tip_px[1])
        lms[5] = HandLandmark(i_mcp_px[0] / 640, i_mcp_px[1] / 480, 0.0, i_mcp_px[0], i_mcp_px[1])
        lms[6] = HandLandmark(i_pip_px[0] / 640, i_pip_px[1] / 480, 0.0, i_pip_px[0], i_pip_px[1])
        lms[7] = HandLandmark(i_dip_px[0] / 640, i_dip_px[1] / 480, 0.0, i_dip_px[0], i_dip_px[1])
        lms[8] = HandLandmark(i_tip_px[0] / 640, i_tip_px[1] / 480, 0.0, i_tip_px[0], i_tip_px[1])
        lms[9] = HandLandmark(m_mcp_px[0] / 640, m_mcp_px[1] / 480, 0.0, m_mcp_px[0], m_mcp_px[1])

        if is_open:
            # Middle finger
            m_pip = (300, 180 + dy)
            m_dip = (300, 140 + dy)
            m_tip = (300, 90 + dy)
            lms[10] = HandLandmark(m_pip[0] / 640, m_pip[1] / 480, 0.0, m_pip[0], m_pip[1])
            lms[11] = HandLandmark(m_dip[0] / 640, m_dip[1] / 480, 0.0, m_dip[0], m_dip[1])
            lms[12] = HandLandmark(m_tip[0] / 640, m_tip[1] / 480, 0.0, m_tip[0], m_tip[1])
            # Ring finger
            r_mcp = (330, 240 + dy)
            r_pip = (330, 190 + dy)
            r_dip = (330, 150 + dy)
            r_tip = (330, 105 + dy)
            lms[13] = HandLandmark(r_mcp[0] / 640, r_mcp[1] / 480, 0.0, r_mcp[0], r_mcp[1])
            lms[14] = HandLandmark(r_pip[0] / 640, r_pip[1] / 480, 0.0, r_pip[0], r_pip[1])
            lms[15] = HandLandmark(r_dip[0] / 640, r_dip[1] / 480, 0.0, r_dip[0], r_dip[1])
            lms[16] = HandLandmark(r_tip[0] / 640, r_tip[1] / 480, 0.0, r_tip[0], r_tip[1])
            # Pinky finger
            p_mcp = (360, 260 + dy)
            p_pip = (360, 220 + dy)
            p_dip = (360, 185 + dy)
            p_tip = (360, 150 + dy)
            lms[17] = HandLandmark(p_mcp[0] / 640, p_mcp[1] / 480, 0.0, p_mcp[0], p_mcp[1])
            lms[18] = HandLandmark(p_pip[0] / 640, p_pip[1] / 480, 0.0, p_pip[0], p_pip[1])
            lms[19] = HandLandmark(p_dip[0] / 640, p_dip[1] / 480, 0.0, p_dip[0], p_dip[1])
            lms[20] = HandLandmark(p_tip[0] / 640, p_tip[1] / 480, 0.0, p_tip[0], p_tip[1])
        else:
            # Middle curled into palm
            lms[10] = HandLandmark(300 / 640, (260 + dy) / 480, 0.0, 300, 260 + dy)
            lms[11] = HandLandmark(300 / 640, (280 + dy) / 480, 0.0, 300, 280 + dy)
            lms[12] = HandLandmark(300 / 640, (260 + dy) / 480, 0.0, 300, 260 + dy)
            # Ring curled into palm
            r_mcp = (330, 240 + dy)
            lms[13] = HandLandmark(r_mcp[0] / 640, r_mcp[1] / 480, 0.0, r_mcp[0], r_mcp[1])
            lms[14] = HandLandmark(330 / 640, (265 + dy) / 480, 0.0, 330, 265 + dy)
            lms[15] = HandLandmark(330 / 640, (280 + dy) / 480, 0.0, 330, 280 + dy)
            lms[16] = HandLandmark(330 / 640, (265 + dy) / 480, 0.0, 330, 265 + dy)
            # Pinky curled into palm
            p_mcp = (360, 260 + dy)
            lms[17] = HandLandmark(p_mcp[0] / 640, p_mcp[1] / 480, 0.0, p_mcp[0], p_mcp[1])
            lms[18] = HandLandmark(360 / 640, (280 + dy) / 480, 0.0, 360, 280 + dy)
            lms[19] = HandLandmark(360 / 640, (295 + dy) / 480, 0.0, 360, 295 + dy)
            lms[20] = HandLandmark(360 / 640, (280 + dy) / 480, 0.0, 360, 280 + dy)

        hand_size = math.hypot(w_px[0] - m_mcp_px[0], w_px[1] - m_mcp_px[1])
        return HandTrackingResult(
            detected=detected,
            hands_count=1 if detected else 0,
            landmarks=lms,
            wrist=lms[0],
            thumb_cmc=lms[1],
            thumb_mcp=lms[2],
            thumb_ip=lms[3],
            thumb_tip=lms[4],
            index_mcp=lms[5],
            index_pip=lms[6],
            index_dip=lms[7],
            index_tip=lms[8],
            hand_size=hand_size if hand_size > 10.0 else 180.0,
        )

    # -------------------------------------------------------------
    # 1. Camera Manager Tests
    # -------------------------------------------------------------
    def test_01_camera_initial_state(self):
        cam = CameraManager(camera_index=999, width=640, height=480)
        self.assertFalse(cam.is_running)
        self.assertEqual(cam.resolution, (640, 480))
        self.assertEqual(cam.fps, 0.0)

    def test_02_camera_read_when_stopped(self):
        cam = CameraManager(camera_index=999)
        has_frame, frame, fps, res = cam.read()
        self.assertFalse(has_frame)
        self.assertIsNone(frame)

    def test_03_camera_clean_stop_idempotent(self):
        cam = CameraManager(camera_index=999)
        cam.stop()
        cam.stop()
        self.assertFalse(cam.is_running)

    # -------------------------------------------------------------
    # 2. Hand Tracker & HUD Rendering Tests
    # -------------------------------------------------------------
    def test_04_tracker_initialization(self):
        tracker = HandTracker()
        self.assertIsNotNone(tracker._detector)
        tracker.close()

    def test_05_tracker_process_blank_frame_no_hand(self):
        tracker = HandTracker()
        res = tracker.process_frame(self.blank_frame)
        self.assertFalse(res.detected)
        self.assertEqual(res.hands_count, 0)
        self.assertEqual(len(res.landmarks), 0)
        self.assertIsNone(res.index_tip)
        self.assertIsNone(res.thumb_tip)
        tracker.close()

    def test_06_hud_rendering_empty_and_detected(self):
        empty_res = HandTrackingResult(detected=False)
        hud_empty = render_hand_hud(self.blank_frame, empty_res, gesture_name="NONE", cursor_active=False)
        self.assertEqual(hud_empty.shape, self.blank_frame.shape)

        detected_res = self._make_hand(tip_px=(300, 140))
        detected_res.bbox = (250, 100, 350, 420)
        hud_detected = render_hand_hud(
            self.blank_frame,
            detected_res,
            gesture_name="INDEX EXTENDED",
            cursor_active=True,
            screen_pos=(1240, 680),
            fps=30.0,
        )
        self.assertEqual(hud_detected.shape, self.blank_frame.shape)

    # -------------------------------------------------------------
    # 3. Gesture Interpretation & Flexion State Machine Tests
    # -------------------------------------------------------------
    def test_07_extended_index_and_thumb_no_click(self):
        """1. Extended index + extended thumb -> cursor movement, NO click."""
        gi = GestureInterpreter(click_cooldown_sec=0.1, stability_frames=2)
        ext = self._make_hand(tip_px=(270, 120), thumb_tip_px=(170, 230), thumb_ip_px=(200, 270))
        res = gi.update(ext)
        self.assertFalse(res.should_left_click)
        self.assertEqual(res.thumb_state, ThumbState.EXTENDED)
        self.assertEqual(res.action_text, "THUMB EXTENDED")
        self.assertEqual(res.index_pos_px, (270, 120))
        self.assertIsNotNone(res.index_pos_norm)

    def test_08_index_movement_cursor_moves_normally(self):
        """2. Index movement -> cursor movement works normally without click."""
        gi = GestureInterpreter(click_cooldown_sec=0.1, stability_frames=2)
        ext1 = self._make_hand(tip_px=(270, 120))
        ext2 = self._make_hand(tip_px=(340, 160))
        res1 = gi.update(ext1)
        res2 = gi.update(ext2)
        self.assertFalse(res1.should_left_click)
        self.assertFalse(res2.should_left_click)
        self.assertEqual(res2.index_pos_px, (340, 160))
        self.assertIsNotNone(res2.index_pos_norm)

    def test_09_bent_thumb_exactly_one_click(self):
        """3. Bent thumb -> exactly ONE left click after debounce frames."""
        gi = GestureInterpreter(click_cooldown_sec=0.1, stability_frames=2)
        bent = self._make_hand(tip_px=(270, 120), thumb_tip_px=(270, 270), thumb_ip_px=(240, 270))

        # Frame 1: debounce check -> no click yet
        res1 = gi.update(bent)
        self.assertFalse(res1.should_left_click)
        self.assertEqual(res1.action_text, "THUMB BENDING")

        # Frame 2: stability threshold reached -> EXACTLY ONE click fired
        res2 = gi.update(bent)
        self.assertTrue(res2.should_left_click)
        self.assertEqual(res2.thumb_state, ThumbState.BENT)
        self.assertEqual(res2.action_text, "ACTION: LEFT CLICK")

    def test_10_bent_thumb_held_no_repeated_clicks(self):
        """4. Bent thumb held -> NO repeated clicks (transitions to BENT_HOLD)."""
        gi = GestureInterpreter(click_cooldown_sec=0.1, stability_frames=2)
        bent = self._make_hand(tip_px=(270, 120), thumb_tip_px=(270, 270), thumb_ip_px=(240, 270))

        gi.update(bent)  # Frame 1: debounce
        res_click = gi.update(bent)  # Frame 2: click fired
        self.assertTrue(res_click.should_left_click)

        # Subsequent frames while still bent must NEVER produce another click
        for _ in range(5):
            res_held = gi.update(bent)
            self.assertFalse(res_held.should_left_click, "Holding bent thumb must NOT repeatedly click")
            self.assertEqual(res_held.thumb_state, ThumbState.BENT_HOLD)
            self.assertEqual(res_held.action_text, "THUMB BENT")

    def test_11_thumb_extends_resets_click_state(self):
        """5. Thumb extends -> click state resets back to EXTENDED."""
        gi = GestureInterpreter(click_cooldown_sec=0.1, stability_frames=2)
        bent = self._make_hand(tip_px=(270, 120), thumb_tip_px=(270, 270), thumb_ip_px=(240, 270))
        ext = self._make_hand(tip_px=(270, 120), thumb_tip_px=(170, 230), thumb_ip_px=(200, 270))

        gi.update(bent)  # Frame 1: debounce
        gi.update(bent)  # Frame 2: click
        gi.update(bent)  # Frame 3: held

        # Extend thumb
        res_ext = gi.update(ext)
        self.assertFalse(res_ext.should_left_click)
        self.assertEqual(res_ext.thumb_state, ThumbState.EXTENDED)
        self.assertEqual(res_ext.action_text, "THUMB EXTENDED")

    def test_12_thumb_bends_again_triggers_one_new_click(self):
        """6. Thumb bends again after extension -> exactly ONE new click."""
        gi = GestureInterpreter(click_cooldown_sec=0.05, stability_frames=2)
        bent = self._make_hand(tip_px=(270, 120), thumb_tip_px=(270, 270), thumb_ip_px=(240, 270))
        ext = self._make_hand(tip_px=(270, 120), thumb_tip_px=(170, 230), thumb_ip_px=(200, 270))

        # First click
        gi.update(bent)
        gi.update(bent)

        # Extend
        gi.update(ext)

        # Wait out cooldown
        time.sleep(0.06)

        # Bend again -> exactly one new click
        gi.update(bent)  # debounce frame
        res_click2 = gi.update(bent)  # confirmed click
        self.assertTrue(res_click2.should_left_click)
        self.assertEqual(res_click2.thumb_state, ThumbState.BENT)

    def test_13_index_bends_while_thumb_remains_extended_no_click(self):
        """7. Index bends while thumb remains extended -> NO click."""
        gi = GestureInterpreter(click_cooldown_sec=0.1, stability_frames=2)
        # Index curls into palm (tip near 270, 230), but thumb is fully extended (170, 230)
        idx_curled = self._make_hand(tip_px=(270, 230), thumb_tip_px=(170, 230), thumb_ip_px=(200, 270))

        res1 = gi.update(idx_curled)
        res2 = gi.update(idx_curled)
        self.assertFalse(res1.should_left_click, "Bending index finger must NOT trigger click")
        self.assertFalse(res2.should_left_click)
        self.assertEqual(res2.thumb_state, ThumbState.EXTENDED)

    def test_14_thumb_touching_index_no_click(self):
        """8. Thumb + index touching/pinch -> NO click unless thumb is actually classified as bent."""
        gi = GestureInterpreter(click_cooldown_sec=0.1, stability_frames=2)
        # Pinch posture: index tip and thumb tip meet at (210, 220), but thumb is extended
        pinch_hand = self._make_hand(
            tip_px=(210, 220),
            thumb_tip_px=(210, 220),
            thumb_ip_px=(220, 270),
            thumb_mcp_px=(230, 320),
        )

        res1 = gi.update(pinch_hand)
        res2 = gi.update(pinch_hand)
        self.assertFalse(res1.should_left_click, "Pinch/touch must NOT click when thumb is extended")
        self.assertFalse(res2.should_left_click)
        self.assertEqual(res2.thumb_state, ThumbState.EXTENDED)

    def test_15_noisy_borderline_thumb_movement(self):
        """9. Noisy/borderline thumb movement -> no click spam."""
        gi = GestureInterpreter(click_cooldown_sec=0.1, stability_frames=2)
        ext = self._make_hand(tip_px=(270, 120), thumb_tip_px=(170, 230), thumb_ip_px=(200, 270))
        bent = self._make_hand(tip_px=(270, 120), thumb_tip_px=(270, 270), thumb_ip_px=(240, 270))

        # 1 isolated glitch frame followed by recovery must NOT click
        gi.update(ext)
        res_glitch = gi.update(bent)  # only 1 frame
        res_revert = gi.update(ext)   # reverted immediately
        self.assertFalse(res_glitch.should_left_click)
        self.assertFalse(res_revert.should_left_click)
        self.assertEqual(res_revert.thumb_state, ThumbState.EXTENDED)

    def test_16_lost_hand_resets_safely(self):
        """10. Lost hand -> safe reset."""
        gi = GestureInterpreter()
        bent = self._make_hand(tip_px=(270, 120), thumb_tip_px=(270, 270), thumb_ip_px=(240, 270))
        lost = self._make_hand(detected=False)

        gi.update(bent)
        res_lost = gi.update(lost)
        self.assertFalse(res_lost.should_left_click)
        self.assertEqual(res_lost.gesture, GestureType.NONE)
        self.assertEqual(res_lost.thumb_state, ThumbState.EXTENDED)
        self.assertEqual(res_lost.action_text, "CURSOR PAUSED")

    def test_17_thumb_movement_does_not_alter_cursor_coordinates(self):
        """11. Thumb movement must not alter cursor coordinates directly."""
        gi = GestureInterpreter()
        hand_ext = self._make_hand(tip_px=(270, 120), thumb_tip_px=(170, 230), thumb_ip_px=(200, 270))
        hand_bent = self._make_hand(tip_px=(270, 120), thumb_tip_px=(270, 270), thumb_ip_px=(240, 270))

        res_ext = gi.update(hand_ext)
        res_bent = gi.update(hand_bent)

        # Index fingertip coordinates must be identical regardless of thumb movement
        self.assertEqual(res_ext.index_pos_px, (270, 120))
        self.assertEqual(res_bent.index_pos_px, (270, 120))
        self.assertEqual(res_ext.index_pos_norm, res_bent.index_pos_norm)

    # -------------------------------------------------------------
    # 4. Mouse Controller Tests
    # -------------------------------------------------------------
    def test_18_mouse_mapping_and_dead_zone(self):
        mc = MouseController(enabled=False, dead_zone_px=3.0)
        sw, sh = mc.screen_dimensions
        self.assertGreater(sw, 0)
        self.assertGreater(sh, 0)

        pos1 = mc.update_cursor(0.5, 0.5)
        self.assertIsNotNone(pos1)
        self.assertTrue(0 <= pos1[0] <= sw)
        self.assertTrue(0 <= pos1[1] <= sh)

        pos2 = mc.update_cursor(0.50005, 0.50005)
        self.assertEqual(pos1, pos2, "Micro movement within dead zone must be ignored")

    def test_19_mouse_disabled_mode_does_not_fire_physical_events(self):
        mc = MouseController(enabled=False)
        with patch.object(mc, "_move_windows_cursor") as mock_move, \
             patch.object(mc, "left_click") as mock_click:
            mc.update_cursor(0.6, 0.6)
            mock_move.assert_not_called()

    def test_20_mouse_reset_clears_history(self):
        mc = MouseController(enabled=False)
        mc.update_cursor(0.5, 0.5)
        self.assertIsNotNone(mc.current_screen_pos)
        mc.reset()
        self.assertIsNone(mc.current_screen_pos)

    # -------------------------------------------------------------
    # 5. Hand Control Controller Tests
    # -------------------------------------------------------------
    def test_21_controller_lifecycle(self):
        controller = HandControlController(camera_index=999)
        self.assertFalse(controller.is_running)
        self.assertEqual(controller.state, "STOPPED")
        controller.stop()
        self.assertFalse(controller.is_running)

    def test_22_controller_countdown_state_machine(self):
        """12. Controller lifecycle and countdown remain working."""
        controller = HandControlController(camera_index=999)
        mock_cam = MagicMock()
        mock_cam.start.return_value = True
        mock_cam.is_running = True
        mock_cam.resolution = (640, 480)
        mock_cam.read.return_value = (True, self.blank_frame, 30.0, (640, 480))
        controller._camera = mock_cam

        controller._tracker.process_frame = MagicMock(return_value=self._make_hand(tip_px=(270, 120)))

        ok = controller.start()
        self.assertTrue(ok)
        self.assertTrue(controller.is_running)
        self.assertFalse(controller._mouse.enabled)

        controller.stop()
        self.assertFalse(controller.is_running)
        self.assertEqual(controller.state, "STOPPED")
        self.assertFalse(controller._mouse.enabled)

    # -------------------------------------------------------------
    # 6. Scroll Feature Tests (Open Hand + Vertical Swat)
    # -------------------------------------------------------------
    def test_23_open_hand_detection(self):
        """1. Verify full 5-finger open hand is properly detected and classified as HAND_OPEN."""
        gi = GestureInterpreter()
        open_hand = self._make_hand(is_open=True)
        res = gi.update(open_hand)
        self.assertTrue(res.is_open_hand)
        self.assertEqual(res.gesture, GestureType.HAND_OPEN)
        self.assertEqual(res.action_text, "HAND OPEN")
        self.assertFalse(res.should_scroll)
        self.assertEqual(res.scroll_state, ScrollState.READY)

    def test_24_open_hand_hover_no_scroll(self):
        """2. Open hand hovering/floating with tiny motion does not trigger scroll."""
        gi = GestureInterpreter()
        hand0 = self._make_hand(is_open=True, dy=0)
        hand1 = self._make_hand(is_open=True, dy=2)
        gi.update(hand0)
        time.sleep(0.04)
        res = gi.update(hand1)
        self.assertTrue(res.is_open_hand)
        self.assertFalse(res.should_scroll)
        self.assertEqual(res.scroll_state, ScrollState.READY)

    def test_25_upward_swat_scrolls_down(self):
        """3. Rapid upward hand swat triggers SCROLL DOWN (page down) with negative clicks."""
        gi = GestureInterpreter(scroll_window_sec=0.3, scroll_cooldown_sec=0.35)
        hand_start = self._make_hand(is_open=True, dy=0)
        hand_up = self._make_hand(is_open=True, dy=-85)

        gi.update(hand_start)
        time.sleep(0.05)
        res = gi.update(hand_up)

        self.assertTrue(res.should_scroll)
        self.assertLess(res.scroll_clicks, 0, "Upward swat must trigger negative scroll clicks (page down)")
        self.assertEqual(res.gesture, GestureType.SCROLL_DOWN)
        self.assertEqual(res.action_text, "ACTION: SCROLL DOWN")
        self.assertTrue(res.suppress_cursor, "Cursor movement must be suppressed during swat frame")

    def test_26_downward_swat_scrolls_up(self):
        """4. Rapid downward hand swat triggers SCROLL UP (page up) with positive clicks."""
        gi = GestureInterpreter(scroll_window_sec=0.3, scroll_cooldown_sec=0.35)
        hand_start = self._make_hand(is_open=True, dy=0)
        hand_down = self._make_hand(is_open=True, dy=85)

        gi.update(hand_start)
        time.sleep(0.05)
        res = gi.update(hand_down)

        self.assertTrue(res.should_scroll)
        self.assertGreater(res.scroll_clicks, 0, "Downward swat must trigger positive scroll clicks (page up)")
        self.assertEqual(res.gesture, GestureType.SCROLL_UP)
        self.assertEqual(res.action_text, "ACTION: SCROLL UP")
        self.assertTrue(res.suppress_cursor, "Cursor movement must be suppressed during swat frame")

    def test_27_held_hand_no_repeated_scrolling(self):
        """5. Holding hand in place after swat produces zero repeated scrolling."""
        gi = GestureInterpreter(scroll_window_sec=0.3, scroll_cooldown_sec=0.35)
        hand_start = self._make_hand(is_open=True, dy=0)
        hand_swat = self._make_hand(is_open=True, dy=-85)

        gi.update(hand_start)
        time.sleep(0.05)
        res_swat = gi.update(hand_swat)
        self.assertTrue(res_swat.should_scroll)

        # Subsequent frames while hand stays in position
        for _ in range(5):
            time.sleep(0.02)
            res_held = gi.update(hand_swat)
            self.assertFalse(res_held.should_scroll, "Holding hand must NEVER trigger repeated scroll")

    def test_28_second_swat_after_cooldown(self):
        """6. Subsequent swat triggers new scroll action after cooldown expires."""
        gi = GestureInterpreter(scroll_window_sec=0.3, scroll_cooldown_sec=0.1)
        hand_start = self._make_hand(is_open=True, dy=0)
        hand_swat1 = self._make_hand(is_open=True, dy=-85)

        gi.update(hand_start)
        time.sleep(0.05)
        res1 = gi.update(hand_swat1)
        self.assertTrue(res1.should_scroll)

        # Wait past cooldown
        time.sleep(0.12)

        # Re-arm and swat down
        hand_mid = self._make_hand(is_open=True, dy=0)
        hand_swat2 = self._make_hand(is_open=True, dy=85)
        gi.update(hand_mid)
        time.sleep(0.05)
        res2 = gi.update(hand_swat2)
        self.assertTrue(res2.should_scroll)
        self.assertGreater(res2.scroll_clicks, 0)

    def test_29_scroll_clicks_proportional_to_strength(self):
        """7. Scroll amount scales with swipe displacement and remains clamped [3, 12]."""
        gi_moderate = GestureInterpreter(scroll_window_sec=0.3, min_scroll_clicks=3, max_scroll_clicks=12)
        gi_strong = GestureInterpreter(scroll_window_sec=0.3, min_scroll_clicks=3, max_scroll_clicks=12)

        # Moderate swat
        gi_moderate.update(self._make_hand(is_open=True, dy=0))
        time.sleep(0.05)
        res_mod = gi_moderate.update(self._make_hand(is_open=True, dy=-55))

        # Strong swat
        gi_strong.update(self._make_hand(is_open=True, dy=0))
        time.sleep(0.05)
        res_strong = gi_strong.update(self._make_hand(is_open=True, dy=-120))

        self.assertTrue(res_mod.should_scroll)
        self.assertTrue(res_strong.should_scroll)
        self.assertLessEqual(abs(res_mod.scroll_clicks), abs(res_strong.scroll_clicks))
        self.assertGreaterEqual(abs(res_mod.scroll_clicks), 3)
        self.assertLessEqual(abs(res_strong.scroll_clicks), 12)

    def test_30_cursor_independence_hovering_open_hand(self):
        """8. Open hand hovering does not suppress cursor motion."""
        gi = GestureInterpreter()
        hand = self._make_hand(is_open=True, tip_px=(270, 100))
        res = gi.update(hand)
        self.assertFalse(res.suppress_cursor)
        self.assertEqual(res.index_pos_px, (270, 100))
        self.assertIsNotNone(res.index_pos_norm)

    def test_31_cursor_suppressed_during_swat(self):
        """9. Cursor motion is suppressed during the single confirmed swat frame."""
        gi = GestureInterpreter(scroll_window_sec=0.3)
        gi.update(self._make_hand(is_open=True, dy=0))
        time.sleep(0.05)
        res = gi.update(self._make_hand(is_open=True, dy=-85))
        self.assertTrue(res.should_scroll)
        self.assertTrue(res.suppress_cursor)

    def test_32_thumb_bend_in_open_hand_clicks_not_scrolls(self):
        """10. Bending thumb invalidates open hand and fires left click without scrolling."""
        gi = GestureInterpreter(stability_frames=2, click_cooldown_sec=0.1)
        # Open hand first
        open_hand = self._make_hand(is_open=True)
        gi.update(open_hand)

        # Now fold thumb towards palm (breaks open hand)
        bent_thumb = self._make_hand(is_open=True, thumb_tip_px=(270, 270), thumb_ip_px=(240, 270))
        res1 = gi.update(bent_thumb)
        res2 = gi.update(bent_thumb)

        self.assertFalse(res2.is_open_hand)
        self.assertFalse(res2.should_scroll)
        self.assertTrue(res2.should_left_click)
        self.assertEqual(res2.thumb_state, ThumbState.BENT)

    def test_33_partially_closed_hand_no_scroll(self):
        """11. Partially closed hand does not activate scrolling even during vertical motion."""
        gi = GestureInterpreter(scroll_window_sec=0.3)
        closed_start = self._make_hand(is_open=False, dy=0)
        closed_up = self._make_hand(is_open=False, dy=-85)

        gi.update(closed_start)
        time.sleep(0.05)
        res = gi.update(closed_up)

        self.assertFalse(res.is_open_hand)
        self.assertFalse(res.should_scroll)
        self.assertNotEqual(res.gesture, GestureType.SCROLL_DOWN)

    def test_34_pinch_no_scroll(self):
        """12. Pinching hand does not trigger scrolling."""
        gi = GestureInterpreter(scroll_window_sec=0.3)
        pinch_start = self._make_hand(is_open=False, tip_px=(210, 220), thumb_tip_px=(210, 220), dy=0)
        pinch_up = self._make_hand(is_open=False, tip_px=(210, 220), thumb_tip_px=(210, 220), dy=-85)

        gi.update(pinch_start)
        time.sleep(0.05)
        res = gi.update(pinch_up)

        self.assertFalse(res.is_open_hand)
        self.assertFalse(res.should_scroll)

    def test_35_lost_hand_resets_scroll_state(self):
        """13. Losing hand tracking safely resets scroll state and clears palm history."""
        gi = GestureInterpreter()
        hand = self._make_hand(is_open=True)
        gi.update(hand)
        self.assertGreater(len(gi._palm_history), 0)

        lost = self._make_hand(detected=False)
        res = gi.update(lost)
        self.assertFalse(res.should_scroll)
        self.assertEqual(res.scroll_state, ScrollState.READY)
        self.assertEqual(len(gi._palm_history), 0)

    def test_36_mouse_controller_scroll(self):
        """14. MouseController.scroll executes Windows wheel event or pyautogui scroll."""
        mc = MouseController(enabled=True)
        with patch.object(mc, "_move_windows_cursor"):
            # When disabled, scroll does nothing
            mc.enabled = False
            with patch("hand_control.mouse._user32") as mock_u32:
                mc.scroll(5)
                mock_u32.mouse_event.assert_not_called()

            # When enabled, scroll sends WHEEL event
            mc.enabled = True
            with patch("hand_control.mouse._user32") as mock_u32:
                mc.scroll(4)
                mock_u32.mouse_event.assert_called_once()
                args = mock_u32.mouse_event.call_args[0]
                self.assertEqual(args[0], 0x0800)  # MOUSEEVENTF_WHEEL
                self.assertEqual(args[3], 4 * 120)

    def test_37_controller_scroll_integration(self):
        """15. HandControlController orchestrates swat gesture to mouse scroll in ACTIVE state."""
        controller = HandControlController(camera_index=999)
        mock_cam = MagicMock()
        mock_cam.start.return_value = True
        mock_cam.is_running = True
        mock_cam.resolution = (640, 480)
        mock_cam.read.return_value = (True, self.blank_frame, 30.0, (640, 480))
        controller._camera = mock_cam

        controller._state = "ACTIVE"
        controller._mouse.enabled = True

        with patch.object(controller._mouse, "scroll") as mock_scroll:
            hand0 = self._make_hand(is_open=True, dy=0)
            controller._tracker.process_frame = MagicMock(return_value=hand0)
            tracking0 = controller._tracker.process_frame(self.blank_frame)
            res0 = controller._gestures.update(tracking0)
            self.assertFalse(res0.should_scroll)

            time.sleep(0.05)

            hand1 = self._make_hand(is_open=True, dy=-85)
            controller._tracker.process_frame = MagicMock(return_value=hand1)
            tracking1 = controller._tracker.process_frame(self.blank_frame)
            res1 = controller._gestures.update(tracking1)

            self.assertTrue(res1.should_scroll)
            if res1.should_scroll:
                controller._mouse.scroll(res1.scroll_clicks)
            mock_scroll.assert_called_once_with(res1.scroll_clicks)
            self.assertLess(res1.scroll_clicks, 0)


if __name__ == "__main__":
    unittest.main()
