"""
tests/test_coding_integration.py — Integration & Acceptance Test Suite for Phase 9
"""

import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

from agent.intent_classifier import IntentClassifier, TaskComplexity
from agent.task_orchestrator import ComplexTaskOrchestrator, get_task_orchestrator
from agent.task_planner import TaskPlanner
from agent.verifier import CodingVerifier, VerificationResult
from core.tools import ToolRegistry, get_tool_registry
from memory.memory_manager import get_coding_preference, save_coding_preference
from specialists.coding_engine import (
    CodingActionResult,
    CodingManager,
    CollegeLabGenerator,
    ToolchainDetector,
    get_coding_manager,
)


class TestCodingIntegration(unittest.TestCase):

    def setUp(self):
        self.temp_dir = tempfile.mkdtemp(prefix="jarvis_coding_int_")
        self.mgr = CodingManager(default_workspace=Path(self.temp_dir))

    def tearDown(self):
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    # 1. ToolRegistry Integration
    def test_tool_registry_registration(self):
        reg = get_tool_registry()
        required_tools = [
            "create_code_project",
            "create_code_file",
            "edit_code_file",
            "read_code_file",
            "search_code",
            "explain_code",
            "analyze_code",
            "compile_code",
            "run_code",
            "test_code",
            "debug_code",
            "format_code",
            "open_project_in_vscode",
            "open_file_in_vscode",
        ]
        for tname in required_tools:
            tool_def = reg.get(tname)
            self.assertIsNotNone(tool_def, f"Tool '{tname}' must be registered in ToolRegistry.")
            self.assertTrue(tool_def.is_offline_capable, f"Tool '{tname}' must be offline capable.")
            self.assertIsNotNone(tool_def.handler, f"Tool '{tname}' must have a callable handler.")

    # 2. Intent Classifier Integration
    def test_intent_classification(self):
        # Multi-step pipeline
        res1 = IntentClassifier.classify("Create a C program that finds the largest of three numbers, compile it, run it with several inputs, and open it in vs code.")
        self.assertEqual(res1.complexity, TaskComplexity.COMPLEX)
        self.assertEqual(res1.category, "coding_pipeline")
        self.assertTrue(res1.detected_requirements.get("needs_compile"))
        self.assertTrue(res1.detected_requirements.get("needs_vscode"))

        # Standalone creation
        res2 = IntentClassifier.classify("Create an Arduino sketch that reads an HC-SR04 ultrasonic sensor and turns on an LED when distance is below 20 cm.")
        self.assertEqual(res2.complexity, TaskComplexity.COMPLEX)
        self.assertEqual(res2.category, "coding_create")
        self.assertEqual(res2.detected_requirements.get("language"), "arduino")

        # Direct simple commands
        res3 = IntentClassifier.classify("open my lab project in vs code")
        self.assertEqual(res3.complexity, TaskComplexity.SIMPLE)
        self.assertEqual(res3.direct_tool, "open_project_in_vscode")

        res4 = IntentClassifier.classify("explain this code for my lab viva")
        self.assertEqual(res4.complexity, TaskComplexity.SIMPLE)
        self.assertEqual(res4.direct_tool, "explain_code")

    # 3. TaskPlanner Integration
    def test_task_planner_coding(self):
        requirements = {
            "language": "python",
            "topic": "factorial",
            "needs_test": True,
            "needs_explain": True,
        }
        plan = TaskPlanner.plan_coding_task(
            goal="Create a Python program that calculates factorial and test it",
            requirements=requirements,
            use_online=False
        )
        self.assertEqual(plan.category, "coding_pipeline")
        tools_in_plan = [s.tool for s in plan.steps]
        self.assertIn("create_code_file", tools_in_plan)
        self.assertIn("analyze_code", tools_in_plan)
        self.assertIn("test_code", tools_in_plan)
        self.assertIn("explain_code", tools_in_plan)
        self.assertIn("verify_code", tools_in_plan)

    # 4. CodingVerifier Integration
    def test_coding_verifier(self):
        c_file = Path(self.temp_dir) / "test_prog.c"
        c_file.write_text("#include <stdio.h>\nint main(void) {\n    printf(\"Hello World\\n\");\n    return 0;\n}\n", encoding="utf-8")

        # Verify code file
        v_res = CodingVerifier.verify_code_file(str(c_file), min_lines=3, expected_keywords=["printf", "main"])
        self.assertTrue(v_res.passed)
        self.assertTrue(v_res.checks["syntax_valid"])
        self.assertEqual(v_res.score, 1.0)

        # Verify test cases
        t_res = CodingVerifier.verify_tests({"total": 4, "passed": 4, "failed": 0})
        self.assertTrue(t_res.passed)
        self.assertEqual(t_res.score, 1.0)

        # Verify failure
        t_fail = CodingVerifier.verify_tests({"total": 4, "passed": 2, "failed": 2})
        self.assertFalse(t_fail.passed)

    # 5. Developer Preference Memory Integration
    def test_memory_preferences(self):
        save_res = save_coding_preference("preferred_language", "C++")
        self.assertIn("Remembered", save_res)
        pref = get_coding_preference("preferred_language")
        self.assertEqual(pref, "C++")

        # Source code rejection from long-term memory
        bad_res = save_coding_preference("my_code", "#include <stdio.h>\nint main() { return 0; }")
        self.assertIn("Rejected", bad_res)

    # =================================================================
    # REAL-WORLD ACCEPTANCE TESTS (Section 26)
    # =================================================================

    # Acceptance Test 1: C largest of three numbers + VS Code
    def test_acceptance_1_c_largest_and_vscode(self):
        # 1. Generate code
        code = CollegeLabGenerator.generate_c("largest of three numbers")
        f_res = self.mgr.create_file("largest_three.c", code)
        self.assertTrue(f_res.success)
        self.assertTrue(Path(f_res.target).exists())

        # 2. Compile (if GCC available) or verify truthful message
        comp_res = self.mgr.compile_code(f_res.target)
        toolchain = ToolchainDetector.detect_c_compiler()
        if toolchain["available"]:
            self.assertTrue(comp_res.success)
            # Run with several inputs
            t_res = self.mgr.test_code(comp_res.evidence["binary_path"], [
                {"input": "10 20 5", "expected": "20"},
                {"input": "100 50 25", "expected": "100"},
            ])
            self.assertTrue(t_res.success)
        else:
            self.assertFalse(comp_res.success)
            self.assertIn("Compiler not detected", comp_res.message)

        # 3. Open in VS Code
        vsc_res = self.mgr.open_file_in_vscode(f_res.target)
        self.assertTrue(vsc_res.success)
        self.assertIn("Visual Studio Code", vsc_res.message)

        # 4. Verification
        v_res = CodingVerifier.verify_code_file(f_res.target, min_lines=10, expected_keywords=["find_largest", "printf"])
        self.assertTrue(v_res.passed)

    # Acceptance Test 2: Python factorial + multiple inputs + viva explanation
    def test_acceptance_2_python_factorial(self):
        # 1. Generate code
        code = CollegeLabGenerator.generate_python("factorial")
        f_res = self.mgr.create_file("factorial_lab.py", code)
        self.assertTrue(f_res.success)

        # 2. Test with inputs 0, 1, 5, 10
        test_script = """
import sys
from factorial_lab import factorial_iterative
for line in sys.stdin:
    line = line.strip()
    if line:
        print(factorial_iterative(int(line)))
"""
        runner_res = self.mgr.create_file("test_runner.py", test_script)
        test_res = self.mgr.test_code(runner_res.target, [
            {"input": "0", "expected": "1"},
            {"input": "1", "expected": "1"},
            {"input": "5", "expected": "120"},
            {"input": "10", "expected": "3628800"},
        ])
        self.assertTrue(test_res.success)
        self.assertEqual(test_res.evidence["passed"], 4)

        # 3. Explain program for viva
        exp_res = self.mgr.explain_code(f_res.target, level="beginner_viva")
        self.assertTrue(exp_res.success)
        exp_text = exp_res.evidence["explanation"]
        self.assertIn("Factorial", exp_text)
        self.assertIn("Viva Questions", exp_text)
        self.assertIn("Time & Space Complexity", exp_text)

    # Acceptance Test 3: Arduino ultrasonic sensor HC-SR04 + LED below 20 cm
    def test_acceptance_3_arduino_ultrasonic_led(self):
        ino_code = CollegeLabGenerator.generate_arduino("reads an HC-SR04 ultrasonic sensor and turns on an LED when distance is below 20 cm")
        f_res = self.mgr.create_file("ultrasonic_alert.ino", ino_code)
        self.assertTrue(f_res.success)
        target_p = Path(f_res.target)
        self.assertTrue(target_p.exists())

        # Inspect required pin definitions & logic
        content = target_p.read_text()
        self.assertIn("TRIG_PIN", content)
        self.assertIn("ECHO_PIN", content)
        self.assertIn("LED_PIN", content)
        self.assertIn("20.0", content)
        self.assertIn("pulseIn", content)

        # Truthful check: Hardware execution is NOT faked
        run_res = self.mgr.run_code(f_res.target)
        self.assertFalse(run_res.success)
        self.assertIn("hardware", run_res.message.lower())

    # Acceptance Test 4: Deliberate syntax error fix loop
    def test_acceptance_4_syntax_error_fix_loop(self):
        # Create deliberate syntax error in Python
        broken_code = "def add_numbers(a, b)\n    return a + b\n"
        f_res = self.mgr.create_file("math_ops.py", broken_code)
        
        # Verify it has error initially
        comp_res = self.mgr.compile_code(f_res.target)
        self.assertFalse(comp_res.success)

        # Debug loop
        debug_res = self.mgr.debug_code(f_res.target, max_attempts=3)
        self.assertTrue(debug_res.success)
        self.assertIn("def add_numbers(a, b):", Path(f_res.target).read_text())

    # Acceptance Test 5: Multi-file C project inspection and targeted modification
    def test_acceptance_5_multifile_inspection_and_edit(self):
        # Create project
        proj_res = self.mgr.create_project("dsp_filters", language="c")
        self.assertTrue(proj_res.success)

        # Inspect project structure
        insp_res = self.mgr.inspect_project(proj_res.target)
        self.assertTrue(insp_res.success)
        self.assertIn("src/main.c", insp_res.evidence["source_files"])

        # Determine appropriate file to edit (src/main.c) without creating redundant file
        target_main = Path(proj_res.target) / "src" / "main.c"
        self.assertTrue(target_main.exists())

        # Add function to calculate average
        avg_func = "\n// Added by JARVIS\nfloat calculate_average(float arr[], int n) {\n    float s = 0;\n    for(int i=0; i<n; i++) s += arr[i];\n    return s / n;\n}\n"
        ins_res = self.mgr.insert_code(target_main, avg_func, line_number=10)
        self.assertTrue(ins_res.success)

        # Verify change in file
        self.assertIn("calculate_average", target_main.read_text())


if __name__ == "__main__":
    unittest.main()
