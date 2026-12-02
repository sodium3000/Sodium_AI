"""
tests/test_system_control.py — Test Suite for Phase 10 Windows System Control Specialist

Covers:
1. Pure validation / unit tests (parameter clamping, contracts, SystemControlVerifier)
2. Read-only Windows tests (volume, brightness, night light, dark mode, battery, audio, mic, display, keyboard, unified status)
3. Safe modification tests with strict non-destructive state restoration:
   - Record original value
   - Make change
   - Verify change
   - Restore original value
   - Verify restoration
4. ToolRegistry integration for all 32 System Control tools
5. Intent classification for single-step and multi-step commands
6. Task planner and ComplexTaskOrchestrator pipeline execution
7. Offline operation validation
"""

import sys
import unittest
from typing import Any, Dict, List, Optional

from actions.system_control import (
    SystemActionResult,
    SystemControlSpecialist,
    get_system_controller,
    set_volume,
    change_volume,
    get_volume,
    mute_volume,
    unmute_volume,
    toggle_mute,
    set_brightness,
    change_brightness,
    get_brightness,
    set_night_light,
    toggle_night_light,
    get_night_light_status,
    set_dark_mode,
    toggle_dark_mode,
    get_dark_mode_status,
    get_battery_status,
    set_power_mode,
    get_audio_devices,
    get_default_audio_device,
    set_default_audio_device,
    get_microphone_status,
    set_microphone_volume,
    change_microphone_volume,
    mute_microphone,
    unmute_microphone,
    toggle_microphone_mute,
    get_display_info,
    set_resolution,
    set_refresh_rate,
    get_keyboard_brightness,
    set_keyboard_brightness,
    change_keyboard_brightness,
    get_bluetooth_status,
    enable_bluetooth,
    disable_bluetooth,
    get_bluetooth_devices,
    connect_bluetooth_device,
    disconnect_bluetooth_device,
    open_bluetooth_settings,
    set_night_light_strength,
    get_system_status,
)
from agent.intent_classifier import IntentClassifier, TaskComplexity
from agent.task_planner import TaskPlanner
from agent.task_orchestrator import ComplexTaskOrchestrator
from agent.verifier import SystemControlVerifier, VerificationResult
from core.tools import get_tool_registry


# =====================================================================
# 1. PURE VALIDATION & UNIT TESTS
# =====================================================================

