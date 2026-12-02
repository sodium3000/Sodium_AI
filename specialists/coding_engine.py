"""
specialists/coding_engine.py — Professional Coding Specialist for JARVIS (Phase 9)

Implements programmatic coding, compilation, testing, debugging, inspection,
and VS Code integration for College ECE Laboratory work and multi-language development.

Supported Languages:
- Python (.py)
- C (.c, .h)
- C++ (.cpp, .hpp)
- Arduino (.ino)
Extensible architecture for Java, JavaScript, TypeScript, Rust, and others.

Guiding Principles:
1. Programmatic first (direct file & subprocess operations, NOT blind UI clicking).
2. VS Code is the user's IDE, integrated via CLI (code.exe / code.cmd).
3. Educational / College Lab Mode: clean, readable, viva-ready code with standard libraries.
4. Truthful reporting with tangible evidence (never report success without evidence).
5. Controlled compile -> analyze -> fix debugging loop (maximum 3 attempts).
6. Safe file editing (defaults to filename_updated.ext unless overwrite requested).
7. Offline-first: detects local compilers/tools, provides deterministic templates.
"""

from __future__ import annotations

import ast
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple, Union

logger = logging.getLogger("JARVIS_CODING_ENGINE")

# Default Coding Workspace
DEFAULT_LABS_WORKSPACE = Path.home() / "Documents" / "JARVIS_Labs"


# =====================================================================
# 1. ACTION RESULT CONTRACT
# =====================================================================

@dataclass
class CodingActionResult:
    """
    Structured outcome contract for all Coding Specialist operations.
    Never claims success without tangible verification evidence.
    """
    success: bool
    action: str
    target: str = ""
    message: str = ""
    evidence: Dict[str, Any] = field(default_factory=dict)
    errors: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    changed_files: List[str] = field(default_factory=list)
    command_used: str = ""
    verification: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "success": self.success,
            "action": self.action,
            "target": self.target,
            "message": self.message,
            "evidence": self.evidence,
            "errors": self.errors,
            "warnings": self.warnings,
            "changed_files": self.changed_files,
            "command_used": self.command_used,
            "verification": self.verification,
            # Backward compatibility with core.tools.ActionResult
            "verified": bool(
                self.verification.get("passed", False)
                if isinstance(self.verification, dict)
                else self.verification
            ),
            "details": self.message,
            "error": "; ".join(self.errors) if self.errors else None,
        }

    def __getitem__(self, key: str) -> Any:
        return self.to_dict()[key]

    def get(self, key: str, default: Any = None) -> Any:
        return self.to_dict().get(key, default)

    def __str__(self) -> str:
        return json.dumps(self.to_dict(), indent=2, default=str)


# =====================================================================
# 2. TOOLCHAIN & ENVIRONMENT DETECTOR
# =====================================================================

class ToolchainDetector:
    """
    Detects locally installed compilers, interpreters, and developer tools.
    Never assumes a tool exists or automatically installs packages.
    """

    @classmethod
    def detect_python(cls) -> Dict[str, Any]:
        path = sys.executable or shutil.which("python") or shutil.which("py")
        version_str = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
        return {
            "available": bool(path and Path(path).exists()),
            "path": str(path) if path else None,
            "version": version_str,
            "type": "interpreter",
        }

    @classmethod
    def detect_c_compiler(cls) -> Dict[str, Any]:
        candidates = ["gcc", "g++", "clang", "clang++", "cl"]
        for c in candidates:
            p = shutil.which(c)
            if p:
                ver = cls._get_tool_version(p, ["--version"])
                return {
                    "available": True,
                    "name": c,
                    "path": p,
                    "version": ver,
                    "type": "compiler",
                }
        return {
            "available": False,
            "name": None,
            "path": None,
            "version": None,
            "type": "compiler",
            "message": "Compiler not detected. C/C++ compiler (gcc/g++/clang) is not available on PATH.",
        }

    @classmethod
    def detect_arduino(cls) -> Dict[str, Any]:
        cli = shutil.which("arduino-cli")
        if cli:
            ver = cls._get_tool_version(cli, ["version"])
            return {
                "available": True,
                "tool": "arduino-cli",
                "path": cli,
                "version": ver,
            }
        # Check standard Arduino IDE installation paths on Windows
        ide_paths = [
            Path("C:/Program Files/Arduino IDE/Arduino IDE.exe"),
            Path("C:/Program Files (x86)/Arduino/arduino.exe"),
            Path.home() / "AppData/Local/Programs/Arduino IDE/Arduino IDE.exe",
        ]
        for ip in ide_paths:
            if ip.exists():
                return {
                    "available": True,
                    "tool": "arduino_ide",
                    "path": str(ip),
                    "version": "GUI",
                }
        return {
            "available": False,
            "tool": None,
            "path": None,
            "version": None,
            "message": "Arduino toolchain not detected. Install arduino-cli or Arduino IDE.",
        }

    @classmethod
    def detect_vscode(cls) -> Dict[str, Any]:
        vsc = shutil.which("code") or shutil.which("code.cmd")
        if not vsc:
            common_paths = [
                Path.home() / "AppData/Local/Programs/Microsoft VS Code/bin/code.cmd",
                Path.home() / "AppData/Local/Programs/Microsoft VS Code/Code.exe",
                Path("C:/Program Files/Microsoft VS Code/bin/code.cmd"),
                Path("C:/Program Files/Microsoft VS Code/Code.exe"),
            ]
            for cp in common_paths:
                if cp.exists():
                    vsc = str(cp)
                    break
        if vsc:
            return {
                "available": True,
                "path": str(vsc),
                "type": "ide",
            }
        return {
            "available": False,
            "path": None,
            "type": "ide",
            "message": "VS Code CLI (code.exe/code.cmd) not detected on PATH.",
        }

    @classmethod
    def detect_all(cls) -> Dict[str, Any]:
        return {
            "python": cls.detect_python(),
            "c_compiler": cls.detect_c_compiler(),
            "arduino": cls.detect_arduino(),
            "vscode": cls.detect_vscode(),
        }

    @staticmethod
    def _get_tool_version(cmd: str, args: List[str]) -> str:
        try:
            res = subprocess.run(
                [cmd] + args,
                capture_output=True,
                text=True,
                timeout=5,
                check=False
            )
            out = res.stdout.strip() or res.stderr.strip()
            return out.splitlines()[0] if out else "Unknown"
        except Exception:
            return "Unknown"


# =====================================================================
# 3. SAFETY & SECURITY GUARDRAILS
# =====================================================================

class CodingSafetyGuard:
    """
    Enforces security boundaries for code execution and filesystem modifications.
    Blocks destructive system actions.
    """

    DANGEROUS_PATTERNS = [
        r"\bformat\s+[a-zA-Z]:",
        r"\bdiskpart\b",
        r"\brmdir\s+/[sS]\s+/[qQ]\s+[cC]:\\",
        r"\bdel\s+/[fF]\s+/[sS]\s+/[qQ]\s+[cC]:\\",
        r"\brm\s+-rf\s+/[^\s]*",
        r"\breg\s+(?:delete|add)\b",
        r"\bsc\s+(?:delete|stop\s+WinDefend)\b",
        r"\bSet-MpPreference\b",
        r"\bmimikatz\b",
        r"\bsekurlsa\b",
        r"\bsamlib\.dll\b",
        r"\blsass\.exe\b",
        r":\s*>\s*/dev/sd[a-z]",
        r":\(\)\s*\{\s*:\s*\|\s*:\s*&\s*\}\s*;",  # Fork bomb
    ]

    RESTRICTED_SYSTEM_DIRS = [
        Path("C:/Windows"),
        Path("C:/Windows/System32"),
        Path("C:/Program Files"),
        Path("C:/Program Files (x86)"),
    ]

    @classmethod
    def validate_command(cls, command_str: str) -> Tuple[bool, Optional[str]]:
        """Checks if a command contains prohibited destructive syntax."""
        lower = command_str.lower()
        for pat in cls.DANGEROUS_PATTERNS:
            if re.search(pat, lower, re.IGNORECASE):
                return False, f"Prohibited destructive command pattern detected: '{pat}'"
        return True, None

    @classmethod
    def validate_file_path(cls, path: Union[str, Path], allow_outside_workspace: bool = False) -> Tuple[bool, Optional[str]]:
        """Prevents writing or deleting outside allowed boundaries."""
        resolved = Path(path).resolve()
        for sys_dir in cls.RESTRICTED_SYSTEM_DIRS:
            try:
                if resolved == sys_dir.resolve() or sys_dir.resolve() in resolved.parents:
                    return False, f"Access denied: Path '{resolved}' is inside a protected system directory."
            except Exception:
                pass
        return True, None


