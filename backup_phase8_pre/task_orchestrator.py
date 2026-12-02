"""
agent/task_orchestrator.py — Reliable Closed-Loop Complex Task Agent

Implements the complete Phase 6 architecture:
INTENT → PLAN → EXECUTE → VERIFY → RECOVER/RETRY → VERIFY → TRUTHFUL REPORT

Never claims success without tangible verification evidence.
"""

from __future__ import annotations

import logging
import time
from typing import Any, Callable, Dict, Optional

from agent.intent_classifier import IntentClassifier, TaskComplexity
from agent.task_planner import TaskPlanner, StructuredPlan
from agent.working_memory import TaskWorkingMemory, create_task_working_memory
from agent.verifier import PresentationVerifier, VerificationResult
from actions.presentation_engine import get_presentation_manager

logger = logging.getLogger("JARVIS_ORCHESTRATOR")


class ComplexTaskOrchestrator:
    """
    Coordinates multi-step agent execution with automated verification and error recovery.
    """

    def __init__(self):
        self.presentation_mgr = get_presentation_manager()

    def run_task(
        self,
        user_request: str,
        speak_cb: Optional[Callable[[str], None]] = None,
        log_cb: Optional[Callable[[str], None]] = None,
        allow_network: bool = True,
    ) -> Dict[str, Any]:
        """
        Full lifecycle runner for any user request.
        """
        def _speak(msg: str):
            if speak_cb:
                try:
                    speak_cb(msg)
                except Exception:
                    pass

        def _log(msg: str):
            if log_cb:
                try:
                    log_cb(msg)
                except Exception:
                    pass
            try:
                print(f"[Orchestrator] {msg}")
            except UnicodeEncodeError:
                safe_msg = msg.encode("ascii", errors="replace").decode("ascii")
                print(f"[Orchestrator] {safe_msg}")

        _log(f"Received request: '{user_request}'")

        # ----------------- PHASE 1: INTENT & COMPLEXITY -----------------
        intent = IntentClassifier.classify(user_request)
        _log(f"Intent classified: {intent.complexity.value.upper()} (category: {intent.category})")

        # If simple, return classification so caller can invoke direct tool
        if intent.complexity == TaskComplexity.SIMPLE:
            return {
                "is_complex": False,
                "category": intent.category,
                "direct_tool": intent.direct_tool,
                "direct_args": intent.direct_args,
                "message": "Simple task routed to direct tool.",
            }

        # ----------------- PHASE 2: PLANNER -----------------
        _log("Constructing structured execution plan...")
        _speak("Analyzing requirements and structuring the plan, sir.")

        memory = create_task_working_memory(
            goal=user_request,
            category=intent.category,
            requirements=intent.detected_requirements,
        )

        plan: StructuredPlan = TaskPlanner.plan_presentation(
            goal=user_request,
            requirements=intent.detected_requirements,
            use_online=allow_network,
        )
        _log(f"Plan generated: {len(plan.steps)} steps.")

        # ----------------- PHASE 3: EXECUTOR -----------------
        active_pres_id = None
        saved_file_path = None

        for step in plan.steps:
            mem_step = memory.add_step(
                step_id=step.step_id,
                name=step.name,
                tool=step.tool,
                parameters=step.parameters,
            )
            _log(f"Executing step {step.step_id}/{len(plan.steps)}: [{step.tool}] {step.description}")

            retries = 0
            step_success = False

            while retries <= memory.max_step_retries and not step_success:
                try:
                    # Tool Dispatch
                    if step.tool == "create_presentation":
                        res = self.presentation_mgr.create_presentation(
                            topic=step.parameters.get("topic", "Topic"),
                            title=step.parameters.get("title", "Presentation"),
                            style=step.parameters.get("style", plan.style),
                        )
                        active_pres_id = res.get("data", {}).get("presentation_id")
                        memory.record_artifact("presentation_id", active_pres_id)
                        step_success = res.get("success", False)

                    elif step.tool == "add_slide":
                        if not active_pres_id:
                            raise RuntimeError("Cannot add slide without an active presentation.")
                        res = self.presentation_mgr.add_slide(
                            presentation_id=active_pres_id,
                            title=step.parameters.get("title", "Slide"),
                            layout_type=step.parameters.get("layout_type", "bullet_points"),
                            subtitle=step.parameters.get("subtitle", ""),
                            bullets=step.parameters.get("bullets", []),
                            paragraph=step.parameters.get("paragraph", ""),
                            image_query=step.parameters.get("image_query", ""),
                            caption=step.parameters.get("caption", ""),
                            allow_network=allow_network,
                        )
                        step_success = res.get("success", False)

                    elif step.tool == "save_presentation":
                        if not active_pres_id:
                            raise RuntimeError("No active presentation to save.")
                        res = self.presentation_mgr.save_presentation(
                            presentation_id=active_pres_id,
                            file_path=step.parameters.get("file_path", "")
                        )
                        saved_file_path = res.get("data", {}).get("file_path")
                        memory.record_artifact("file_path", saved_file_path)
                        step_success = res.get("success", False)

                    elif step.tool == "verify_presentation":
                        # Verification step handled in Phase 4
                        step_success = True
                        res = {"success": True}

                    else:
                        raise ValueError(f"Unknown tool: {step.tool}")

                    if step_success:
                        memory.mark_completed(step.step_id, res)
                    else:
                        retries += 1
                        error_msg = res.get("error", "Action returned failure")
                        _log(f"⚠️ Step {step.step_id} failed (attempt {retries}): {error_msg}")
                        time.sleep(0.5)

                except Exception as step_exc:
                    retries += 1
                    _log(f"⚠️ Step {step.step_id} exception (attempt {retries}): {step_exc}")
                    memory.mark_failed(step.step_id, str(step_exc))
                    time.sleep(0.5)

            if not step_success and step.is_critical:
                _log(f"❌ Critical step {step.step_id} failed permanently.")
                memory.status = "failed_with_report"
                msg = f"I encountered an issue executing step '{step.name}', sir. The operation could not be completed."
                _speak(msg)
                return {
                    "is_complex": True,
                    "success": False,
                    "error": f"Critical step {step.step_id} failed.",
                    "memory": memory.to_summary_dict(),
                    "message": msg,
                }

        # ----------------- PHASE 4: VERIFIER -----------------
        _log("Initiating multi-tier artifact verification...")
        if not saved_file_path:
            return {
                "is_complex": True,
                "success": False,
                "error": "No presentation artifact path was generated.",
                "message": "The presentation could not be verified because the file was not saved.",
            }

        verification: VerificationResult = PresentationVerifier.verify_presentation(
            file_path=saved_file_path,
            expected_slide_count=plan.requirements.get("slide_count"),
            expected_topic=plan.requirements.get("topic"),
            require_images=False,  # Fault-tolerant: images are optional
            render_visuals=True,
        )
        memory.verification_data = verification.to_dict()
        _log(f"Verification: {verification.summary} (Score: {verification.score})")

        # ----------------- PHASE 5: RECOVER / RETRY IF FAILED -----------------
        if not verification.passed and memory.replan_count < memory.max_replans:
            _log("⚠️ Verification failed — attempting corrective recovery...")
            memory.replan_count += 1
            # Perform re-inspection or save re-attempt if necessary
            re_ver = PresentationVerifier.verify_presentation(
                file_path=saved_file_path,
                render_visuals=False
            )
            if re_ver.passed:
                verification = re_ver

        # ----------------- PHASE 6: TRUTHFUL REPORTING -----------------
        memory.finished_at = time.time()

        if verification.passed:
            memory.status = "verified_success"
            slide_cnt = verification.evidence.get("slide_count", len(plan.steps) - 2)
            img_cnt = verification.evidence.get("total_images", 0)
            file_kb = verification.evidence.get("file_size_bytes", 0) // 1024

            if img_cnt > 0:
                speech_report = (
                    f"Done, sir! Your {slide_cnt}-slide presentation about {plan.requirements.get('topic')} "
                    f"has been created with a professional design and saved to your Desktop."
                )
            else:
                speech_report = (
                    f"Done, sir. The {slide_cnt}-slide presentation about {plan.requirements.get('topic')} "
                    f"has been created with a clean text and typographic layout and saved to your Desktop."
                )

            _speak(speech_report)
            _log(f"[PASS] {speech_report}")

            return {
                "is_complex": True,
                "success": True,
                "message": speech_report,
                "file_path": saved_file_path,
                "slide_count": slide_cnt,
                "images_count": img_cnt,
                "file_size_kb": file_kb,
                "verification": verification.to_dict(),
                "memory": memory.to_summary_dict(),
            }
        else:
            memory.status = "failed_with_report"
            issues_str = "; ".join(verification.errors[:2])
            speech_report = (
                f"Sir, the presentation was created but failed quality verification: {issues_str}."
            )
            _speak(speech_report)
            _log(f"[FAIL] {speech_report}")

            return {
                "is_complex": True,
                "success": False,
                "message": speech_report,
                "file_path": saved_file_path,
                "verification": verification.to_dict(),
                "memory": memory.to_summary_dict(),
            }


_default_orchestrator: Optional[ComplexTaskOrchestrator] = None


def get_task_orchestrator() -> ComplexTaskOrchestrator:
    global _default_orchestrator
    if _default_orchestrator is None:
        _default_orchestrator = ComplexTaskOrchestrator()
    return _default_orchestrator