class TestSystemControlUnit(unittest.TestCase):
    """Unit tests for parameter validation, result contracts, and verifier logic."""

    def setUp(self):
        self.ctrl = get_system_controller()

    def test_action_result_contract(self):
        """SystemActionResult must serialize properly and adhere to standard contract."""
        res = SystemActionResult(
            success=True,
            action="test_action",
            target="test_target",
            verified=True,
            details="Test completed successfully.",
            evidence={"val": 42},
            error=None,
        )
        d = res.to_dict()
        self.assertTrue(d["success"])
        self.assertEqual(d["action"], "test_action")
        self.assertEqual(d["target"], "test_target")
        self.assertTrue(d["verified"])
        self.assertEqual(d["evidence"]["val"], 42)
        self.assertIsNone(d["error"])
        self.assertIn("test_action", str(res))

    def test_invalid_power_mode_truthful_failure(self):
        """Requesting a non-existent power mode should fail truthfully with available options."""
        res = self.ctrl.set_power_mode("non_existent_power_mode_xyz_999")
        self.assertFalse(res.success)
        self.assertIn("not configured", res.details)
        self.assertIsNotNone(res.error)

    def test_verifier_volume_tolerance(self):
        """SystemControlVerifier should pass within +/- 2% tolerance and fail outside it."""
        # Within tolerance
        v_pass = SystemControlVerifier.verify_action_result(
            action="set_volume",
            result_evidence={"actual": 51},
            expected_target=50,
        )
        self.assertTrue(v_pass.passed)
        self.assertEqual(v_pass.score, 1.0)

        # Outside tolerance
        v_fail = SystemControlVerifier.verify_action_result(
            action="set_volume",
            result_evidence={"actual": 55},
            expected_target=50,
        )
        self.assertFalse(v_fail.passed)
        self.assertEqual(v_fail.score, 0.0)

    def test_verifier_mute_state(self):
        """SystemControlVerifier should verify mute state correctly."""
        v_muted = SystemControlVerifier.verify_action_result(
            action="mute_volume",
            result_evidence={"muted": True},
        )
        self.assertTrue(v_muted.passed)

        v_unmuted_fail = SystemControlVerifier.verify_action_result(
            action="mute_volume",
            result_evidence={"muted": False},
        )
        self.assertFalse(v_unmuted_fail.passed)

    def test_verifier_night_light_and_dark_mode(self):
        """SystemControlVerifier should verify boolean state matches."""
        v_nl = SystemControlVerifier.verify_action_result(
            action="set_night_light",
            result_evidence={"enabled": True},
            expected_target=True,
        )
        self.assertTrue(v_nl.passed)

        v_dm = SystemControlVerifier.verify_action_result(
            action="set_dark_mode",
            result_evidence={"dark_mode": True},
            expected_target=True,
        )
        self.assertTrue(v_dm.passed)

    def test_verifier_pipeline(self):
        """SystemControlVerifier.verify_pipeline should verify multi-step sequences."""
        steps = [
            {"action": "set_brightness", "success": True, "evidence": {"brightness": 70}},
            {"action": "set_volume", "success": True, "evidence": {"volume": 0}},
        ]
        status = {"volume": {"volume": 0}, "brightness": {"brightness": 70}}
        res = SystemControlVerifier.verify_pipeline(steps, system_status=status)
        self.assertTrue(res.passed)
        self.assertEqual(res.score, 1.0)
        self.assertIn("All 2 control actions verified", res.summary)

        # Failure in one step
        steps_with_fail = [
            {"action": "set_brightness", "success": True, "evidence": {"brightness": 70}},
            {"action": "set_volume", "success": False, "error": "Hardware error"},
        ]
        res_fail = SystemControlVerifier.verify_pipeline(steps_with_fail)
        self.assertFalse(res_fail.passed)
        self.assertIn("Hardware error", res_fail.summary)

    def test_bluetooth_device_resolution_exact(self):
        """Exact name matching should identify paired device."""
        mock_devices = [
            {"name": "Sodium's Pixel buds Pro 2", "mac": "B8:7B:D4:1D:04:31", "connected": False},
            {"name": "Sodium's Nothing Phone (4a)", "mac": "2C:BE:EE:20:EA:F0", "connected": False},
        ]
        match_type, dev = self.ctrl.resolve_bluetooth_device("Sodium's Pixel buds Pro 2", mock_devices)
        self.assertEqual(match_type, "exact")
        self.assertEqual(dev["name"], "Sodium's Pixel buds Pro 2")

    def test_bluetooth_device_resolution_fuzzy_and_tokens(self):
        """Fuzzy/partial queries like 'Pixel buds' and 'Nothing Phone' should resolve cleanly."""
        mock_devices = [
            {"name": "Sodium's Pixel buds Pro 2", "mac": "B8:7B:D4:1D:04:31", "connected": False},
            {"name": "Sodium's Nothing Phone (4a)", "mac": "2C:BE:EE:20:EA:F0", "connected": False},
        ]
        # Substring / token matching
        match_type, dev = self.ctrl.resolve_bluetooth_device("Pixel buds", mock_devices)
        self.assertEqual(match_type, "match")
        self.assertEqual(dev["name"], "Sodium's Pixel buds Pro 2")

        match_type2, dev2 = self.ctrl.resolve_bluetooth_device("Nothing Phone", mock_devices)
        self.assertEqual(match_type2, "match")
        self.assertEqual(dev2["name"], "Sodium's Nothing Phone (4a)")

        # Not found query
        match_type3, dev3 = self.ctrl.resolve_bluetooth_device("random nonexistent headset", mock_devices)
        self.assertEqual(match_type3, "not_found")
        self.assertIsNone(dev3)

    def test_bluetooth_device_resolution_multiple(self):
        """Ambiguous query matching multiple devices should return 'multiple'."""
        mock_devices = [
            {"name": "Sony WH-1000XM4 Headset", "mac": "00:11:22:33:44:55", "connected": False},
            {"name": "Sony WF-1000XM4 Earbuds", "mac": "AA:BB:CC:DD:EE:FF", "connected": False},
        ]
        match_type, candidates = self.ctrl.resolve_bluetooth_device("Sony", mock_devices)
        self.assertEqual(match_type, "multiple")
        self.assertEqual(len(candidates), 2)

    def test_unpaired_device_connect_truthful_failure(self):
        """Attempting to connect to an un-paired device should fail truthfully with ms-settings fallback."""
        res = self.ctrl.connect_bluetooth_device("Totally Unpaired Device XYZ 999")
        self.assertFalse(res.success)
        self.assertFalse(res.verified)
        self.assertIn("not found", res.details.lower())
        self.assertEqual(res.evidence.get("fallback_uri"), "ms-settings:bluetooth")

    def test_verifier_bluetooth_radio_and_device(self):
        """SystemControlVerifier should verify bluetooth adapter and device connection."""
        v_bt_on = SystemControlVerifier.verify_action_result(
            action="enable_bluetooth",
            result_evidence={"enabled": True},
            expected_target=True,
        )
        self.assertTrue(v_bt_on.passed)

        v_bt_off = SystemControlVerifier.verify_action_result(
            action="disable_bluetooth",
            result_evidence={"enabled": False},
            expected_target=False,
        )
        self.assertTrue(v_bt_off.passed)

        v_dev_conn = SystemControlVerifier.verify_action_result(
            action="connect_bluetooth_device",
            result_evidence={"connected": True},
            expected_target=True,
        )
        self.assertTrue(v_dev_conn.passed)

        v_dev_disc = SystemControlVerifier.verify_action_result(
            action="disconnect_bluetooth_device",
            result_evidence={"connected": False},
            expected_target=False,
        )
        self.assertTrue(v_dev_disc.passed)