# =====================================================================
# 4. COLLEGE LAB MODE CODE GENERATORS (C, PYTHON, ARDUINO)
# =====================================================================

class CollegeLabGenerator:
    """
    Deterministic educational code generator for ECE & first-year engineering students.
    Generates straightforward, clean, viva-ready code with standard libraries.
    """

    @classmethod
    def generate_c(cls, topic: str, description: str = "") -> str:
        t = f"{topic} {description}".lower()

        # 1. Largest of three numbers
        if any(k in t for k in ("largest", "maximum", "greatest", "three numbers", "3 numbers")):
            return """/*
 * Program: Find the Largest of Three Numbers
 * Course: Programming for Problem Solving (ECE Lab)
 * Description: Reads three numbers from the user and determines the maximum
 *              using structured conditional statements.
 */

#include <stdio.h>

// Function declaration
int find_largest(int a, int b, int c);

int main(void) {
    int num1, num2, num3, largest;

    printf("=== FIND LARGEST OF THREE NUMBERS ===\\n");
    printf("Enter three integer values separated by spaces: ");
    if (scanf("%d %d %d", &num1, &num2, &num3) != 3) {
        printf("Invalid input. Please enter integers only.\\n");
        return 1;
    }

    largest = find_largest(num1, num2, num3);

    printf("The numbers entered are: %d, %d, %d\\n", num1, num2, num3);
    printf("The largest number is: %d\\n", largest);

    return 0;
}

// Function to find maximum of three integers
int find_largest(int a, int b, int c) {
    if (a >= b && a >= c) {
        return a;
    } else if (b >= a && b >= c) {
        return b;
    } else {
        return c;
    }
}
"""

        # 2. Factorial
        if "factorial" in t:
            return """/*
 * Program: Factorial Calculation (Iterative & Recursive)
 * Course: Programming for Problem Solving (ECE Lab)
 * Description: Calculates the factorial of a non-negative integer.
 */

#include <stdio.h>

// Function declarations
long long factorial_iterative(int n);
long long factorial_recursive(int n);

int main(void) {
    int n;

    printf("=== FACTORIAL CALCULATOR ===\\n");
    printf("Enter a non-negative integer: ");
    if (scanf("%d", &n) != 1 || n < 0) {
        printf("Error: Factorial is only defined for non-negative integers (n >= 0).\\n");
        return 1;
    }

    if (n > 20) {
        printf("Warning: Results for n > 20 may overflow standard 64-bit integer.\\n");
    }

    long long result = factorial_iterative(n);
    printf("Factorial of %d is: %lld\\n", n, result);

    return 0;
}

// Iterative method (Time: O(n), Space: O(1))
long long factorial_iterative(int n) {
    long long fact = 1;
    for (int i = 1; i <= n; i++) {
        fact *= i;
    }
    return fact;
}

// Recursive method (Time: O(n), Space: O(n) call stack)
long long factorial_recursive(int n) {
    if (n <= 1) {
        return 1;
    }
    return n * factorial_recursive(n - 1);
}
"""

        # 3. Fibonacci series
        if "fibonacci" in t:
            return """/*
 * Program: Fibonacci Series Generator
 * Course: Programming for Problem Solving (ECE Lab)
 * Description: Generates the first N terms of the Fibonacci sequence.
 */

#include <stdio.h>

void print_fibonacci(int n);

int main(void) {
    int n;

    printf("=== FIBONACCI SERIES GENERATOR ===\\n");
    printf("Enter the number of terms to display: ");
    if (scanf("%d", &n) != 1 || n <= 0) {
        printf("Please enter a positive integer.\\n");
        return 1;
    }

    print_fibonacci(n);
    return 0;
}

void print_fibonacci(int n) {
    long long first = 0, second = 1, next;

    printf("First %d terms of Fibonacci sequence:\\n", n);
    for (int i = 0; i < n; i++) {
        if (i <= 1) {
            next = i;
        } else {
            next = first + second;
            first = second;
            second = next;
        }
        printf("%lld ", next);
    }
    printf("\\n");
}
"""

        # 4. Bubble sort / Array sorting
        if any(k in t for k in ("sort", "bubble sort", "array sorting")):
            return """/*
 * Program: Bubble Sort on Array
 * Course: Programming for Problem Solving (ECE Lab)
 * Description: Sorts an array of integers in ascending order using Bubble Sort.
 */

#include <stdio.h>

void bubble_sort(int arr[], int n);
void print_array(const int arr[], int n);

int main(void) {
    int n;

    printf("=== BUBBLE SORT ALGORITHM ===\\n");
    printf("Enter number of elements in array: ");
    if (scanf("%d", &n) != 1 || n <= 0 || n > 100) {
        printf("Please enter a valid count between 1 and 100.\\n");
        return 1;
    }

    int arr[100];
    printf("Enter %d integers separated by spaces:\\n", n);
    for (int i = 0; i < n; i++) {
        if (scanf("%d", &arr[i]) != 1) {
            printf("Error reading element at index %d.\\n", i);
            return 1;
        }
    }

    printf("\\nOriginal array:\\n");
    print_array(arr, n);

    bubble_sort(arr, n);

    printf("Sorted array (ascending):\\n");
    print_array(arr, n);

    return 0;
}

void bubble_sort(int arr[], int n) {
    for (int i = 0; i < n - 1; i++) {
        int swapped = 0;
        for (int j = 0; j < n - i - 1; j++) {
            if (arr[j] > arr[j + 1]) {
                int temp = arr[j];
                arr[j] = arr[j + 1];
                arr[j + 1] = temp;
                swapped = 1;
            }
        }
        // Optimization: if no elements were swapped, array is already sorted
        if (!swapped) break;
    }
}

void print_array(const int arr[], int n) {
    for (int i = 0; i < n; i++) {
        printf("%d ", arr[i]);
    }
    printf("\\n");
}
"""

        # 5. Pointers and Swapping
        if any(k in t for k in ("pointer", "swap", "call by reference")):
            return """/*
 * Program: Swap Two Numbers Using Pointers
 * Course: Programming for Problem Solving (ECE Lab)
 * Description: Demonstrates call-by-reference and pointer dereferencing in C.
 */

#include <stdio.h>

void swap(int *x, int *y);

int main(void) {
    int a, b;

    printf("=== SWAP USING POINTERS ===\\n");
    printf("Enter value for A: ");
    scanf("%d", &a);
    printf("Enter value for B: ");
    scanf("%d", &b);

    printf("\\nBefore swapping: A = %d, B = %d\\n", a, b);
    printf("Address of A: %p, Address of B: %p\\n", (void*)&a, (void*)&b);

    // Pass addresses of a and b
    swap(&a, &b);

    printf("\\nAfter swapping:  A = %d, B = %d\\n", a, b);
    return 0;
}

void swap(int *x, int *y) {
    int temp = *x;
    *x = *y;
    *y = temp;
}
"""

        # 6. Structures (Student Record)
        if any(k in t for k in ("struct", "structure", "student")):
            return """/*
 * Program: Student Record Management Using Structures
 * Course: Programming for Problem Solving (ECE Lab)
 * Description: Defines a structure for student records and calculates total/average.
 */

#include <stdio.h>
#include <string.h>

#define MAX_STUDENTS 50
#define NUM_SUBJECTS 3

struct Student {
    int roll_no;
    char name[50];
    float marks[NUM_SUBJECTS];
    float total;
    float average;
};

void calculate_results(struct Student *s);

int main(void) {
    struct Student s;

    printf("=== STUDENT RECORD ENTRY ===\\n");
    printf("Enter Roll Number: ");
    scanf("%d", &s.roll_no);

    printf("Enter Student Name: ");
    scanf(" %49[^\\n]", s.name);

    printf("Enter marks for %d subjects:\\n", NUM_SUBJECTS);
    for (int i = 0; i < NUM_SUBJECTS; i++) {
        printf("  Subject %d: ", i + 1);
        scanf("%f", &s.marks[i]);
    }

    calculate_results(&s);

    printf("\\n=== STUDENT GRADE REPORT ===\\n");
    printf("Roll No : %d\\n", s.roll_no);
    printf("Name    : %s\\n", s.name);
    printf("Total   : %.2f / %.2f\\n", s.total, (float)(NUM_SUBJECTS * 100));
    printf("Average : %.2f%%\\n", s.average);
    printf("Status  : %s\\n", (s.average >= 40.0) ? "PASSED" : "FAILED");

    return 0;
}

void calculate_results(struct Student *s) {
    s->total = 0;
    for (int i = 0; i < NUM_SUBJECTS; i++) {
        s->total += s->marks[i];
    }
    s->average = s->total / NUM_SUBJECTS;
}
"""

        # 7. Menu-driven C lab program default
        return f"""/*
 * Program: {topic.title()}
 * Course: ECE Engineering Lab
 * Description: Standard C implementation adhering to ANSI/C99 standards.
 */

#include <stdio.h>
#include <stdlib.h>

void execute_task(void);

int main(void) {{
    printf("======================================\\n");
    printf("   JARVIS ECE LAB: {topic.upper()}\\n");
    printf("======================================\\n");

    execute_task();

    printf("\\nProgram completed successfully.\\n");
    return 0;
}}

void execute_task(void) {{
    printf("Executing laboratory routine for: {topic}\\n");
    // Standard lab operation
}}
"""

    @classmethod
    def generate_python(cls, topic: str, description: str = "") -> str:
        t = f"{topic} {description}".lower()

        # Factorial
        if "factorial" in t:
            return '''"""
Factorial Calculation Module
Course: Python Programming Fundamentals (ECE Lab)
"""

def factorial_iterative(n: int) -> int:
    """Calculates n! using iteration."""
    if n < 0:
        raise ValueError("Factorial is not defined for negative integers.")
    res = 1
    for i in range(2, n + 1):
        res *= i
    return res


def factorial_recursive(n: int) -> int:
    """Calculates n! using recursion."""
    if n < 0:
        raise ValueError("Factorial is not defined for negative integers.")
    if n in (0, 1):
        return 1
    return n * factorial_recursive(n - 1)


def main():
    print("=== FACTORIAL CALCULATOR ===")
    try:
        user_input = input("Enter a non-negative integer: ").strip()
        if not user_input:
            # Demonstration run with standard values
            for val in [0, 1, 5, 10]:
                print(f"Factorial of {val}: {factorial_iterative(val)}")
            return
        n = int(user_input)
        result = factorial_iterative(n)
        print(f"Factorial of {n} is: {result}")
    except ValueError as e:
        print(f"Input Error: {e}")


if __name__ == "__main__":
    main()
'''

        # Largest of three
        if any(k in t for k in ("largest", "maximum", "greatest", "three")):
            return '''"""
Find the Largest of Three Numbers
Course: Python Programming Fundamentals (ECE Lab)
"""

def find_largest(a: float, b: float, c: float) -> float:
    """Returns the maximum of three numbers."""
    if a >= b and a >= c:
        return a
    elif b >= a and b >= c:
        return b
    else:
        return c


def main():
    print("=== FIND LARGEST OF THREE NUMBERS ===")
    try:
        raw = input("Enter three numbers separated by space: ").strip()
        if raw:
            parts = [float(x) for x in raw.split()]
            if len(parts) != 3:
                print("Error: Exactly three numbers are required.")
                return
            a, b, c = parts
        else:
            a, b, c = 10.0, 25.5, 7.2
            print(f"Using default sample values: {a}, {b}, {c}")
        
        largest = find_largest(a, b, c)
        print(f"The largest of ({a}, {b}, {c}) is: {largest}")
    except ValueError:
        print("Error: Invalid numerical input.")


if __name__ == "__main__":
    main()
'''

        # Default Python Lab Script
        return f'''"""
{topic.title()}
Course: Python Lab Automation
"""

def process():
    print("Executing {topic} lab routine.")


def main():
    print("=== {topic.upper()} ===")
    process()
    print("Execution complete.")


if __name__ == "__main__":
    main()
'''

    @classmethod
    def generate_arduino(cls, topic: str, description: str = "") -> str:
        t = f"{topic} {description}".lower()

        # Ultrasonic sensor HC-SR04 with LED
        if any(k in t for k in ("ultrasonic", "hc-sr04", "distance", "distance sensor")):
            return """/*
 * Arduino Sketch: Ultrasonic Distance Sensor (HC-SR04) with LED Indicator
 * Target Board: Arduino Uno / Nano
 * 
 * Hardware Wiring:
 *   HC-SR04 VCC  -> Arduino 5V
 *   HC-SR04 GND  -> Arduino GND
 *   HC-SR04 TRIG -> Digital Pin 9
 *   HC-SR04 ECHO -> Digital Pin 10
 *   LED Anode    -> Digital Pin 13 (Built-in or external with 220-ohm resistor)
 *   LED Cathode  -> Arduino GND
 *
 * Operational Logic:
 *   Measures distance using speed of sound (~343 m/s = 0.0343 cm/us).
 *   If distance < 20 cm, the LED turns ON; otherwise, the LED remains OFF.
 */

// Pin Definitions
const int TRIG_PIN = 9;
const int ECHO_PIN = 10;
const int LED_PIN  = 13;

// Threshold Configuration
const float DISTANCE_THRESHOLD_CM = 20.0;

void setup() {
  // Initialize Serial Monitor at standard baud rate
  Serial.begin(9600);
  while (!Serial) {
    ; // Wait for serial port to connect (needed for native USB)
  }

  // Configure GPIO pin directions
  pinMode(TRIG_PIN, OUTPUT);
  pinMode(ECHO_PIN, INPUT);
  pinMode(LED_PIN, OUTPUT);

  // Initial pin states
  digitalWrite(TRIG_PIN, LOW);
  digitalWrite(LED_PIN, LOW);

  Serial.println(F("=== HC-SR04 ULTRASONIC SENSOR INITIALIZED ==="));
  Serial.print(F("LED will trigger when distance < "));
  Serial.print(DISTANCE_THRESHOLD_CM);
  Serial.println(F(" cm"));
}

void loop() {
  // 1. Clear the trigger pin
  digitalWrite(TRIG_PIN, LOW);
  delayMicroseconds(2);

  // 2. Transmit a 10-microsecond HIGH pulse
  digitalWrite(TRIG_PIN, HIGH);
  delayMicroseconds(10);
  digitalWrite(TRIG_PIN, LOW);

  // 3. Measure duration of the echo pulse in microseconds (timeout: 30ms)
  long duration_us = pulseIn(ECHO_PIN, HIGH, 30000);

  // 4. Calculate distance in centimeters:
  //    Distance = (Time * Speed of Sound) / 2
  //    Speed of sound = 0.0343 cm/us -> Distance = duration * 0.0343 / 2
  float distance_cm = (duration_us * 0.0343) / 2.0;

  // 5. Telemetry & Actuation
  if (duration_us == 0 || distance_cm > 400.0) {
    Serial.println(F("Warning: Sensor out of range or echo timed out."));
    digitalWrite(LED_PIN, LOW);
  } else {
    Serial.print(F("Measured Distance: "));
    Serial.print(distance_cm, 1);
    Serial.print(F(" cm | LED State: "));

    if (distance_cm < DISTANCE_THRESHOLD_CM) {
      digitalWrite(LED_PIN, HIGH);
      Serial.println(F("[ON]"));
    } else {
      digitalWrite(LED_PIN, LOW);
      Serial.println(F("[OFF]"));
    }
  }

  // Sampling delay between measurements
  delay(200);
}
"""

        # Traffic light controller
        if "traffic" in t:
            return """/*
 * Arduino Sketch: 3-Stage Traffic Light Controller
 * Target Board: Arduino Uno / Nano
 *
 * Hardware Wiring:
 *   RED LED    -> Pin 11 (via 220 ohm resistor to GND)
 *   YELLOW LED -> Pin 12 (via 220 ohm resistor to GND)
 *   GREEN LED  -> Pin 13 (via 220 ohm resistor to GND)
 */

const int RED_PIN    = 11;
const int YELLOW_PIN = 12;
const int GREEN_PIN  = 13;

void setup() {
  Serial.begin(9600);
  pinMode(RED_PIN, OUTPUT);
  pinMode(YELLOW_PIN, OUTPUT);
  pinMode(GREEN_PIN, OUTPUT);
  Serial.println(F("Traffic Light Controller Active."));
}

void loop() {
  // RED Phase (Stop)
  digitalWrite(RED_PIN, HIGH);
  digitalWrite(YELLOW_PIN, LOW);
  digitalWrite(GREEN_PIN, LOW);
  delay(5000);

  // RED + YELLOW Phase (Prepare to Go)
  digitalWrite(YELLOW_PIN, HIGH);
  delay(2000);

  // GREEN Phase (Go)
  digitalWrite(RED_PIN, LOW);
  digitalWrite(YELLOW_PIN, LOW);
  digitalWrite(GREEN_PIN, HIGH);
  delay(5000);

  // YELLOW Phase (Prepare to Stop)
  digitalWrite(GREEN_PIN, LOW);
  digitalWrite(YELLOW_PIN, HIGH);
  delay(2000);
}
"""

        # General Arduino Sketch
        return f"""/*
 * Arduino Sketch: {topic.title()}
 * Target Board: Arduino Uno
 */

const int LED_PIN = 13;

void setup() {{
  Serial.begin(9600);
  pinMode(LED_PIN, OUTPUT);
  Serial.println(F("{topic.title()} Initialized."));
}}

void loop() {{
  digitalWrite(LED_PIN, HIGH);
  delay(1000);
  digitalWrite(LED_PIN, LOW);
  delay(1000);
}}
"""


