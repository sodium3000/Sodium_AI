"""
run_ocean_benchmark.py — Standalone Runner for Phase 6 Primary Ocean Presentation Benchmark

Target User Request:
"JARVIS, create a 6-slide PowerPoint about the ocean with neat headers, concise text, relevant pictures, and a clean professional design."

Executes:
Intent → Plan → Execute → Verify → Truthful Report
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

# Add project root to sys.path
PROJECT_ROOT = Path(__file__).resolve().parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

# Ensure console encoding safety on Windows
try:
    if sys.stdout and hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

from agent.task_orchestrator import get_task_orchestrator
from actions.presentation_engine import get_presentation_manager


def main():
    print("=" * 70)
    print("[BENCHMARK] JARVIS / SODIUM - PHASE 6 PRIMARY BENCHMARK")
    print("Goal: 6-Slide Professional Ocean Presentation")
    print("=" * 70)

    prompt = (
        "JARVIS, create a 6-slide PowerPoint about the ocean with neat headers, "
        "concise text, relevant pictures, and a clean professional design."
    )

    print(f"\n[USER PROMPT]: \"{prompt}\"\n")

    def _speak(msg):
        print(f"\n[ASSISTANT SPEECH]: {msg}")

    def _log(msg):
        print(f"[SYSTEM LOG]: {msg}")

    t0 = time.time()
    orchestrator = get_task_orchestrator()
    result = orchestrator.run_task(
        user_request=prompt,
        speak_cb=_speak,
        log_cb=_log,
        allow_network=True,
    )
    duration = round(time.time() - t0, 2)

    print("\n" + "=" * 70)
    print("BENCHMARK EXECUTION SUMMARY")
    print("=" * 70)
    print(f"Success Status    : {'PASSED [OK]' if result.get('success') else 'FAILED [FAIL]'}")
    print(f"Total Duration    : {duration} seconds")
    print(f"Output File Path  : {result.get('file_path')}")
    print(f"Slide Count       : {result.get('slide_count')}")
    print(f"Images Inserted   : {result.get('images_count')}")
    print(f"File Size         : {result.get('file_size_kb')} KB")
    
    ver = result.get("verification", {})
    print(f"Verification Score: {ver.get('score', 0.0)} / 1.0")
    print(f"Summary Statement : {ver.get('summary', 'N/A')}")
    
    if ver.get("checks"):
        print("\nVerification Checks:")
        for check, val in ver.get("checks", {}).items():
            print(f"  - {check:<22}: {'PASS [OK]' if val else 'FAIL [FAIL]'}")

    if result.get("success") and result.get("file_path"):
        pptx_path = result.get("file_path")
        print("\nOpening generated presentation in Microsoft PowerPoint...")
        mgr = get_presentation_manager()
        open_res = mgr.open_in_powerpoint(pptx_path)
        print(f"PowerPoint Status : {open_res.get('message', open_res.get('error'))}")

    print("=" * 70)
    return 0 if result.get("success") else 1


if __name__ == "__main__":
    sys.exit(main())