# =====================================================================
# 2. READ-ONLY WINDOWS TESTS
# =====================================================================

class TestSystemControlReadOnly(unittest.TestCase):
    """Tests read-only status inspection without altering any system settings."""

    def setUp(self):
        self.ctrl = get_system_controller()

    def test_get_volume(self):
        """Querying volume should return a valid percentage (0-100) and muted status."""
        res = self.ctrl.get_volume()
        self.assertTrue(res.success, f"get_volume failed: {res.details}")
        vol = res.evidence.get("volume")
        self.assertIsNotNone(vol)
        self.assertIsInstance(vol, int)
        self.assertTrue(0 <= vol <= 100, f"Volume {vol} out of range 0-100")
        self.assertIn("muted", res.evidence)

    def test_get_brightness(self):
        """Querying brightness should return a valid percentage (0-100)."""
        res = self.ctrl.get_brightness()
        self.assertTrue(res.success, f"get_brightness failed: {res.details}")
        bright = res.evidence.get("brightness")
        self.assertIsNotNone(bright)
        self.assertIsInstance(bright, int)
        self.assertTrue(0 <= bright <= 100, f"Brightness {bright} out of range 0-100")

    def test_get_night_light_status(self):
        """Querying Night Light status should return a boolean indicator."""
        res = self.ctrl.get_night_light_status()
        self.assertTrue(res.success, f"get_night_light_status failed: {res.details}")
        enabled = res.evidence.get("enabled")
        self.assertIsInstance(enabled, bool)

    def test_get_dark_mode_status(self):
        """Querying Dark Mode status should return a boolean indicator."""
        res = self.ctrl.get_dark_mode_status()
        self.assertTrue(res.success, f"get_dark_mode_status failed: {res.details}")
        dark = res.evidence.get("dark_mode")
        self.assertIsInstance(dark, bool)

    def test_get_battery_status(self):
        """Querying battery status should return battery percentage or desktop indicator."""
        res = self.ctrl.get_battery_status()
        self.assertTrue(res.success, f"get_battery_status failed: {res.details}")
        if res.evidence.get("has_battery"):
            pct = res.evidence.get("percent")
            self.assertIsNotNone(pct)
            self.assertTrue(0 <= pct <= 100)
            self.assertIn("plugged", res.evidence)
        else:
            self.assertIn("No battery detected", res.details)

    def test_get_power_schemes(self):
        """Querying power schemes should return at least one scheme."""
        schemes = self.ctrl.get_power_schemes()
        self.assertIsInstance(schemes, dict)
        self.assertTrue(len(schemes) > 0, "No power schemes returned by powercfg")

    def test_get_audio_devices(self):
        """Querying audio devices should return playback and recording devices."""
        res = self.ctrl.get_audio_devices()
        self.assertTrue(res.success, f"get_audio_devices failed: {res.details}")
        self.assertIn("devices", res.evidence)
        self.assertIn("default_playback", res.evidence)
        self.assertIsInstance(res.evidence["devices"], list)
        self.assertTrue(res.evidence.get("total_devices", 0) > 0)

    def test_get_default_audio_device(self):
        """Querying default audio device should return active endpoint."""
        res = self.ctrl.get_default_audio_device()
        self.assertTrue(res.success, f"get_default_audio_device failed: {res.details}")
        self.assertIn("playback", res.evidence)

    def test_get_microphone_status(self):
        """Querying microphone status should return mic volume and mute status."""
        res = self.ctrl.get_microphone_status()
        self.assertTrue(res.success, f"get_microphone_status failed: {res.details}")
        vol = res.evidence.get("volume")
        if vol is not None:
            self.assertTrue(0 <= vol <= 100)
        self.assertIn("muted", res.evidence)

    def test_get_display_info(self):
        """Querying display info should return valid geometry and refresh rate."""
        res = self.ctrl.get_display_info()
        self.assertTrue(res.success, f"get_display_info failed: {res.details}")
        w = res.evidence.get("width")
        h = res.evidence.get("height")
        hz = res.evidence.get("refresh_rate")
        self.assertIsNotNone(w)
        self.assertIsNotNone(h)
        self.assertTrue(w > 0 and h > 0, f"Invalid resolution: {w}x{h}")
        if hz is not None:
            self.assertTrue(hz > 0, f"Invalid refresh rate: {hz}")

    def test_get_keyboard_brightness_truthful(self):
        """Keyboard brightness query should be truthful: return value or honest unsupported."""
        res = self.ctrl.get_keyboard_brightness()
        # Even if not supported by hardware, method must return gracefully without crashing
        self.assertIsInstance(res, SystemActionResult)
        self.assertEqual(res.action, "get_keyboard_brightness")

    def test_get_system_status_unified(self):
        """Unified system status aggregator should combine all subsystems."""
        res = self.ctrl.get_system_status()
        self.assertTrue(res.success, f"get_system_status failed: {res.details}")
        ev = res.evidence
        self.assertIn("volume", ev)
        self.assertIn("brightness", ev)
        self.assertIn("night_light", ev)
        self.assertIn("theme", ev)
        self.assertIn("battery", ev)
        self.assertIn("audio_devices", ev)
        self.assertIn("microphone", ev)
        self.assertIn("display", ev)

    def test_get_bluetooth_status_read_only(self):
        """Querying bluetooth status should return adapter presence and valid state."""
        res = self.ctrl.get_bluetooth_status()
        self.assertIsInstance(res, SystemActionResult)
        self.assertEqual(res.action, "get_bluetooth_status")
        self.assertIn("adapter_present", res.evidence)

    def test_get_bluetooth_devices_read_only(self):
        """Querying paired bluetooth devices should return devices list."""
        res = self.ctrl.get_bluetooth_devices()
        self.assertIsInstance(res, SystemActionResult)
        self.assertEqual(res.action, "get_bluetooth_devices")
        self.assertTrue(res.success)
        devices = res.evidence.get("devices", [])
        self.assertIsInstance(devices, list)
        for d in devices:
            self.assertIn("name", d)
            self.assertIn("mac", d)
            self.assertIn("connected", d)

    def test_get_brightness_internal_panel_identification(self):
        """Display brightness query should identify internal panel vs external panel."""
        res = self.ctrl.get_brightness()
        self.assertIsInstance(res, SystemActionResult)
        if res.success:
            self.assertIn("brightness", res.evidence)
            self.assertIn("display_type", res.evidence)
            self.assertIn("is_internal", res.evidence)