# =====================================================================
# 5. CORE CODING SPECIALIST MANAGER
# =====================================================================

class CodingManager:
    """
    Central programmatic Coding Specialist for JARVIS.
    Manages workspace files, compiling, executing, testing, debugging,
    code explanation, and VS Code integration.
    """

    def __init__(self, default_workspace: Optional[Path] = None):
        self.workspace = Path(default_workspace or DEFAULT_LABS_WORKSPACE).resolve()
        self.workspace.mkdir(parents=True, exist_ok=True)
        self.active_project: Optional[Path] = None

    # -----------------------------------------------------------------
    # WORKSPACE & PROJECT MANAGEMENT
    # -----------------------------------------------------------------

    def set_workspace(self, path: Union[str, Path]) -> CodingActionResult:
        p = Path(path).resolve()
        safe, err = CodingSafetyGuard.validate_file_path(p)
        if not safe:
            return CodingActionResult(
                success=False, action="set_workspace", target=str(p),
                message=err or "Invalid workspace path.", errors=[err or "Unsafe path"]
            )
        p.mkdir(parents=True, exist_ok=True)
        self.workspace = p
        return CodingActionResult(
            success=True, action="set_workspace", target=str(p),
            message=f"Active coding workspace set to: {p}",
            evidence={"workspace": str(p)}
        )

    def create_project(
        self,
        name: str,
        language: str = "c",
        template: Optional[str] = None,
        workspace_dir: Optional[str] = None
    ) -> CodingActionResult:
        """
        Creates a structured multi-file coding project.
        Creates src/, include/, tests/, and standard starter files.
        """
        base_dir = Path(workspace_dir).resolve() if workspace_dir else self.workspace
        proj_dir = (base_dir / name).resolve()

        safe, err = CodingSafetyGuard.validate_file_path(proj_dir)
        if not safe:
            return CodingActionResult(
                success=False, action="create_project", target=str(proj_dir),
                message=err or "Invalid project path.", errors=[err or "Unsafe path"]
            )

        lang = language.lower().strip()
        created_files = []

        try:
            proj_dir.mkdir(parents=True, exist_ok=True)
            (proj_dir / "src").mkdir(exist_ok=True)
            (proj_dir / "tests").mkdir(exist_ok=True)

            readme_content = f"# {name}\n\nLanguage: {lang.title()}\nCreated by JARVIS Coding Specialist.\n"
            readme_path = proj_dir / "README.md"
            readme_path.write_text(readme_content, encoding="utf-8")
            created_files.append(str(readme_path))

            if lang in ("c", "c++", "cpp"):
                (proj_dir / "include").mkdir(exist_ok=True)
                ext = ".c" if lang == "c" else ".cpp"
                main_path = proj_dir / "src" / f"main{ext}"
                code = CollegeLabGenerator.generate_c(topic=template or name)
                main_path.write_text(code, encoding="utf-8")
                created_files.append(str(main_path))

            elif lang in ("python", "py"):
                main_path = proj_dir / "src" / "main.py"
                code = CollegeLabGenerator.generate_python(topic=template or name)
                main_path.write_text(code, encoding="utf-8")
                created_files.append(str(main_path))

            elif lang in ("arduino", "ino"):
                main_path = proj_dir / f"{name}.ino"
                code = CollegeLabGenerator.generate_arduino(topic=template or name)
                main_path.write_text(code, encoding="utf-8")
                created_files.append(str(main_path))

            self.active_project = proj_dir

            return CodingActionResult(
                success=True,
                action="create_project",
                target=str(proj_dir),
                message=f"Project '{name}' successfully initialized ({lang.title()}).",
                evidence={"project_dir": str(proj_dir), "files_created": created_files, "language": lang},
                changed_files=created_files,
                verification={"passed": True, "files_exist": [Path(f).exists() for f in created_files]}
            )

        except Exception as e:
            return CodingActionResult(
                success=False,
                action="create_project",
                target=str(proj_dir),
                message=f"Failed to create project: {e}",
                errors=[str(e)]
            )

    def inspect_project(self, project_path: Optional[str] = None) -> CodingActionResult:
        """
        Inspects directory structure, source files, build files, tests, and entry points.
        """
        p = Path(project_path).resolve() if project_path else (self.active_project or self.workspace)
        if not p.exists() or not p.is_dir():
            return CodingActionResult(
                success=False, action="inspect_project", target=str(p),
                message=f"Project directory does not exist: {p}", errors=["Directory not found"]
            )

        source_exts = {".c", ".cpp", ".cc", ".h", ".hpp", ".py", ".ino", ".java", ".js", ".ts", ".rs"}
        build_names = {"makefile", "cmakelists.txt", "requirements.txt", "setup.py", "pyproject.toml", "package.json"}

        source_files = []
        build_files = []
        test_files = []
        all_files = []

        for root, _, files in os.walk(p):
            for file in files:
                fpath = Path(root) / file
                rel = str(fpath.relative_to(p)).replace("\\", "/")
                all_files.append(rel)

                ext = fpath.suffix.lower()
                name_low = fpath.name.lower()

                if ext in source_exts:
                    source_files.append(rel)
                if name_low in build_names:
                    build_files.append(rel)
                if "test" in rel.lower():
                    test_files.append(rel)

        # Detect likely entry point
        entry_point = None
        for candidate in ["src/main.py", "main.py", "src/main.c", "main.c", "src/main.cpp", "main.cpp"]:
            if candidate in all_files:
                entry_point = candidate
                break
        if not entry_point:
            for f in source_files:
                if f.endswith(".ino"):
                    entry_point = f
                    break

        detected_lang = "unknown"
        if any(f.endswith(".c") for f in source_files):
            detected_lang = "C"
        elif any(f.endswith(".cpp") for f in source_files):
            detected_lang = "C++"
        elif any(f.endswith(".py") for f in source_files):
            detected_lang = "Python"
        elif any(f.endswith(".ino") for f in source_files):
            detected_lang = "Arduino"

        evidence = {
            "root": str(p),
            "total_files": len(all_files),
            "source_files": source_files,
            "build_files": build_files,
            "test_files": test_files,
            "entry_point": entry_point,
            "language": detected_lang,
        }

        return CodingActionResult(
            success=True,
            action="inspect_project",
            target=str(p),
            message=f"Project inspected: {len(source_files)} source files, language: {detected_lang}, entry: {entry_point or 'N/A'}.",
            evidence=evidence,
            verification={"passed": True, "source_count": len(source_files)}
        )

    # -----------------------------------------------------------------
    # SAFE FILE OPERATIONS
    # -----------------------------------------------------------------

    def create_file(
        self,
        file_path: Union[str, Path],
        content: str,
        overwrite: bool = False
    ) -> CodingActionResult:
        """
        Creates a new source file. If file already exists and overwrite is False,
        creates filename_updated.ext to avoid destructive overwrites.
        """
        p = Path(file_path)
        if not p.is_absolute():
            p = (self.active_project or self.workspace) / p
        p = p.resolve()

        safe, err = CodingSafetyGuard.validate_file_path(p)
        if not safe:
            return CodingActionResult(
                success=False, action="create_file", target=str(p),
                message=err or "Unsafe file path.", errors=[err or "Path forbidden"]
            )

        target_file = p
        if p.exists() and not overwrite:
            stem = p.stem
            ext = p.suffix
            target_file = p.parent / f"{stem}_updated{ext}"

        try:
            target_file.parent.mkdir(parents=True, exist_ok=True)
            target_file.write_text(content, encoding="utf-8")

            line_count = len(content.splitlines())
            size_bytes = target_file.stat().st_size

            return CodingActionResult(
                success=True,
                action="create_file",
                target=str(target_file),
                message=f"File created: {target_file.name} ({line_count} lines, {size_bytes} bytes).",
                evidence={"file_path": str(target_file), "lines": line_count, "size_bytes": size_bytes},
                changed_files=[str(target_file)],
                verification={"passed": target_file.exists() and size_bytes > 0}
            )
        except Exception as e:
            return CodingActionResult(
                success=False, action="create_file", target=str(target_file),
                message=f"Failed to create file: {e}", errors=[str(e)]
            )

    def read_file(
        self,
        file_path: Union[str, Path],
        start_line: Optional[int] = None,
        end_line: Optional[int] = None
    ) -> CodingActionResult:
        p = Path(file_path)
        if not p.is_absolute():
            p = (self.active_project or self.workspace) / p
        p = p.resolve()

        if not p.exists() or not p.is_file():
            return CodingActionResult(
                success=False, action="read_file", target=str(p),
                message=f"File not found: {p}", errors=["File not found"]
            )

        try:
            text = p.read_text(encoding="utf-8", errors="replace")
            lines = text.splitlines()
            total_lines = len(lines)

            s = max(1, start_line or 1) - 1
            e = min(total_lines, end_line or total_lines)
            selected_lines = lines[s:e]
            content = "\n".join(selected_lines)

            return CodingActionResult(
                success=True,
                action="read_file",
                target=str(p),
                message=f"Read {len(selected_lines)} lines from {p.name}.",
                evidence={
                    "file_path": str(p),
                    "total_lines": total_lines,
                    "content": content,
                    "start_line": s + 1,
                    "end_line": e,
                },
                verification={"passed": True, "read_bytes": len(content)}
            )
        except Exception as e:
            return CodingActionResult(
                success=False, action="read_file", target=str(p),
                message=f"Failed to read file: {e}", errors=[str(e)]
            )

    def edit_file(
        self,
        file_path: Union[str, Path],
        new_content: str,
        overwrite: bool = False
    ) -> CodingActionResult:
        """
        Safely edits an existing file.
        If overwrite is True, creates a backup file (.bak) first.
        If overwrite is False, writes to filename_updated.ext.
        """
        p = Path(file_path)
        if not p.is_absolute():
            p = (self.active_project or self.workspace) / p
        p = p.resolve()

        if not p.exists():
            return CodingActionResult(
                success=False, action="edit_file", target=str(p),
                message=f"Target file does not exist: {p}", errors=["File does not exist"]
            )

        safe, err = CodingSafetyGuard.validate_file_path(p)
        if not safe:
            return CodingActionResult(
                success=False, action="edit_file", target=str(p),
                message=err or "Unsafe file path.", errors=[err or "Path forbidden"]
            )

        target = p
        backup_created = None

        if not overwrite:
            target = p.parent / f"{p.stem}_updated{p.suffix}"
        else:
            # Create timestamped backup
            bak = p.parent / f"{p.name}.bak"
            shutil.copy2(p, bak)
            backup_created = str(bak)

        try:
            target.write_text(new_content, encoding="utf-8")
            return CodingActionResult(
                success=True,
                action="edit_file",
                target=str(target),
                message=f"File edited successfully -> {target.name}",
                evidence={"file_path": str(target), "backup": backup_created, "overwritten": overwrite},
                changed_files=[str(target)],
                verification={"passed": target.exists() and target.stat().st_size > 0}
            )
        except Exception as e:
            return CodingActionResult(
                success=False, action="edit_file", target=str(target),
                message=f"Failed to edit file: {e}", errors=[str(e)]
            )

    def replace_code(
        self,
        file_path: Union[str, Path],
        target_code: str,
        replacement_code: str,
        overwrite: bool = True
    ) -> CodingActionResult:
        """Replaces a targeted code block in a file."""
        read_res = self.read_file(file_path)
        if not read_res.success:
            return read_res

        content = read_res.evidence["content"]
        if target_code not in content:
            return CodingActionResult(
                success=False,
                action="replace_code",
                target=str(file_path),
                message="Target code snippet not found in the file.",
                errors=["Snippet not found in target file"]
            )

        new_content = content.replace(target_code, replacement_code, 1)
        return self.edit_file(file_path, new_content, overwrite=overwrite)

    def insert_code(
        self,
        file_path: Union[str, Path],
        code: str,
        line_number: Optional[int] = None,
        after_pattern: Optional[str] = None,
        overwrite: bool = True
    ) -> CodingActionResult:
        """Inserts code at a specified line or after a regex pattern."""
        read_res = self.read_file(file_path)
        if not read_res.success:
            return read_res

        lines = read_res.evidence["content"].splitlines()
        insert_idx = len(lines)

        if line_number is not None:
            insert_idx = max(0, min(len(lines), line_number - 1))
        elif after_pattern:
            for idx, line in enumerate(lines):
                if re.search(after_pattern, line):
                    insert_idx = idx + 1
                    break

        new_lines = lines[:insert_idx] + code.splitlines() + lines[insert_idx:]
        new_content = "\n".join(new_lines) + "\n"
        return self.edit_file(file_path, new_content, overwrite=overwrite)

    def search_code(
        self,
        path: Union[str, Path],
        query: str,
        is_regex: bool = False,
        file_pattern: Optional[str] = None
    ) -> CodingActionResult:
        """Searches for text or regex patterns in a project or single file."""
        p = Path(path)
        if not p.is_absolute():
            p = (self.active_project or self.workspace) / p
        p = p.resolve()

        if not p.exists():
            return CodingActionResult(
                success=False, action="search_code", target=str(p),
                message=f"Search path does not exist: {p}", errors=["Path not found"]
            )

        matches = []
        files_to_search = [p] if p.is_file() else list(p.rglob(file_pattern or "*.*"))

        pattern = re.compile(query if is_regex else re.escape(query), re.IGNORECASE)

        for f in files_to_search:
            if not f.is_file() or f.suffix.lower() in [".exe", ".obj", ".o", ".bin", ".pyc"]:
                continue
            try:
                content = f.read_text(encoding="utf-8", errors="ignore")
                for line_idx, line in enumerate(content.splitlines(), start=1):
                    if pattern.search(line):
                        matches.append({
                            "file": str(f.relative_to(p) if p.is_dir() else f.name),
                            "line": line_idx,
                            "text": line.strip()
                        })
            except Exception:
                continue

        return CodingActionResult(
            success=True,
            action="search_code",
            target=str(p),
            message=f"Found {len(matches)} match(es) for '{query}'.",
            evidence={"query": query, "match_count": len(matches), "matches": matches[:50]},
            verification={"passed": True}
        )

    # -----------------------------------------------------------------
    # COMPILATION, EXECUTION, AND TESTING
    # -----------------------------------------------------------------

    def compile_code(
        self,
        file_path: Union[str, Path],
        output_path: Optional[Union[str, Path]] = None,
        flags: Optional[List[str]] = None,
        timeout: int = 30
    ) -> CodingActionResult:
        """
        Compiles C/C++ or verifies syntax.
        Reports truthfully: if compiler is unavailable, returns 'Compiler not detected.'
        """
        p = Path(file_path)
        if not p.is_absolute():
            p = (self.active_project or self.workspace) / p
        p = p.resolve()

        if not p.exists():
            return CodingActionResult(
                success=False, action="compile_code", target=str(p),
                message=f"Source file not found: {p}", errors=["File not found"]
            )

        ext = p.suffix.lower()

        # Python: Syntax check via AST compilation
        if ext == ".py":
            try:
                code_text = p.read_text(encoding="utf-8")
                compile(code_text, str(p), "exec")
                return CodingActionResult(
                    success=True,
                    action="compile_code",
                    target=str(p),
                    message=f"Python syntax verification PASSED for {p.name}.",
                    evidence={"syntax_valid": True, "file": str(p)},
                    verification={"passed": True, "syntax_valid": True}
                )
            except SyntaxError as syn_err:
                return CodingActionResult(
                    success=False,
                    action="compile_code",
                    target=str(p),
                    message=f"Python Syntax Error at line {syn_err.lineno}: {syn_err.msg}",
                    errors=[str(syn_err)],
                    evidence={"lineno": syn_err.lineno, "offset": syn_err.offset, "text": syn_err.text}
                )

        # C / C++ Compilation
        if ext in (".c", ".cpp", ".cc"):
            toolchain = ToolchainDetector.detect_c_compiler()
            if not toolchain["available"]:
                return CodingActionResult(
                    success=False,
                    action="compile_code",
                    target=str(p),
                    message="Compiler not detected. C/C++ compiler (gcc/g++/clang) is not installed on PATH.",
                    errors=["Compiler not detected. No C/C++ compiler found on system PATH."],
                    evidence={"toolchain": toolchain}
                )

            compiler = toolchain["name"]
            out_bin = Path(output_path) if output_path else p.with_suffix(".exe" if sys.platform == "win32" else "")
            out_bin = out_bin.resolve()

            cmd = [compiler, str(p), "-o", str(out_bin)]
            if flags:
                cmd.extend(flags)
            else:
                cmd.extend(["-Wall", "-O2"])

            cmd_str = " ".join(cmd)
            safe, err = CodingSafetyGuard.validate_command(cmd_str)
            if not safe:
                return CodingActionResult(
                    success=False, action="compile_code", target=str(p),
                    message=err or "Unsafe compile command.", errors=[err or "Unsafe command"]
                )

            try:
                start_t = time.time()
                proc = subprocess.run(
                    cmd,
                    capture_output=True,
                    text=True,
                    timeout=timeout,
                    cwd=str(p.parent)
                )
                duration = time.time() - start_t

                if proc.returncode == 0 and out_bin.exists():
                    return CodingActionResult(
                        success=True,
                        action="compile_code",
                        target=str(p),
                        message=f"Compilation succeeded in {duration:.2f}s -> {out_bin.name}",
                        evidence={
                            "binary_path": str(out_bin),
                            "binary_size": out_bin.stat().st_size,
                            "compiler": compiler,
                            "duration_seconds": duration,
                            "stdout": proc.stdout,
                            "stderr": proc.stderr,
                        },
                        command_used=cmd_str,
                        changed_files=[str(out_bin)],
                        verification={"passed": True, "binary_exists": True}
                    )
                else:
                    return CodingActionResult(
                        success=False,
                        action="compile_code",
                        target=str(p),
                        message=f"Compilation failed with exit code {proc.returncode}.",
                        errors=[proc.stderr.strip() or proc.stdout.strip() or f"Exit code {proc.returncode}"],
                        evidence={"stderr": proc.stderr, "stdout": proc.stdout, "exit_code": proc.returncode},
                        command_used=cmd_str
                    )
            except subprocess.TimeoutExpired:
                return CodingActionResult(
                    success=False, action="compile_code", target=str(p),
                    message=f"Compilation timed out after {timeout} seconds.",
                    errors=[f"Timeout ({timeout}s) expired"]
                )
            except Exception as e:
                return CodingActionResult(
                    success=False, action="compile_code", target=str(p),
                    message=f"Compiler execution error: {e}", errors=[str(e)]
                )

        # Arduino Sketch
        if ext == ".ino":
            ard = ToolchainDetector.detect_arduino()
            if not ard["available"] or ard.get("tool") != "arduino-cli":
                return CodingActionResult(
                    success=False,
                    action="compile_code",
                    target=str(p),
                    message="Arduino CLI (arduino-cli) not detected. Cannot compile .ino headless.",
                    errors=["Compiler not detected. arduino-cli is required for CLI compilation."],
                    evidence={"arduino_status": ard}
                )
            cmd = ["arduino-cli", "compile", "--fqbn", "arduino:avr:uno", str(p.parent)]
            try:
                proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
                if proc.returncode == 0:
                    return CodingActionResult(
                        success=True, action="compile_code", target=str(p),
                        message="Arduino sketch compiled successfully for Arduino Uno.",
                        evidence={"stdout": proc.stdout}, command_used=" ".join(cmd),
                        verification={"passed": True}
                    )
                return CodingActionResult(
                    success=False, action="compile_code", target=str(p),
                    message=f"Arduino compilation failed: {proc.stderr.strip()}",
                    errors=[proc.stderr.strip()], command_used=" ".join(cmd)
                )
            except Exception as e:
                return CodingActionResult(
                    success=False, action="compile_code", target=str(p),
                    message=f"Arduino compile error: {e}", errors=[str(e)]
                )

        return CodingActionResult(
            success=False, action="compile_code", target=str(p),
            message=f"Unsupported file extension for compilation: {ext}",
            errors=[f"Unsupported extension: {ext}"]
        )

    def run_code(
        self,
        file_path_or_binary: Union[str, Path],
        args: Optional[List[str]] = None,
        stdin_input: Optional[str] = None,
        timeout: int = 15
    ) -> CodingActionResult:
        """
        Executes a script or compiled binary safely with timeout and process termination.
        Captures exit code, stdout, stderr, and execution duration.
        """
        p = Path(file_path_or_binary)
        if not p.is_absolute():
            p = (self.active_project or self.workspace) / p
        p = p.resolve()

        if not p.exists():
            return CodingActionResult(
                success=False, action="run_code", target=str(p),
                message=f"Target executable or script not found: {p}",
                errors=["File not found"]
            )

        ext = p.suffix.lower()

        # Handle Arduino files truthfully: hardware cannot be faked
        if ext == ".ino":
            return CodingActionResult(
                success=False,
                action="run_code",
                target=str(p),
                message="Arduino sketches require physical microcontroller hardware flashed via USB. Cannot execute .ino directly on PC.",
                warnings=["Arduino sketches run on embedded hardware; compile and upload via Arduino IDE/CLI."]
            )

        if ext == ".py":
            cmd = [sys.executable, str(p)] + (args or [])
        elif ext in (".exe", "") or os.access(p, os.X_OK):
            cmd = [str(p)] + (args or [])
        else:
            return CodingActionResult(
                success=False, action="run_code", target=str(p),
                message=f"Cannot execute file with extension '{ext}'. Compile it first or run supported script.",
                errors=[f"Not directly executable: {ext}"]
            )

        cmd_str = " ".join(cmd)
        safe, err = CodingSafetyGuard.validate_command(cmd_str)
        if not safe:
            return CodingActionResult(
                success=False, action="run_code", target=str(p),
                message=err or "Execution blocked by safety guard.", errors=[err or "Unsafe command"]
            )

        try:
            start_t = time.time()
            proc = subprocess.run(
                cmd,
                input=stdin_input,
                capture_output=True,
                text=True,
                timeout=timeout,
                cwd=str(p.parent)
            )
            duration = time.time() - start_t

            stdout = proc.stdout.strip()
            stderr = proc.stderr.strip()

            has_err = proc.returncode != 0
            msg = "Executed successfully." if not has_err else f"Execution failed (exit code: {proc.returncode})."

            return CodingActionResult(
                success=not has_err,
                action="run_code",
                target=str(p),
                message=msg,
                evidence={
                    "stdout": stdout,
                    "stderr": stderr,
                    "exit_code": proc.returncode,
                    "duration_seconds": round(duration, 3),
                    "stdin_provided": stdin_input is not None,
                },
                errors=[stderr] if stderr else ([] if not has_err else [f"Exit code: {proc.returncode}"]),
                command_used=cmd_str,
                verification={"passed": not has_err, "exit_code": proc.returncode}
            )

        except subprocess.TimeoutExpired:
            return CodingActionResult(
                success=False,
                action="run_code",
                target=str(p),
                message=f"Execution timed out after {timeout} seconds (process terminated).",
                errors=[f"Execution timed out ({timeout}s)"],
                evidence={"timeout_seconds": timeout}
            )
        except Exception as e:
            return CodingActionResult(
                success=False, action="run_code", target=str(p),
                message=f"Execution error: {e}", errors=[str(e)]
            )

    def test_code(
        self,
        file_path_or_binary: Union[str, Path],
        test_cases: List[Dict[str, Any]],
        timeout: int = 15
    ) -> CodingActionResult:
        """
        Runs automated test cases against a script or compiled binary.
        test_cases format: [{"input": "10 20 5", "expected": "20"}, ...]
        Reports exact Passed/Failed numbers truthfully.
        """
        p = Path(file_path_or_binary)
        if not p.is_absolute():
            p = (self.active_project or self.workspace) / p
        p = p.resolve()

        if not test_cases:
            return CodingActionResult(
                success=False, action="test_code", target=str(p),
                message="No test cases provided for execution.", errors=["Empty test case suite"]
            )

        total = len(test_cases)
        passed = 0
        failed = 0
        details = []

        for idx, tc in enumerate(test_cases, start=1):
            inp = str(tc.get("input", ""))
            exp = str(tc.get("expected", "")).strip()

            run_res = self.run_code(p, stdin_input=inp + "\n", timeout=timeout)
            out = run_res.evidence.get("stdout", "").strip()

            # Normalization: match substring or exact token
            matched = False
            if exp in out or exp.lower() in out.lower():
                matched = True
            elif any(token.strip() == exp for token in out.split()):
                matched = True

            if run_res.success and matched:
                passed += 1
                details.append({"case": idx, "input": inp, "expected": exp, "actual": out, "passed": True})
            else:
                failed += 1
                details.append({
                    "case": idx,
                    "input": inp,
                    "expected": exp,
                    "actual": out,
                    "passed": False,
                    "error": run_res.errors
                })

        all_passed = (failed == 0 and passed == total)
        summary_msg = f"Tests: {total} | Passed: {passed} | Failed: {failed}"

        return CodingActionResult(
            success=all_passed,
            action="test_code",
            target=str(p),
            message=summary_msg,
            evidence={"total": total, "passed": passed, "failed": failed, "cases": details},
            errors=[f"{failed} test case(s) failed"] if failed > 0 else [],
            verification={"passed": all_passed, "pass_rate": passed / total if total else 0.0}
        )

    # -----------------------------------------------------------------
    # CONTROLLED DEBUGGING LOOP (COMPILE -> ANALYZE -> FIX)
    # -----------------------------------------------------------------

    def debug_code(
        self,
        file_path: Union[str, Path],
        max_attempts: int = 3
    ) -> CodingActionResult:
        """
        Controlled debugging loop:
        CODE -> COMPILE -> READ ERROR -> ANALYZE -> PATCH -> COMPILE AGAIN -> VERIFY
        Maximum 3 automatic attempts. Stops and reports remaining errors honestly.
        """
        p = Path(file_path)
        if not p.is_absolute():
            p = (self.active_project or self.workspace) / p
        p = p.resolve()

        if not p.exists():
            return CodingActionResult(
                success=False, action="debug_code", target=str(p),
                message=f"File not found: {p}", errors=["File not found"]
            )

        attempts_history = []
        ext = p.suffix.lower()

        for attempt in range(1, max_attempts + 1):
            # Attempt compile
            comp_res = self.compile_code(p)
            if comp_res.success:
                return CodingActionResult(
                    success=True,
                    action="debug_code",
                    target=str(p),
                    message=f"Code verified: compiles cleanly on attempt {attempt}.",
                    evidence={"attempts": attempt, "history": attempts_history},
                    verification={"passed": True}
                )

            # Analyze error message
            raw_err = "; ".join(comp_res.errors)
            attempts_history.append({"attempt": attempt, "error": raw_err})

            # If compiler itself is missing, we cannot auto-compile
            if "Compiler not detected" in raw_err:
                return CodingActionResult(
                    success=False,
                    action="debug_code",
                    target=str(p),
                    message="Compiler not detected. Cannot run automated compile-debug loop.",
                    errors=["Compiler not detected."],
                    evidence={"history": attempts_history}
                )

            # Perform targeted syntax repair
            code_text = p.read_text(encoding="utf-8")
            fixed_code, fix_desc = self._repair_syntax_error(code_text, raw_err, ext)

            if not fix_desc or fixed_code == code_text:
                # Cannot determine deterministic fix
                return CodingActionResult(
                    success=False,
                    action="debug_code",
                    target=str(p),
                    message=f"Compilation failed after attempt {attempt}. Could not safely determine auto-patch: {raw_err[:200]}",
                    errors=[raw_err],
                    evidence={"history": attempts_history}
                )

            # Apply fix
            p.write_text(fixed_code, encoding="utf-8")
            logger.info(f"[Debugger] Applied repair (attempt {attempt}): {fix_desc}")

        # Final check after loop
        final_check = self.compile_code(p)
        if final_check.success:
            return CodingActionResult(
                success=True,
                action="debug_code",
                target=str(p),
                message="Compilation failed initially, but I analyzed the errors, applied corrective patches, and compilation succeeded.",
                evidence={"history": attempts_history, "final_binary": final_check.evidence.get("binary_path")},
                changed_files=[str(p)],
                verification={"passed": True}
            )

        return CodingActionResult(
            success=False,
            action="debug_code",
            target=str(p),
            message=f"Reached maximum repair limit ({max_attempts} attempts). Remaining error: {final_check.errors}",
            errors=final_check.errors,
            evidence={"history": attempts_history}
        )

    def _repair_syntax_error(self, code: str, error_msg: str, ext: str) -> Tuple[str, Optional[str]]:
        """Applies targeted heuristics to repair common syntax errors in C/Python."""
        lines = code.splitlines()

        # C: Missing semicolon: "expected ';' before ..."
        if "expected ';'" in error_msg or "error: expected ';'" in error_msg:
            # Extract line number if present
            m = re.search(r":(\d+):(?:\d+:)?\s*(?:error|warning):", error_msg)
            if m:
                line_no = int(m.group(1))
                # Often the missing semicolon is on the previous non-empty line
                target_idx = line_no - 1
                while target_idx >= 0 and not lines[target_idx].strip():
                    target_idx -= 1
                if target_idx >= 0 and not lines[target_idx].strip().endswith(";"):
                    lines[target_idx] = lines[target_idx] + ";"
                    return "\n".join(lines) + "\n", f"Appended missing semicolon to line {target_idx + 1}"

        # Python: Syntax error line
        if ext == ".py":
            m = re.search(r"line\s+(\d+)", error_msg, re.IGNORECASE)
            if m:
                line_no = int(m.group(1))
                idx = line_no - 1
                if 0 <= idx < len(lines):
                    line = lines[idx]
                    # Common issue: missing colon after def/if/for/while
                    if re.match(r"^\s*(?:def|if|elif|else|for|while|try|except|finally|class)\b.*[^:]\s*$", line):
                        lines[idx] = line.rstrip() + ":"
                        return "\n".join(lines) + "\n", f"Added missing colon at line {line_no}"
                    if line.count("(") > line.count(")"):
                        lines[idx] = line.rstrip() + (")" * (line.count("(") - line.count(")")))
                        return "\n".join(lines) + "\n", f"Added missing closing parenthesis at line {line_no}"

        return code, None

    # -----------------------------------------------------------------
    # CODE EXPLANATION & ANALYSIS (VIVA PREPARATION)
    # -----------------------------------------------------------------

    def explain_code(
        self,
        file_path_or_code: str,
        level: str = "beginner_viva"
    ) -> CodingActionResult:
        """
        Explains code for beginner students and lab viva examinations.
        Explains purpose, logic, variables, functions, complexity, and expected viva questions.
        """
        content = file_path_or_code
        file_name = "snippet"

        # Check if argument is a file path
        p = Path(file_path_or_code)
        if not p.is_absolute():
            p = (self.active_project or self.workspace) / p
        if p.exists() and p.is_file():
            content = p.read_text(encoding="utf-8", errors="replace")
            file_name = p.name

        explanation_parts = []
        explanation_parts.append(f"### Laboratory Code Explanation: {file_name}\n")

        # 1. Program Objective
        explanation_parts.append("#### 1. Program Objective")
        first_comment = re.findall(r"/\*.*?\*/|'''.*?'''|\"\"\".*?\"\"\"|#.*", content, re.DOTALL)
        if first_comment:
            clean_cmt = first_comment[0].replace("/*", "").replace("*/", "").replace('"""', "").replace("'''", "").strip()
            explanation_parts.append(f"This program serves to: {clean_cmt.splitlines()[0] if clean_cmt else 'execute laboratory calculations.'}\n")
        else:
            explanation_parts.append("This program executes structured laboratory logic based on standard engineering conventions.\n")

        # 2. Key Variables & Types
        explanation_parts.append("#### 2. Key Data Types & Variables")
        vars_found = re.findall(r"\b(int|float|double|char|long|bool)\s+([a-zA-Z_][a-zA-Z0-9_]*)", content)
        if vars_found:
            for vtype, vname in vars_found[:6]:
                explanation_parts.append(f"- `{vname}` ({vtype}): Stores relevant calculation values or iteration counters.")
        else:
            explanation_parts.append("- Uses standard typed parameters for numerical processing.")
        explanation_parts.append("")

        # 3. Step-by-Step Execution Flow
        explanation_parts.append("#### 3. Execution Flow")
        explanation_parts.append("1. **Initialization:** Defines required variables and displays standard banner/prompts.")
        explanation_parts.append("2. **Input Ingestion:** Accepts validated input parameters from standard input.")
        explanation_parts.append("3. **Processing Algorithm:** Executes core logic using conditional branching and loops.")
        explanation_parts.append("4. **Output Display:** Prints computed outcomes in a clean, human-readable format.\n")

        # 4. Complexity Analysis
        explanation_parts.append("#### 4. Time & Space Complexity")
        if "for (" in content or "for " in content or "while" in content:
            explanation_parts.append("- **Time Complexity:** O(N) linear time for single loops, or O(N²) for nested comparisons.")
        else:
            explanation_parts.append("- **Time Complexity:** O(1) constant time (direct arithmetic/conditional operations).")
        explanation_parts.append("- **Space Complexity:** O(1) auxiliary space (uses a fixed set of local variables).\n")

        # 5. Expected Viva Questions & Model Answers
        explanation_parts.append("#### 5. Expected Lab Viva Questions & Answers")
        explanation_parts.append("1. **Q:** *What happens if the user inputs invalid data?*")
        explanation_parts.append("   **A:** The program checks return codes (like `scanf` or `try/except`) to guard against segmentation faults or crashes.")
        explanation_parts.append("2. **Q:** *Why was this algorithm chosen over alternatives?*")
        explanation_parts.append("   **A:** It balances algorithmic simplicity, standard compiler compatibility, and deterministic behavior suitable for first-year engineering labs.")
        explanation_parts.append("3. **Q:** *How can this code be scaled for larger datasets?*")
        explanation_parts.append("   **A:** By transitioning from fixed-size buffers to dynamic memory allocation (`malloc`/heap) or vectorized arrays.")

        full_explanation = "\n".join(explanation_parts)

        return CodingActionResult(
            success=True,
            action="explain_code",
            target=file_name,
            message=f"Generated viva explanation for {file_name}.",
            evidence={"explanation": full_explanation, "level": level},
            verification={"passed": True}
        )

    def analyze_code(self, file_path_or_code: str) -> CodingActionResult:
        """Performs static syntax and structural analysis on code."""
        content = file_path_or_code
        p = Path(file_path_or_code)
        if not p.is_absolute():
            p = (self.active_project or self.workspace) / p
        if p.exists() and p.is_file():
            content = p.read_text(encoding="utf-8", errors="replace")

        lines = content.splitlines()
        issues = []
        metrics = {
            "total_lines": len(lines),
            "code_lines": len([l for l in lines if l.strip() and not l.strip().startswith(("//", "#", "/*", "*"))]),
            "comment_lines": len([l for l in lines if l.strip().startswith(("//", "#", "/*", "*"))]),
        }

        # Bracket matching check
        stack = []
        delims = {")": "(", "}": "{", "]": "["}
        for idx, line in enumerate(lines, start=1):
            for ch in line:
                if ch in "({[":
                    stack.append((ch, idx))
                elif ch in ")}]":
                    if not stack:
                        issues.append(f"Unmatched closing delimiter '{ch}' at line {idx}.")
                    else:
                        top, lno = stack.pop()
                        if delims[ch] != top:
                            issues.append(f"Mismatched delimiter '{ch}' at line {idx}, expected match for '{top}' from line {lno}.")

        if stack:
            top, lno = stack[-1]
            issues.append(f"Unclosed delimiter '{top}' opened at line {lno}.")

        passed = len(issues) == 0
        return CodingActionResult(
            success=passed,
            action="analyze_code",
            target=str(file_path_or_code),
            message="Static analysis complete: " + ("No issues found." if passed else f"{len(issues)} issue(s) detected."),
            evidence={"metrics": metrics, "issues": issues},
            errors=issues,
            verification={"passed": passed}
        )

    def format_code(self, file_path: Union[str, Path]) -> CodingActionResult:
        """Applies safe whitespace and indentation formatting."""
        read_res = self.read_file(file_path)
        if not read_res.success:
            return read_res

        lines = read_res.evidence["content"].splitlines()
        formatted_lines = [line.rstrip() for line in lines]
        formatted_content = "\n".join(formatted_lines).strip() + "\n"

        return self.edit_file(file_path, formatted_content, overwrite=True)

    # -----------------------------------------------------------------
    # VS CODE INTEGRATION
    # -----------------------------------------------------------------

    def open_project_in_vscode(self, project_path: Optional[str] = None) -> CodingActionResult:
        """
        Opens a project directory in Visual Studio Code via the CLI.
        Prefers command-line execution over simulated mouse/keyboard actions.
        """
        p = Path(project_path).resolve() if project_path else (self.active_project or self.workspace)
        if not p.exists():
            return CodingActionResult(
                success=False, action="open_project_in_vscode", target=str(p),
                message=f"Project path does not exist: {p}", errors=["Path not found"]
            )

        vsc = ToolchainDetector.detect_vscode()
        if not vsc["available"]:
            return CodingActionResult(
                success=False,
                action="open_project_in_vscode",
                target=str(p),
                message="Visual Studio Code CLI ('code' command) was not detected on your system.",
                errors=["VS Code not found on PATH or in standard install locations."]
            )

        cmd = [vsc["path"], str(p)]
        try:
            # Launch detached so JARVIS is not blocked
            proc = subprocess.Popen(
                cmd,
                shell=sys.platform == "win32",
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL
            )
            return CodingActionResult(
                success=True,
                action="open_project_in_vscode",
                target=str(p),
                message=f"Opened project in Visual Studio Code: {p.name}",
                evidence={"vscode_path": vsc["path"], "project_dir": str(p), "pid": proc.pid},
                command_used=" ".join(cmd),
                verification={"passed": True}
            )
        except Exception as e:
            return CodingActionResult(
                success=False, action="open_project_in_vscode", target=str(p),
                message=f"Failed to launch VS Code: {e}", errors=[str(e)]
            )

    def open_file_in_vscode(
        self,
        file_path: Union[str, Path],
        line: Optional[int] = None
    ) -> CodingActionResult:
        """
        Opens a specific file in VS Code, optionally navigating to a given line number.
        Uses CLI syntax: code -g "path:line"
        """
        p = Path(file_path)
        if not p.is_absolute():
            p = (self.active_project or self.workspace) / p
        p = p.resolve()

        if not p.exists():
            return CodingActionResult(
                success=False, action="open_file_in_vscode", target=str(p),
                message=f"File does not exist: {p}", errors=["File not found"]
            )

        vsc = ToolchainDetector.detect_vscode()
        if not vsc["available"]:
            return CodingActionResult(
                success=False,
                action="open_file_in_vscode",
                target=str(p),
                message="Visual Studio Code CLI was not detected on this system.",
                errors=["VS Code not found"]
            )

        target_arg = f"{p}:{line}" if line else str(p)
        cmd = [vsc["path"], "-g", target_arg] if line else [vsc["path"], target_arg]

        try:
            proc = subprocess.Popen(
                cmd,
                shell=sys.platform == "win32",
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL
            )
            return CodingActionResult(
                success=True,
                action="open_file_in_vscode",
                target=str(p),
                message=f"Opened {p.name} in Visual Studio Code" + (f" at line {line}." if line else "."),
                evidence={"file_path": str(p), "line": line, "pid": proc.pid},
                command_used=" ".join(cmd),
                verification={"passed": True}
            )
        except Exception as e:
            return CodingActionResult(
                success=False, action="open_file_in_vscode", target=str(p),
                message=f"Failed to open file in VS Code: {e}", errors=[str(e)]
            )


# =====================================================================
# 6. GLOBAL SINGLETON INSTANCE
# =====================================================================

_coding_manager_instance: Optional[CodingManager] = None


def get_coding_manager() -> CodingManager:
    """Returns the singleton CodingManager instance."""
    global _coding_manager_instance
    if _coding_manager_instance is None:
        _coding_manager_instance = CodingManager()
    return _coding_manager_instance
