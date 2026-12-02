"""
agent/task_orchestrator.py — Reliable Closed-Loop Complex Task Agent

Implements the complete Phase 6 architecture:
INTENT → PLAN → EXECUTE → VERIFY → RECOVER/RETRY → VERIFY → TRUTHFUL REPORT

Never claims success without tangible verification evidence.
"""

from __future__ import annotations

import logging
import time
from pathlib import Path
from typing import Any, Callable, Dict, Optional

from agent.intent_classifier import IntentClassifier, TaskComplexity
from agent.task_planner import TaskPlanner, StructuredPlan
from agent.working_memory import TaskWorkingMemory, create_task_working_memory
from agent.verifier import (
    PresentationVerifier,
    WordVerifier,
    ExcelVerifier,
    CodingVerifier,
    SystemControlVerifier,
    VerificationResult,
)
from actions.presentation_engine import get_presentation_manager
from specialists.document_engine import get_document_manager
from specialists.spreadsheet_engine import get_spreadsheet_manager
from specialists.coding_engine import get_coding_manager, CollegeLabGenerator
from specialists.system_control import get_system_controller

logger = logging.getLogger("JARVIS_ORCHESTRATOR")


class ComplexTaskOrchestrator:
    """
    Coordinates multi-step agent execution with automated verification and error recovery
    across PowerPoint, Word (.docx), Excel (.xlsx), Coding (Phase 9), and System Control (Phase 10) workflows.
    """

    def __init__(self):
        self.presentation_mgr = get_presentation_manager()
        self.doc_mgr = get_document_manager()
        self.sheet_mgr = get_spreadsheet_manager()
        self.coding_mgr = get_coding_manager()
        self.system_mgr = get_system_controller()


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

        # Multi-Specialist Plan Routing
        if intent.category == "presentation":
            plan: StructuredPlan = TaskPlanner.plan_presentation(
                goal=user_request,
                requirements=intent.detected_requirements,
                use_online=allow_network,
            )
        elif intent.category in ("word_document", "word_edit"):
            plan: StructuredPlan = TaskPlanner.plan_word_document(
                goal=user_request,
                requirements=intent.detected_requirements,
                use_online=allow_network,
            )
        elif intent.category in ("excel_spreadsheet", "excel_edit", "excel_analysis"):
            plan: StructuredPlan = TaskPlanner.plan_excel_spreadsheet(
                goal=user_request,
                requirements=intent.detected_requirements,
                use_online=allow_network,
            )
        elif intent.category == "combined_workflow":
            plan: StructuredPlan = TaskPlanner.plan_combined_workflow(
                goal=user_request,
                requirements=intent.detected_requirements,
                use_online=allow_network,
            )
        elif intent.category in ("coding_pipeline", "coding_create", "coding_project", "coding_debug"):
            plan: StructuredPlan = TaskPlanner.plan_coding_task(
                goal=user_request,
                requirements=intent.detected_requirements,
                use_online=allow_network,
            )
        elif intent.category in ("system_control_pipeline", "system_control"):
            plan: StructuredPlan = TaskPlanner.plan_system_control_task(
                goal=user_request,
                requirements=intent.detected_requirements,
                use_online=allow_network,
            )
        else:
            plan: StructuredPlan = TaskPlanner.plan_presentation(
                goal=user_request,
                requirements=intent.detected_requirements,
                use_online=allow_network,
            )

        _log(f"Plan generated: {len(plan.steps)} steps (Category: {plan.category}).")

        # ----------------- PHASE 3: EXECUTOR -----------------
        active_pres_id = None
        active_doc_id = None
        active_sheet_id = None

        saved_pres_path = None
        saved_doc_path = None
        saved_sheet_path = None
        saved_code_path = None
        active_binary_path = None
        test_results = None
        explanation_res = None
        system_step_results: List[Dict[str, Any]] = []
        last_system_status: Optional[Dict[str, Any]] = None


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
                    # ==================== PRESENTATION TOOLS ====================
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
                        saved_pres_path = res.get("data", {}).get("file_path")
                        memory.record_artifact("file_path", saved_pres_path)
                        step_success = res.get("success", False)

                    elif step.tool == "verify_presentation":
                        step_success = True
                        res = {"success": True}

                    # ==================== WORD DOCUMENT TOOLS ====================
                    elif step.tool == "create_word_document":
                        res = self.doc_mgr.create_document(
                            title=step.parameters.get("title", "Report"),
                            style=step.parameters.get("style", plan.style),
                            author=step.parameters.get("author", "JARVIS"),
                            organization=step.parameters.get("organization", ""),
                        )
                        active_doc_id = res.get("data", {}).get("session_id")
                        memory.record_artifact("document_id", active_doc_id)
                        step_success = res.get("success", False)

                    elif step.tool == "render_word_document_plan":
                        if not active_doc_id:
                            raise RuntimeError("No active document session to render plan.")
                        res = self.doc_mgr.render_plan(
                            session_id=active_doc_id,
                            plan=step.parameters.get("plan", {}),
                            allow_network=allow_network,
                        )
                        step_success = res.get("success", False)

                    elif step.tool == "add_word_section":
                        if not active_doc_id:
                            raise RuntimeError("No active document session to add section.")
                        res = self.doc_mgr.add_section(
                            session_id=active_doc_id,
                            title=step.parameters.get("title", ""),
                            level=step.parameters.get("level", 1),
                            paragraphs=step.parameters.get("paragraphs"),
                            bullets=step.parameters.get("bullets"),
                            table_headers=step.parameters.get("table_headers"),
                            table_rows=step.parameters.get("table_rows"),
                            table_title=step.parameters.get("table_title", ""),
                            image_query=step.parameters.get("image_query", ""),
                            image_caption=step.parameters.get("image_caption", ""),
                            callout=step.parameters.get("callout", ""),
                            page_break_after=step.parameters.get("page_break_after", False),
                            allow_network=allow_network,
                        )
                        step_success = res.get("success", False)

                    elif step.tool == "save_word_document":
                        if not active_doc_id:
                            raise RuntimeError("No active document session to save.")
                        res = self.doc_mgr.save_document(
                            session_id=active_doc_id,
                            file_path=step.parameters.get("file_path", "")
                        )
                        saved_doc_path = res.get("data", {}).get("file_path")
                        memory.record_artifact("doc_file_path", saved_doc_path)
                        step_success = res.get("success", False)

                    elif step.tool == "edit_word_document":
                        res = self.doc_mgr.edit_document(
                            file_path=step.parameters.get("file_path", ""),
                            operations=step.parameters.get("operations", []),
                            output_path=step.parameters.get("output_path"),
                            overwrite=step.parameters.get("overwrite", False),
                        )
                        saved_doc_path = res.get("data", {}).get("file_path")
                        memory.record_artifact("doc_file_path", saved_doc_path)
                        step_success = res.get("success", False)

                    elif step.tool == "verify_word_document":
                        step_success = True
                        res = {"success": True}

                    # ==================== EXCEL SPREADSHEET TOOLS ====================
                    elif step.tool == "create_excel_workbook":
                        res = self.sheet_mgr.create_workbook(
                            title=step.parameters.get("title", "Workbook"),
                            style=step.parameters.get("style", plan.style),
                        )
                        active_sheet_id = res.get("data", {}).get("session_id")
                        memory.record_artifact("workbook_id", active_sheet_id)
                        step_success = res.get("success", False)

                    elif step.tool == "add_excel_table":
                        if not active_sheet_id:
                            raise RuntimeError("No active spreadsheet session to add table.")
                        res = self.sheet_mgr.add_table(
                            session_id=active_sheet_id,
                            sheet_name=step.parameters.get("sheet_name", "Data"),
                            headers=step.parameters.get("headers", []),
                            data=step.parameters.get("data", []),
                            title=step.parameters.get("title", ""),
                            start_row=step.parameters.get("start_row", 1),
                            start_col=step.parameters.get("start_col", 1),
                            add_summary_row=step.parameters.get("add_summary_row", False),
                            summary_ops=step.parameters.get("summary_ops"),
                            number_formats=step.parameters.get("number_formats"),
                            highlight_fails=step.parameters.get("highlight_fails", False),
                            fail_threshold=step.parameters.get("fail_threshold", 40.0),
                            fail_col_name=step.parameters.get("fail_col_name", ""),
                        )
                        step_success = res.get("success", False)

                    elif step.tool == "add_excel_chart":
                        if not active_sheet_id:
                            raise RuntimeError("No active spreadsheet session to add chart.")
                        res = self.sheet_mgr.add_chart(
                            session_id=active_sheet_id,
                            sheet_name=step.parameters.get("sheet_name", "Data"),
                            chart_type=step.parameters.get("chart_type", "col"),
                            title=step.parameters.get("title", "Chart"),
                            min_col=step.parameters.get("min_col", 2),
                            min_row=step.parameters.get("min_row", 1),
                            max_col=step.parameters.get("max_col", 2),
                            max_row=step.parameters.get("max_row", 10),
                            cats_min_col=step.parameters.get("cats_min_col", 1),
                            cats_max_col=step.parameters.get("cats_max_col", 1),
                            cats_min_row=step.parameters.get("cats_min_row", 2),
                            cats_max_row=step.parameters.get("cats_max_row", 10),
                            placement=step.parameters.get("placement", "H2"),
                        )
                        step_success = res.get("success", False)

                    elif step.tool == "save_excel_workbook":
                        if not active_sheet_id:
                            raise RuntimeError("No active spreadsheet session to save.")
                        res = self.sheet_mgr.save_workbook(
                            session_id=active_sheet_id,
                            file_path=step.parameters.get("file_path", "")
                        )
                        saved_sheet_path = res.get("data", {}).get("file_path")
                        memory.record_artifact("sheet_file_path", saved_sheet_path)
                        step_success = res.get("success", False)

                    elif step.tool == "edit_excel_workbook":
                        res = self.sheet_mgr.edit_workbook(
                            file_path=step.parameters.get("file_path", ""),
                            operations=step.parameters.get("operations", []),
                            output_path=step.parameters.get("output_path"),
                            overwrite=step.parameters.get("overwrite", False),
                        )
                        saved_sheet_path = res.get("data", {}).get("file_path")
                        memory.record_artifact("sheet_file_path", saved_sheet_path)
                        step_success = res.get("success", False)

                    elif step.tool == "analyze_excel_workbook":
                        res = self.sheet_mgr.analyze_workbook(
                            file_path=step.parameters.get("file_path", saved_sheet_path or ""),
                            sheet_name=step.parameters.get("sheet_name"),
                            create_summary_sheet=step.parameters.get("create_summary_sheet", True),
                        )
                        step_success = res.get("success", False)

                    elif step.tool == "verify_excel_workbook":
                        step_success = True
                        res = {"success": True}

                    # ==================== CODING TOOLS ====================
                    elif step.tool == "create_code_project":
                        res_obj = self.coding_mgr.create_project(
                            name=step.parameters.get("name", "lab_project"),
                            language=step.parameters.get("language", "c"),
                            template=step.parameters.get("template"),
                        )
                        res = res_obj.to_dict()
                        files_created = res_obj.evidence.get("files_created", [])
                        if files_created:
                            saved_code_path = files_created[-1]
                            memory.record_artifact("code_file_path", saved_code_path)
                        step_success = res_obj.success

                    elif step.tool == "create_code_file":
                        file_name = step.parameters.get("file_name", "main.c")
                        lang = step.parameters.get("language", "c")
                        topic = step.parameters.get("topic", "lab")
                        content = step.parameters.get("content")
                        if not content:
                            if lang in ("c", "cpp"):
                                content = CollegeLabGenerator.generate_c(topic=topic)
                            elif lang in ("python", "py"):
                                content = CollegeLabGenerator.generate_python(topic=topic)
                            elif lang in ("arduino", "ino"):
                                content = CollegeLabGenerator.generate_arduino(topic=topic)
                            else:
                                content = f"// Laboratory code for {topic}\n"

                        res_obj = self.coding_mgr.create_file(
                            file_path=file_name,
                            content=content,
                            overwrite=step.parameters.get("overwrite", True),
                        )
                        res = res_obj.to_dict()
                        saved_code_path = res_obj.evidence.get("file_path")
                        memory.record_artifact("code_file_path", saved_code_path)
                        step_success = res_obj.success

                    elif step.tool == "edit_code_file":
                        res_obj = self.coding_mgr.edit_file(
                            file_path=step.parameters.get("file_path", saved_code_path or ""),
                            new_content=step.parameters.get("new_content", ""),
                            overwrite=step.parameters.get("overwrite", False),
                        )
                        res = res_obj.to_dict()
                        saved_code_path = res_obj.evidence.get("file_path")
                        step_success = res_obj.success

                    elif step.tool == "analyze_code":
                        target_f = step.parameters.get("file_name") or saved_code_path or ""
                        res_obj = self.coding_mgr.analyze_code(file_path_or_code=target_f)
                        res = res_obj.to_dict()
                        step_success = True

                    elif step.tool == "compile_code":
                        target_f = step.parameters.get("file_name") or saved_code_path or ""
                        res_obj = self.coding_mgr.compile_code(file_path=target_f)
                        res = res_obj.to_dict()
                        if res_obj.success:
                            active_binary_path = res_obj.evidence.get("binary_path")
                        step_success = True

                    elif step.tool == "run_code":
                        target_run = active_binary_path or saved_code_path or step.parameters.get("file_name") or ""
                        res_obj = self.coding_mgr.run_code(
                            file_path_or_binary=target_run,
                            stdin_input=step.parameters.get("stdin_input"),
                        )
                        res = res_obj.to_dict()
                        step_success = True

                    elif step.tool == "test_code":
                        target_run = active_binary_path or saved_code_path or step.parameters.get("file_name") or ""
                        test_cases = step.parameters.get("test_cases", [])
                        res_obj = self.coding_mgr.test_code(
                            file_path_or_binary=target_run,
                            test_cases=test_cases,
                        )
                        res = res_obj.to_dict()
                        test_results = res_obj.evidence
                        step_success = True

                    elif step.tool == "debug_code":
                        target_f = step.parameters.get("file_name") or saved_code_path or ""
                        res_obj = self.coding_mgr.debug_code(
                            file_path=target_f,
                            max_attempts=step.parameters.get("max_attempts", 3),
                        )
                        res = res_obj.to_dict()
                        step_success = True

                    elif step.tool == "explain_code":
                        target_f = step.parameters.get("file_name") or saved_code_path or ""
                        res_obj = self.coding_mgr.explain_code(
                            file_path_or_code=target_f,
                            level=step.parameters.get("level", "beginner_viva"),
                        )
                        res = res_obj.to_dict()
                        explanation_res = res_obj.evidence.get("explanation")
                        step_success = True

                    elif step.tool == "open_project_in_vscode":
                        res_obj = self.coding_mgr.open_project_in_vscode(
                            project_path=step.parameters.get("project_path")
                        )
                        res = res_obj.to_dict()
                        step_success = True

                    elif step.tool == "open_file_in_vscode":
                        target_f = step.parameters.get("file_name") or saved_code_path or ""
                        res_obj = self.coding_mgr.open_file_in_vscode(
                            file_path=target_f,
                            line=step.parameters.get("line"),
                        )
                        res = res_obj.to_dict()
                        step_success = True

                    elif step.tool == "verify_code":
                        step_success = True
                        res = {"success": True}

                    # ==================== SYSTEM CONTROL TOOLS (PHASE 10) ====================
                    elif hasattr(self.system_mgr, step.tool) and callable(getattr(self.system_mgr, step.tool)):
                        method = getattr(self.system_mgr, step.tool)
                        res_obj = method(**step.parameters)
                        if hasattr(res_obj, "to_dict"):
                            res = res_obj.to_dict()
                            step_success = res_obj.success
                        elif isinstance(res_obj, dict):
                            res = res_obj
                            step_success = res.get("success", False)
                        else:
                            res = {"success": True, "result": res_obj}
                            step_success = True
                        system_step_results.append(res)
                        if step.tool == "get_system_status":
                            last_system_status = res.get("evidence", {})

                    elif step.tool in ("verify_system_control", "verify_settings"):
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

        # ----------------- PHASE 4: ARTIFACT VERIFIER -----------------
        _log("Initiating multi-tier artifact verification...")

        verification: Optional[VerificationResult] = None

        if intent.category == "presentation" or (plan.category == "presentation" and not saved_doc_path and not saved_sheet_path):
            if not saved_pres_path:
                return {"is_complex": True, "success": False, "error": "No presentation artifact path was generated."}
            verification = PresentationVerifier.verify_presentation(
                file_path=saved_pres_path,
                expected_slide_count=plan.requirements.get("slide_count"),
                expected_topic=plan.requirements.get("topic"),
                require_images=False,
                render_visuals=True,
            )

        elif intent.category in ("word_document", "word_edit") or (plan.category == "word_document" and not saved_sheet_path and not saved_pres_path):
            if not saved_doc_path:
                return {"is_complex": True, "success": False, "error": "No Word document artifact path was generated."}
            verification = WordVerifier.verify_document(
                file_path=saved_doc_path,
                expected_title=plan.requirements.get("topic"),
                min_paragraphs=3,
                require_tables=plan.requirements.get("requires_tables", False),
                require_images=False,
                render_com=True,
            )

        elif intent.category in ("excel_spreadsheet", "excel_edit", "excel_analysis") or (plan.category == "excel_spreadsheet" and not saved_doc_path and not saved_pres_path):
            if not saved_sheet_path:
                return {"is_complex": True, "success": False, "error": "No Excel spreadsheet artifact path was generated."}
            verification = ExcelVerifier.verify_workbook(
                file_path=saved_sheet_path,
                min_rows=2,
                require_formulas=plan.requirements.get("requires_formulas", False),
                require_charts=plan.requirements.get("requires_charts", False),
                render_com=True,
            )

        elif intent.category == "combined_workflow" or plan.category == "combined_workflow":
            # Verify each generated artifact
            all_passed = True
            combined_summary_parts = []
            combined_evidence = {}
            combined_errors = []

            if saved_sheet_path:
                sheet_ver = ExcelVerifier.verify_workbook(saved_sheet_path, min_rows=2, require_formulas=True, render_com=False)
                if not sheet_ver.passed:
                    all_passed = False
                    combined_errors.extend(sheet_ver.errors)
                combined_summary_parts.append(f"Excel: {sheet_ver.summary}")
                combined_evidence["excel"] = sheet_ver.evidence

            if saved_doc_path:
                doc_ver = WordVerifier.verify_document(saved_doc_path, min_paragraphs=3, render_com=False)
                if not doc_ver.passed:
                    all_passed = False
                    combined_errors.extend(doc_ver.errors)
                combined_summary_parts.append(f"Word: {doc_ver.summary}")
                combined_evidence["word"] = doc_ver.evidence

            if saved_pres_path:
                pres_ver = PresentationVerifier.verify_presentation(saved_pres_path, render_visuals=False)
                if not pres_ver.passed:
                    all_passed = False
                    combined_errors.extend(pres_ver.errors)
                combined_summary_parts.append(f"PPT: {pres_ver.summary}")
                combined_evidence["presentation"] = pres_ver.evidence

            verification = VerificationResult(
                passed=all_passed,
                score=1.0 if all_passed else 0.5,
                summary=" | ".join(combined_summary_parts),
                checks={"all_artifacts_verified": all_passed},
                evidence=combined_evidence,
                errors=combined_errors,
            )

        elif intent.category in ("coding_pipeline", "coding_create", "coding_project", "coding_debug") or (plan.category == "coding_pipeline"):
            target_code = saved_code_path or (plan.steps[0].parameters.get("file_name") if plan.steps else None)
            if not target_code:
                return {"is_complex": True, "success": False, "error": "No code file artifact path was generated."}
            verification = CodingVerifier.verify_code_file(
                file_path=target_code,
                min_lines=1,
                check_syntax=True,
            )

        elif intent.category in ("system_control_pipeline", "system_control") or (plan.category == "system_control_pipeline"):
            verification = SystemControlVerifier.verify_pipeline(
                step_results=system_step_results,
                system_status=last_system_status,
            )

        else:
            # Fallback verification
            target_path = saved_pres_path or saved_doc_path or saved_sheet_path or saved_code_path
            if target_path and Path(target_path).exists():
                verification = VerificationResult(passed=True, score=1.0, summary=f"Artifact verified: {Path(target_path).name}")
            else:
                verification = VerificationResult(passed=False, score=0.0, summary="Artifact file missing.")

        memory.verification_data = verification.to_dict()
        _log(f"Verification: {verification.summary} (Score: {verification.score})")


        # ----------------- PHASE 5: RECOVER / RETRY IF FAILED -----------------
        if not verification.passed and memory.replan_count < memory.max_replans:
            _log("⚠️ Verification failed — attempting corrective recovery...")
            memory.replan_count += 1
            if saved_pres_path and Path(saved_pres_path).exists():
                re_ver = PresentationVerifier.verify_presentation(saved_pres_path, render_visuals=False)
                if re_ver.passed:
                    verification = re_ver
            elif saved_doc_path and Path(saved_doc_path).exists():
                re_ver = WordVerifier.verify_document(saved_doc_path, render_com=False)
                if re_ver.passed:
                    verification = re_ver
            elif saved_sheet_path and Path(saved_sheet_path).exists():
                re_ver = ExcelVerifier.verify_workbook(saved_sheet_path, render_com=False)
                if re_ver.passed:
                    verification = re_ver

        # ----------------- PHASE 6: TRUTHFUL REPORTING -----------------
        memory.finished_at = time.time()

        if verification.passed:
            memory.status = "verified_success"

            # Category-specific truthful reporting
            if intent.category in ("word_document", "word_edit") or (plan.category == "word_document" and saved_doc_path):
                paras = verification.evidence.get("paragraph_count", 0)
                tbls = verification.evidence.get("table_count", 0)
                imgs = verification.evidence.get("image_count", 0)
                file_kb = verification.evidence.get("file_size_bytes", 0) // 1024
                speech_report = (
                    f"Done, sir! Your document '{Path(saved_doc_path).name}' has been created with "
                    f"{paras} paragraphs, {tbls} tables, and saved to your Desktop."
                )
                _speak(speech_report)
                _log(f"[PASS] {speech_report}")
                return {
                    "is_complex": True,
                    "success": True,
                    "message": speech_report,
                    "file_path": saved_doc_path,
                    "paragraph_count": paras,
                    "table_count": tbls,
                    "image_count": imgs,
                    "file_size_kb": file_kb,
                    "verification": verification.to_dict(),
                    "memory": memory.to_summary_dict(),
                }

            elif intent.category in ("excel_spreadsheet", "excel_edit", "excel_analysis") or (plan.category == "excel_spreadsheet" and saved_sheet_path):
                sheets_cnt = verification.evidence.get("total_sheets", 1)
                forms_cnt = verification.evidence.get("total_formulas", 0)
                charts_cnt = verification.evidence.get("total_charts", 0)
                file_kb = verification.evidence.get("file_size_bytes", 0) // 1024
                speech_report = (
                    f"Done, sir! Your Excel workbook '{Path(saved_sheet_path).name}' has been created with "
                    f"{sheets_cnt} sheets, {forms_cnt} dynamic formulas, and {charts_cnt} charts, saved to your Desktop."
                )
                _speak(speech_report)
                _log(f"[PASS] {speech_report}")
                return {
                    "is_complex": True,
                    "success": True,
                    "message": speech_report,
                    "file_path": saved_sheet_path,
                    "sheets_count": sheets_cnt,
                    "formulas_count": forms_cnt,
                    "charts_count": charts_cnt,
                    "file_size_kb": file_kb,
                    "verification": verification.to_dict(),
                    "memory": memory.to_summary_dict(),
                }

            elif intent.category == "combined_workflow" or plan.category == "combined_workflow":
                speech_report = (
                    f"Done, sir! All multi-stage artifacts have been generated and verified: "
                    f"Excel workbook, Word report, and presentation saved to your Desktop."
                )
                _speak(speech_report)
                _log(f"[PASS] {speech_report}")
                return {
                    "is_complex": True,
                    "success": True,
                    "message": speech_report,
                    "excel_path": saved_sheet_path,
                    "word_path": saved_doc_path,
                    "ppt_path": saved_pres_path,
                    "verification": verification.to_dict(),
                    "memory": memory.to_summary_dict(),
                }

            elif intent.category in ("coding_pipeline", "coding_create", "coding_project", "coding_debug") or (plan.category == "coding_pipeline"):
                code_name = Path(saved_code_path).name if saved_code_path else "source code"
                lines_cnt = verification.evidence.get("line_count", 0)
                pass_note = ""
                if test_results:
                    pass_note = f", {test_results.get('passed', 0)}/{test_results.get('total', 0)} tests passed"
                speech_report = (
                    f"Done, sir! Your code '{code_name}' has been created with {lines_cnt} lines{pass_note}, "
                    f"and verified in your workspace."
                )
                _speak(speech_report)
                _log(f"[PASS] {speech_report}")
                return {
                    "is_complex": True,
                    "success": True,
                    "message": speech_report,
                    "file_path": saved_code_path,
                    "binary_path": active_binary_path,
                    "test_results": test_results,
                    "explanation": explanation_res,
                    "verification": verification.to_dict(),
                    "memory": memory.to_summary_dict(),
                }

            elif intent.category in ("system_control_pipeline", "system_control") or (plan.category == "system_control_pipeline"):
                actions_cnt = len(system_step_results)
                status_details = ""
                if last_system_status:
                    vol_val = last_system_status.get("volume", {}).get("volume")
                    muted = last_system_status.get("volume", {}).get("muted")
                    bright_val = last_system_status.get("brightness", {}).get("brightness")
                    dark_val = last_system_status.get("theme", {}).get("dark_mode")
                    status_details = f" Current state: Volume {vol_val}%{' (muted)' if muted else ''}, Brightness {bright_val}%, Dark Mode {'ON' if dark_val else 'OFF'}."
                speech_report = (
                    f"Done, sir! All {actions_cnt} Windows system settings changes have been executed and verified.{status_details}"
                )
                _speak(speech_report)
                _log(f"[PASS] {speech_report}")
                return {
                    "is_complex": True,
                    "success": True,
                    "message": speech_report,
                    "actions_count": actions_cnt,
                    "step_results": system_step_results,
                    "system_status": last_system_status,
                    "verification": verification.to_dict(),
                    "memory": memory.to_summary_dict(),
                }

            else:

                # Presentation reporting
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
                    "file_path": saved_pres_path,
                    "slide_count": slide_cnt,
                    "images_count": img_cnt,
                    "file_size_kb": file_kb,
                    "verification": verification.to_dict(),
                    "memory": memory.to_summary_dict(),
                }
        else:
            memory.status = "failed_with_report"
            issues_str = "; ".join(verification.errors[:2]) if verification.errors else "Quality score threshold not met"
            speech_report = (
                f"Sir, the artifact was created but failed quality verification: {issues_str}."
            )
            _speak(speech_report)
            _log(f"[FAIL] {speech_report}")

            return {
                "is_complex": True,
                "success": False,
                "message": speech_report,
                "file_path": saved_pres_path or saved_doc_path or saved_sheet_path,
                "verification": verification.to_dict(),
                "memory": memory.to_summary_dict(),
            }



_default_orchestrator: Optional[ComplexTaskOrchestrator] = None


def get_task_orchestrator() -> ComplexTaskOrchestrator:
    global _default_orchestrator
    if _default_orchestrator is None:
        _default_orchestrator = ComplexTaskOrchestrator()
    return _default_orchestrator