# =====================================================================
# 3. SAFE MODIFICATION TESTS (RECORD -> CHANGE -> RESTORE -> VERIFY)
# =====================================================================

class TestSystemControlSafeModifications(unittest.TestCase):
    """
    Tests settings modifications with STRICT non-destructive restoration.
    Pattern:
      1. Record original value
      2. Apply test modification
      3. Verify modification took effect
      4. Restore original value in finally block
      5. Verify original value restored
    """

    def setUp(self):
        self.ctrl = get_system_controller()

    def test_volume_modification_and_restoration(self):
        """Test setting volume, verifying change, and restoring original volume."""
        orig_ev = self.ctrl.get_volume().evidence
        orig_vol = orig_ev.get("volume", 0)
        orig_muted = orig_ev.get("muted", False)

        # Target: small safe difference
        target_vol = 15 if orig_vol != 15 else 20

        try:
            res_set = self.ctrl.set_volume(target_vol)
            self.assertTrue(res_set.success, f"Failed to set volume to {target_vol}: {res_set.details}")
            new_vol = self.ctrl.get_volume().evidence.get("volume")
            self.assertAlmostEqual(new_vol, target_vol, delta=2)
        finally:
            self.ctrl.set_volume(orig_vol)
            if orig_muted:
                self.ctrl.mute_volume()
            else:
                self.ctrl.unmute_volume()
            restored_ev = self.ctrl.get_volume().evidence
            self.assertAlmostEqual(restored_ev.get("volume", 0), orig_vol, delta=2)
            self.assertEqual(restored_ev.get("muted"), orig_muted)

    def test_volume_mute_unmute_and_restoration(self):
        """Test toggling mute, verifying change, and restoring original mute state."""
        orig_ev = self.ctrl.get_volume().evidence
        orig_muted = orig_ev.get("muted", False)

        try:
            if orig_muted:
                r1 = self.ctrl.unmute_volume()
                self.assertTrue(r1.success)
                self.assertFalse(self.ctrl.get_volume().evidence.get("muted"))
            else:
                r1 = self.ctrl.mute_volume()
                self.assertTrue(r1.success)
                self.assertTrue(self.ctrl.get_volume().evidence.get("muted"))
        finally:
            if orig_muted:
                self.ctrl.mute_volume()
            else:
                self.ctrl.unmute_volume()
            restored_muted = self.ctrl.get_volume().evidence.get("muted")
            self.assertEqual(restored_muted, orig_muted)

    def test_brightness_modification_and_restoration(self):
        """Test setting brightness, verifying change, and restoring original brightness."""
        orig_ev = self.ctrl.get_brightness().evidence
        orig_bright = orig_ev.get("brightness", 70)

        target_bright = 60 if orig_bright >= 50 else 70

        try:
            res_set = self.ctrl.set_brightness(target_bright)
            self.assertTrue(res_set.success, f"Failed to set brightness to {target_bright}: {res_set.details}")
            new_bright = self.ctrl.get_brightness().evidence.get("brightness")
            self.assertAlmostEqual(new_bright, target_bright, delta=2)
        finally:
            self.ctrl.set_brightness(orig_bright)
            restored_bright = self.ctrl.get_brightness().evidence.get("brightness")
            self.assertAlmostEqual(restored_bright, orig_bright, delta=2)

    def test_night_light_toggle_and_restoration(self):
        """Test toggling Night Light, verifying change, and restoring original state."""
        orig_enabled = self.ctrl.get_night_light_status().evidence.get("enabled", False)

        try:
            res_toggle = self.ctrl.set_night_light(not orig_enabled)
            self.assertTrue(res_toggle.success, f"Failed to toggle Night Light: {res_toggle.details}")
            new_state = self.ctrl.get_night_light_status().evidence.get("enabled")
            self.assertEqual(new_state, not orig_enabled)
        finally:
            self.ctrl.set_night_light(orig_enabled)
            restored_state = self.ctrl.get_night_light_status().evidence.get("enabled")
            self.assertEqual(restored_state, orig_enabled)

    def test_dark_mode_toggle_and_restoration(self):
        """Test toggling Dark Mode, verifying change, and restoring original theme."""
        orig_dark = self.ctrl.get_dark_mode_status().evidence.get("dark_mode", True)

        try:
            res_toggle = self.ctrl.set_dark_mode(not orig_dark)
            self.assertTrue(res_toggle.success, f"Failed to toggle dark mode: {res_toggle.details}")
            new_dark = self.ctrl.get_dark_mode_status().evidence.get("dark_mode")
            self.assertEqual(new_dark, not orig_dark)
        finally:
            self.ctrl.set_dark_mode(orig_dark)
            restored_dark = self.ctrl.get_dark_mode_status().evidence.get("dark_mode")
            self.assertEqual(restored_dark, orig_dark)

    def test_dark_mode_all_transitions(self):
        """
        Validates all transitions:
        - Dark -> Light (modifies registry, broadcasts refresh, verifies, reports Done)
        - Light -> Dark (modifies registry, broadcasts refresh, verifies, reports Done)
        - Dark -> Dark (already in dark mode, does NOT report Done, reports already in mode)
        - Light -> Light (already in light mode, does NOT report Done, reports already in mode)
        Restores the original theme state after testing.
        """
        orig_dark = self.ctrl.get_dark_mode_status().evidence.get("dark_mode", True)

        try:
            # 1. Establish Dark mode
            self.ctrl.set_dark_mode(True)
            self.assertTrue(self.ctrl.get_dark_mode_status().evidence.get("dark_mode"))

            # Test Dark -> Light
            r_d_to_l = self.ctrl.set_dark_mode(False)
            self.assertTrue(r_d_to_l.success)
            self.assertTrue(r_d_to_l.verified)
            self.assertTrue(r_d_to_l.evidence.get("changed"))
            self.assertIn("Done", r_d_to_l.details)
            self.assertIn("Light", r_d_to_l.details)
            status_l = self.ctrl.get_dark_mode_status()
            self.assertFalse(status_l.evidence.get("dark_mode"))
            self.assertEqual(status_l.evidence.get("apps_light_val"), 1)
            self.assertEqual(status_l.evidence.get("system_light_val"), 1)

            # Test Light -> Light (No-op / idempotency)
            r_l_to_l = self.ctrl.set_dark_mode(False)
            self.assertTrue(r_l_to_l.success)
            self.assertFalse(r_l_to_l.evidence.get("changed"))
            self.assertTrue(r_l_to_l.evidence.get("already_set"))
            self.assertNotIn("Done", r_l_to_l.details)
            self.assertIn("already in Light mode", r_l_to_l.details)

            # Test Light -> Dark
            r_l_to_d = self.ctrl.set_dark_mode(True)
            self.assertTrue(r_l_to_d.success)
            self.assertTrue(r_l_to_d.verified)
            self.assertTrue(r_l_to_d.evidence.get("changed"))
            self.assertIn("Done", r_l_to_d.details)
            self.assertIn("Dark", r_l_to_d.details)
            status_d = self.ctrl.get_dark_mode_status()
            self.assertTrue(status_d.evidence.get("dark_mode"))
            self.assertEqual(status_d.evidence.get("apps_light_val"), 0)
            self.assertEqual(status_d.evidence.get("system_light_val"), 0)

            # Test Dark -> Dark (No-op / idempotency)
            r_d_to_d = self.ctrl.set_dark_mode(True)
            self.assertTrue(r_d_to_d.success)
            self.assertFalse(r_d_to_d.evidence.get("changed"))
            self.assertTrue(r_d_to_d.evidence.get("already_set"))
            self.assertNotIn("Done", r_d_to_d.details)
            self.assertIn("already in Dark mode", r_d_to_d.details)

        finally:
            self.ctrl.set_dark_mode(orig_dark)
            restored = self.ctrl.get_dark_mode_status().evidence.get("dark_mode")
            self.assertEqual(restored, orig_dark)

    def test_microphone_mute_and_restoration(self):
        """Test toggling microphone mute, verifying change, and restoring original state."""
        orig_ev = self.ctrl.get_microphone_status().evidence
        orig_muted = orig_ev.get("muted", True)

        try:
            if orig_muted:
                r1 = self.ctrl.unmute_microphone()
            else:
                r1 = self.ctrl.mute_microphone()
            self.assertTrue(r1.success, f"Failed to toggle mic mute: {r1.details}")
            new_muted = self.ctrl.get_microphone_status().evidence.get("muted")
            self.assertEqual(new_muted, not orig_muted)
        finally:
            if orig_muted:
                self.ctrl.mute_microphone()
            else:
                self.ctrl.unmute_microphone()
            restored_muted = self.ctrl.get_microphone_status().evidence.get("muted")
            self.assertEqual(restored_muted, orig_muted)

    def test_brightness_modification_and_restoration(self):
        """Test changing display brightness, verifying change, and restoring original brightness."""
        b_res = self.ctrl.get_brightness()
        if not b_res.success:
            self.skipTest("Hardware display brightness not available on this machine")
        orig_b = b_res.evidence.get("brightness", 80)
        target_b = orig_b - 5 if orig_b >= 50 else orig_b + 5
        try:
            set_res = self.ctrl.set_brightness(target_b)
            self.assertTrue(set_res.success)
            self.assertTrue(set_res.verified)
            actual_b = set_res.evidence.get("actual")
            self.assertIsNotNone(actual_b)
            self.assertTrue(abs(actual_b - target_b) <= 2)
        finally:
            self.ctrl.set_brightness(orig_b)
            restored_b = self.ctrl.get_brightness().evidence.get("brightness")
            self.assertTrue(abs(restored_b - orig_b) <= 2)

    def test_night_light_modification_and_restoration(self):
        """Test setting night light, verifying change, and restoring original night light state."""
        nl_res = self.ctrl.get_night_light_status()
        self.assertTrue(nl_res.success)
        orig_enabled = nl_res.evidence.get("enabled", False)
        target_enabled = not orig_enabled
        try:
            set_res = self.ctrl.set_night_light(target_enabled)
            self.assertTrue(set_res.success)
            self.assertTrue(set_res.verified)
            actual_enabled = set_res.evidence.get("enabled")
            self.assertEqual(actual_enabled, target_enabled)
        finally:
            self.ctrl.set_night_light(orig_enabled)
            restored_st = self.ctrl.get_night_light_status()
            self.assertEqual(restored_st.evidence.get("enabled"), orig_enabled)

    def test_bluetooth_radio_toggle_and_restoration(self):
        """Test toggling Bluetooth radio, verifying state, and restoring original status."""
        bt_res = self.ctrl.get_bluetooth_status()
        if not bt_res.success or not bt_res.evidence.get("adapter_present"):
            self.skipTest("Bluetooth adapter not available on this machine")
        orig_enabled = bt_res.evidence.get("enabled", True)
        try:
            if orig_enabled:
                off_res = self.ctrl.disable_bluetooth()
                self.assertTrue(off_res.success)
                self.assertTrue(off_res.verified)
                self.assertFalse(off_res.evidence.get("enabled"))

                on_res = self.ctrl.enable_bluetooth()
                self.assertTrue(on_res.success)
                self.assertTrue(on_res.verified)
                self.assertTrue(on_res.evidence.get("enabled"))
            else:
                on_res = self.ctrl.enable_bluetooth()
                self.assertTrue(on_res.success)
                self.assertTrue(on_res.verified)
                self.assertTrue(on_res.evidence.get("enabled"))
        finally:
            if orig_enabled:
                self.ctrl.enable_bluetooth()
            else:
                self.ctrl.disable_bluetooth()
            restored_st = self.ctrl.get_bluetooth_status()
            self.assertEqual(restored_st.evidence.get("enabled"), orig_enabled)


