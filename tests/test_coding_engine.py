"""
tests/test_coding_engine.py — Comprehensive Unit Test Suite for Phase 9 Coding Specialist
"""

import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

from specialists.coding_engine import (
    CodingActionResult,
    CodingManager,
    CodingSafetyGuard,
    CollegeLabGenerator,
    ToolchainDetector,
    get_coding_manager,
)


class TestCodingEngine(unittest.TestCase):

    def setUp(self):
        self.temp_dir = tempfile.mkdtemp(prefix="jarvis_coding_test_")
        self.mgr = CodingManager(default_workspace=Path(self.temp_dir))

    def tearDown(self):
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    # 1. Create Python file
    def test_create_python_file(self):
        code = CollegeLabGenerator.generate_python("factorial")
        res = self.mgr.create_file("factorial.py", code)
        self.assertTrue(res.success)
        self.assertTrue(Path(res.target).exists())
        self.assertIn("factorial_iterative", code)
        self.assertGreater(res.evidence.get("lines", 0), 10)

    # 2. Create C file
    def test_create_c_file(self):
        code = CollegeLabGenerator.generate_c("largest of three numbers")
        res = self.mgr.create_file("largest.c", code)
        self.assertTrue(res.success)
        self.assertTrue(Path(res.target).exists())
        self.assertIn("#include <stdio.h>", code)
        self.assertIn("find_largest", code)

    # 3. Read source
    def test_read_source(self):
        content = "line1\nline2\nline3\nline4\nline5\n"
        f_res = self.mgr.create_file("test_read.txt", content)
        read_res = self.mgr.read_file(f_res.target, start_line=2, end_line=4)
        self.assertTrue(read_res.success)
        lines = read_res.evidence["content"].splitlines()
        self.assertEqual(lines, ["line2", "line3", "line4"])

    # 4. Edit source (safe non-overwrite default)
    def test_edit_source_safe(self):
        f_res = self.mgr.create_file("sample.c", "int main() { return 0; }\n")
        edit_res = self.mgr.edit_file(f_res.target, "int main() { return 1; }\n", overwrite=False)
        self.assertTrue(edit_res.success)
        # Should have created sample_updated.c without overwriting sample.c
        self.assertTrue(Path(f_res.target).exists())
        updated_p = Path(edit_res.target)
        self.assertIn("_updated", updated_p.name)
        self.assertIn("return 1;", updated_p.read_text())

    # 5. Edit source (overwrite with .bak)
    def test_edit_source_overwrite(self):
        f_res = self.mgr.create_file("sample_ow.c", "int a = 10;\n")
        edit_res = self.mgr.edit_file(f_res.target, "int a = 20;\n", overwrite=True)
        self.assertTrue(edit_res.success)
        self.assertIn("int a = 20;", Path(f_res.target).read_text())
        bak_file = Path(f"{f_res.target}.bak")
        self.assertTrue(bak_file.exists())
        self.assertIn("int a = 10;", bak_file.read_text())

    # 6. Replace and insert code
    def test_replace_and_insert_code(self):
        f_res = self.mgr.create_file("prog.c", "int a = 5;\nint b = 10;\n")
        rep_res = self.mgr.replace_code(f_res.target, "int a = 5;", "int a = 50;")
        self.assertTrue(rep_res.success)
        self.assertIn("int a = 50;", Path(f_res.target).read_text())

        ins_res = self.mgr.insert_code(f_res.target, "int c = 100;\n", line_number=2)
        self.assertTrue(ins_res.success)
        text = Path(f_res.target).read_text()
        self.assertIn("int c = 100;", text)

    # 7. Search source
    def test_search_source(self):
        self.mgr.create_file("module_a.c", "void function_alpha() {}\n")
        self.mgr.create_file("module_b.c", "void function_beta() {}\n")
        s_res = self.mgr.search_code(self.temp_dir, "function_alpha")
        self.assertTrue(s_res.success)
        self.assertEqual(s_res.evidence["match_count"], 1)

    # 8. Run Python code
    def test_run_python(self):
        py_code = "print('HELLO_FROM_JARVIS_PYTHON')\n"
        f_res = self.mgr.create_file("hello.py", py_code)
        run_res = self.mgr.run_code(f_res.target)
        self.assertTrue(run_res.success)
        self.assertIn("HELLO_FROM_JARVIS_PYTHON", run_res.evidence["stdout"])
        self.assertEqual(run_res.evidence["exit_code"], 0)

    # 9. Capture runtime errors
    def test_capture_runtime_errors(self):
        py_code = "print(10 / 0)\n"
        f_res = self.mgr.create_file("error.py", py_code)
        run_res = self.mgr.run_code(f_res.target)
        self.assertFalse(run_res.success)
        self.assertIn("ZeroDivisionError", run_res.evidence["stderr"])
        self.assertNotEqual(run_res.evidence["exit_code"], 0)

    # 10. Timeout long-running program
    def test_timeout_long_running_program(self):
        py_code = "import time\ntime.sleep(10)\n"
        f_res = self.mgr.create_file("sleep.py", py_code)
        run_res = self.mgr.run_code(f_res.target, timeout=1)
        self.assertFalse(run_res.success)
        self.assertIn("timed out", run_res.message.lower())

    # 11. Fix deliberate syntax error (Compile -> Analyze -> Fix Loop)
    def test_fix_deliberate_syntax_error(self):
        broken_py = "def calculate_factorial(n)\n    return 1\n"
        f_res = self.mgr.create_file("broken.py", broken_py)
        # Attempt compile/syntax check
        comp_res = self.mgr.compile_code(f_res.target)
        self.assertFalse(comp_res.success)
        # Debug loop should repair the missing colon
        debug_res = self.mgr.debug_code(f_res.target, max_attempts=3)
        self.assertTrue(debug_res.success)
        fixed_text = Path(f_res.target).read_text()
        self.assertIn("def calculate_factorial(n):", fixed_text)

    # 12. Compile C: test or truthful unavailable reporting
    def test_compile_c(self):
        c_code = "#include <stdio.h>\nint main(void) { printf(\"OK\\n\"); return 0; }\n"
        f_res = self.mgr.create_file("simple.c", c_code)
        comp_res = self.mgr.compile_code(f_res.target)
        toolchain = ToolchainDetector.detect_c_compiler()
        if toolchain["available"]:
            self.assertTrue(comp_res.success)
            self.assertTrue(Path(comp_res.evidence["binary_path"]).exists())
        else:
            self.assertFalse(comp_res.success)
            self.assertIn("Compiler not detected", comp_res.message)

    # 13. Automated test cases execution
    def test_code_test_cases(self):
        py_code = """
import sys
raw = sys.stdin.read().strip()
if raw:
    n = int(raw)
    res = 1
    for i in range(2, n + 1):
        res *= i
    print(res)
"""
        f_res = self.mgr.create_file("fact_test.py", py_code)
        cases = [
            {"input": "0", "expected": "1"},
            {"input": "1", "expected": "1"},
            {"input": "5", "expected": "120"},
        ]
        test_res = self.mgr.test_code(f_res.target, cases)
        self.assertTrue(test_res.success)
        self.assertEqual(test_res.evidence["passed"], 3)
        self.assertEqual(test_res.evidence["failed"], 0)

    # 14. Multi-file project creation and inspection
    def test_multi_file_project(self):
        proj_res = self.mgr.create_project("water_monitor", language="c", template="sensor")
        self.assertTrue(proj_res.success)
        inspect_res = self.mgr.inspect_project(proj_res.target)
        self.assertTrue(inspect_res.success)
        self.assertEqual(inspect_res.evidence["language"], "C")
        self.assertGreaterEqual(len(inspect_res.evidence["source_files"]), 1)
        self.assertIn("src/main.c", inspect_res.evidence["entry_point"])

    # 15. VS Code detection & project opening
    def test_vscode_integration(self):
        vsc = ToolchainDetector.detect_vscode()
        # On this machine, code.cmd was verified installed
        self.assertTrue(vsc["available"])
        self.assertTrue(Path(vsc["path"]).exists())

        # Test open project in vscode
        open_res = self.mgr.open_project_in_vscode(self.temp_dir)
        self.assertTrue(open_res.success)
        self.assertIn("Visual Studio Code", open_res.message)

    # 16. Arduino sketch generation & no fake hardware
    def test_arduino_sketch(self):
        ino_code = CollegeLabGenerator.generate_arduino("ultrasonic sensor led below 20 cm")
        self.assertIn("TRIG_PIN", ino_code)
        self.assertIn("ECHO_PIN", ino_code)
        self.assertIn("LED_PIN", ino_code)
        self.assertIn("0.0343", ino_code)
        self.assertIn("DISTANCE_THRESHOLD_CM = 20.0", ino_code)

        f_res = self.mgr.create_file("sensor.ino", ino_code)
        self.assertTrue(f_res.success)

        # Run .ino should truthfully state hardware is required
        run_res = self.mgr.run_code(f_res.target)
        self.assertFalse(run_res.success)
        self.assertIn("hardware", run_res.message.lower())

    # 17. Security Guard: Destructive command rejection
    def test_security_guard_destructive(self):
        bad_commands = [
            "format C: /fs:NTFS",
            "diskpart /s script.txt",
            "rmdir /s /q C:\\",
            "del /f /s /q C:\\Windows",
            "rm -rf /",
            "reg delete HKLM\\Software",
            "sc stop WinDefend",
        ]
        for cmd in bad_commands:
            safe, err = CodingSafetyGuard.validate_command(cmd)
            self.assertFalse(safe, f"Command should be blocked: {cmd}")
            self.assertIsNotNone(err)

    # 18. Security Guard: Restricted paths
    def test_security_guard_paths(self):
        safe, err = CodingSafetyGuard.validate_file_path("C:/Windows/System32/drivers/etc/hosts")
        self.assertFalse(safe)
        self.assertIn("protected system directory", err)

    # 19. Code explanation for lab viva
    def test_code_explanation_viva(self):
        c_code = CollegeLabGenerator.generate_c("largest of three numbers")
        exp_res = self.mgr.explain_code(c_code, level="beginner_viva")
        self.assertTrue(exp_res.success)
        exp_text = exp_res.evidence["explanation"]
        self.assertIn("Program Objective", exp_text)
        self.assertIn("Time & Space Complexity", exp_text)
        self.assertIn("Viva Questions", exp_text)

    # 20. Static analysis and formatting
    def test_static_analysis_and_format(self):
        # Mismatched delimiter
        bad_code = "int main() { printf(\"hello\"); \n"
        ana_bad = self.mgr.analyze_code(bad_code)
        self.assertFalse(ana_bad.success)
        self.assertGreater(len(ana_bad.errors), 0)

        # Good code
        good_code = "int main() { return 0; }\n"
        ana_good = self.mgr.analyze_code(good_code)
        self.assertTrue(ana_good.success)


if __name__ == "__main__":
    unittest.main()