# =====================================================================
# 4. TOOLREGISTRY INTEGRATION FOR ALL 40 TOOLS
# =====================================================================

class TestSystemControlToolRegistry(unittest.TestCase):
    """Validates registration, offline capability, and callable handlers of all 40 tools."""

    ALL_40_SYSTEM_TOOLS = [
        "set_volume",
        "change_volume",
        "get_volume",
        "mute_volume",
        "unmute_volume",
        "toggle_mute",
        "set_brightness",
        "change_brightness",
        "get_brightness",
        "set_night_light",
        "toggle_night_light",
        "get_night_light_status",
        "set_night_light_strength",
        "set_dark_mode",
        "toggle_dark_mode",
        "get_dark_mode_status",
        "get_battery_status",
        "set_power_mode",
        "get_audio_devices",
        "get_default_audio_device",
        "set_default_audio_device",
        "get_microphone_status",
        "set_microphone_volume",
        "change_microphone_volume",
        "mute_microphone",
        "unmute_microphone",
        "toggle_microphone_mute",
        "get_display_info",
        "set_resolution",
        "set_refresh_rate",
        "get_keyboard_brightness",
        "set_keyboard_brightness",
        "get_bluetooth_status",
        "enable_bluetooth",
        "disable_bluetooth",
        "get_bluetooth_devices",
        "connect_bluetooth_device",
        "disconnect_bluetooth_device",
        "open_bluetooth_settings",
        "get_system_status",
    ]

    def setUp(self):
        self.reg = get_tool_registry()

    def test_all_40_tools_registered(self):
        """Every one of the 40 system control tools must be registered in ToolRegistry."""
        for tname in self.ALL_40_SYSTEM_TOOLS:
            tool_def = self.reg.get(tname)
            self.assertIsNotNone(tool_def, f"Tool '{tname}' is not registered in ToolRegistry.")
            self.assertTrue(callable(tool_def.handler), f"Tool '{tname}' handler is not callable.")
            self.assertTrue(tool_def.is_offline_capable, f"Tool '{tname}' must be offline capable.")

    def test_direct_handler_execution(self):
        """Read-only tools should execute cleanly when invoked directly via ToolRegistry."""
        for tname in ["get_volume", "get_brightness", "get_dark_mode_status", "get_system_status", "get_bluetooth_status", "get_bluetooth_devices"]:
            tool_def = self.reg.get(tname)
            # Execute directly through handler
            res_str = tool_def.handler({}, None)
            self.assertIsNotNone(res_str)
            # Also execute through validate_and_execute
            success, out_json = self.reg.validate_and_execute(tname, {})
            self.assertTrue(success, f"ToolRegistry execution for '{tname}' failed: {out_json}")
            self.assertIn('"success": true', out_json)


# =====================================================================
# 5. INTENT CLASSIFIER INTEGRATION
# =====================================================================

class TestSystemControlIntentClassifier(unittest.TestCase):
    """Validates natural language intent routing for simple and multi-step commands."""

    def test_single_command_intents(self):
        """Single-step system control commands must route to SIMPLE direct tools."""
        test_cases = [
            ("volume to 40", "set_volume"),
            ("mute the volume", "mute_volume"),
            ("unmute the sound", "unmute_volume"),
            ("brightness to 80%", "set_brightness"),
            ("Set brightness to 70%", "set_brightness"),
            ("Increase brightness", "change_brightness"),
            ("Decrease brightness", "change_brightness"),
            ("What is my brightness?", "get_brightness"),
            ("turn on night light", "set_night_light"),
            ("Turn on Night Light", "set_night_light"),
            ("turn off night light", "set_night_light"),
            ("Turn off Night Light", "set_night_light"),
            ("Is Night Light on?", "get_night_light_status"),
            ("Toggle Night Light", "toggle_night_light"),
            ("Set night light strength to 50%", "set_night_light_strength"),
            ("enable dark mode", "set_dark_mode"),
            ("what is my battery level", "get_battery_status"),
            ("mute the microphone", "mute_microphone"),
            ("give me the system status", "get_system_status"),
            ("Is bluetooth on?", "get_bluetooth_status"),
            ("Turn on bluetooth", "enable_bluetooth"),
            ("Turn off bluetooth", "disable_bluetooth"),
            ("List paired bluetooth devices", "get_bluetooth_devices"),
            ("Connect to Pixel buds", "connect_bluetooth_device"),
            ("Disconnect Pixel buds", "disconnect_bluetooth_device"),
            ("Open bluetooth settings", "open_bluetooth_settings"),
        ]
        for query, expected_tool in test_cases:
            intent = IntentClassifier.classify(query)
            self.assertEqual(
                intent.complexity,
                TaskComplexity.SIMPLE,
                f"Query '{query}' should be SIMPLE complexity."
            )
            self.assertEqual(
                intent.direct_tool,
                expected_tool,
                f"Query '{query}' expected direct_tool='{expected_tool}', got '{intent.direct_tool}'."
            )

    def test_dark_mode_intent_queries(self):
        """Validates intent classification and argument extraction for dark/light mode commands."""
        test_cases = [
            ("Switch to light mode.", "set_dark_mode", {"enabled": False}),
            ("Switch to dark mode.", "set_dark_mode", {"enabled": True}),
            ("Turn dark mode on.", "set_dark_mode", {"enabled": True}),
            ("Turn dark mode off.", "set_dark_mode", {"enabled": False}),
            ("What's my current theme?", "get_dark_mode_status", {}),
            ("Switch to light mode", "set_dark_mode", {"enabled": False}),
            ("Switch to dark mode", "set_dark_mode", {"enabled": True}),
            ("Turn dark mode on", "set_dark_mode", {"enabled": True}),
            ("Turn dark mode off", "set_dark_mode", {"enabled": False}),
            ("what theme is windows using?", "get_dark_mode_status", {}),
            ("toggle dark mode", "toggle_dark_mode", {}),
        ]
        for query, expected_tool, expected_args in test_cases:
            intent = IntentClassifier.classify(query)
            self.assertEqual(
                intent.complexity,
                TaskComplexity.SIMPLE,
                f"Query '{query}' should be SIMPLE complexity."
            )
            self.assertEqual(
                intent.direct_tool,
                expected_tool,
                f"Query '{query}' expected direct_tool='{expected_tool}', got '{intent.direct_tool}'."
            )
            self.assertEqual(
                intent.direct_args,
                expected_args,
                f"Query '{query}' expected direct_args={expected_args}, got {intent.direct_args}."
            )

    def test_bluetooth_intent_queries(self):
        """Validates intent classification and argument extraction for Bluetooth commands."""
        test_cases = [
            ("Connect to Pixel buds", "connect_bluetooth_device", "pixel buds"),
            ("connect to my headphones", "connect_bluetooth_device", "headphones"),
            ("Disconnect Pixel buds", "disconnect_bluetooth_device", "pixel buds"),
            ("disconnect from my headphones", "disconnect_bluetooth_device", "headphones"),
            ("turn on bluetooth", "enable_bluetooth", None),
            ("turn off bluetooth", "disable_bluetooth", None),
            ("is bluetooth on?", "get_bluetooth_status", None),
            ("list paired bluetooth devices", "get_bluetooth_devices", None),
            ("open bluetooth settings", "open_bluetooth_settings", None),
        ]
        for query, expected_tool, expected_dev in test_cases:
            intent = IntentClassifier.classify(query)
            self.assertEqual(
                intent.complexity,
                TaskComplexity.SIMPLE,
                f"Query '{query}' should be SIMPLE complexity."
            )
            self.assertEqual(
                intent.direct_tool,
                expected_tool,
                f"Query '{query}' expected direct_tool='{expected_tool}', got '{intent.direct_tool}'."
            )
            if expected_dev:
                dev = intent.direct_args.get("device_name", "")
                self.assertEqual(dev.lower(), expected_dev.lower())

    def test_multi_step_command_intent(self):
        """Multi-step system commands must route to COMPLEX system_control_pipeline."""
        complex_queries = [
            "Set brightness to 50% and volume to 30%",
            "Turn on night light and set dark mode",
            "Mute microphone, enable night light, and set volume to 20",
            "Turn on bluetooth and set brightness to 70%",
        ]
        for query in complex_queries:
            intent = IntentClassifier.classify(query)
            self.assertEqual(
                intent.complexity,
                TaskComplexity.COMPLEX,
                f"Multi-step query '{query}' should be classified as COMPLEX."
            )
            self.assertEqual(
                intent.category,
                "system_control_pipeline",
                f"Multi-step query '{query}' should route to 'system_control_pipeline'."
            )


# =====================================================================
# 6. TASK PLANNER & ORCHESTRATOR PIPELINE
# =====================================================================

class TestSystemControlPlannerAndOrchestrator(unittest.TestCase):
    """Validates TaskPlanner decomposition and Orchestrator execution of system tasks."""

    def setUp(self):
        self.ctrl = get_system_controller()
        self.orchestrator = ComplexTaskOrchestrator()

    def test_task_planner_step_generation(self):
        """TaskPlanner should generate sequential PlanSteps for a multi-step command."""
        goal = "Turn on night light, set brightness to 50%, and set volume to 30%"
        plan = TaskPlanner.plan_system_control_task(goal=goal, requirements={})

        self.assertEqual(plan.category, "system_control_pipeline")
        tools_in_plan = [s.tool for s in plan.steps]

        self.assertIn("set_night_light", tools_in_plan)
        self.assertIn("set_brightness", tools_in_plan)
        self.assertIn("set_volume", tools_in_plan)
        self.assertIn("get_system_status", tools_in_plan)

        # Check parameter extraction
        for s in plan.steps:
            if s.tool == "set_brightness":
                self.assertEqual(s.parameters.get("percentage"), 50)
            elif s.tool == "set_volume":
                self.assertEqual(s.parameters.get("percentage"), 30)
            elif s.tool == "set_night_light":
                self.assertTrue(s.parameters.get("enabled"))

    def test_task_planner_bluetooth_pipeline(self):
        """TaskPlanner should generate steps for pipeline containing Bluetooth."""
        goal = "Turn on bluetooth and set brightness to 80%"
        plan = TaskPlanner.plan_system_control_task(goal=goal, requirements={})
        tools_in_plan = [s.tool for s in plan.steps]
        self.assertIn("enable_bluetooth", tools_in_plan)
        self.assertIn("set_brightness", tools_in_plan)
        self.assertIn("get_system_status", tools_in_plan)

    def test_orchestrator_multi_step_execution_and_offline(self):
        """
        Orchestrator should execute a multi-step pipeline with verification and restoration.
        Also validates offline execution with allow_network=False.
        """
        # 1. Record original state
        orig_vol_ev = self.ctrl.get_volume().evidence
        orig_vol = orig_vol_ev.get("volume", 0)
        orig_muted = orig_vol_ev.get("muted", False)
        orig_bright = self.ctrl.get_brightness().evidence.get("brightness", 70)

        try:
            # 2. Run multi-step pipeline offline
            request = f"Set brightness to {orig_bright}% and volume to {orig_vol}%"
            res = self.orchestrator.run_task(request, allow_network=False)

            self.assertTrue(res.get("is_complex"), "Expected complex task result.")
            self.assertTrue(res.get("success"), f"Pipeline execution failed: {res.get('error')}")
            self.assertIn("Done, sir!", res.get("message", ""))
            self.assertTrue(res.get("verification", {}).get("passed", False))
        finally:
            # 3. Guaranteed state restoration
            self.ctrl.set_volume(orig_vol)
            if orig_muted:
                self.ctrl.mute_volume()
            else:
                self.ctrl.unmute_volume()
            self.ctrl.set_brightness(orig_bright)


if __name__ == "__main__":
    unittest.main()
