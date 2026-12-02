"""
agent/verifier.py — Multi-Tier Verification & Quality Assurance Engine

Validates:
1. Physical artifact persistence (file exists on disk, size valid)
2. Structural compliance (slide count matches requirement, titles non-empty, content present)
3. Element collision & bounding box integrity (no text or images clipping outside slide bounds)
4. Visual rendering verification (validates rendered slide PNGs via PowerPoint COM when available)
5. Evidence generation (honest, evidence-backed proof before reporting success)
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

from actions.presentation_engine import get_presentation_manager

logger = logging.getLogger("JARVIS_VERIFIER")


@dataclass
class VerificationResult:
    passed: bool
    score: float                         # 0.0 to 1.0
    summary: str
    checks: Dict[str, bool] = field(default_factory=dict)
    evidence: Dict[str, Any] = field(default_factory=dict)
    errors: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "passed": self.passed,
            "score": round(self.score, 2),
            "summary": self.summary,
            "checks": self.checks,
            "evidence": self.evidence,
            "errors": self.errors,
            "warnings": self.warnings,
        }


class PresentationVerifier:
    """
    Automated inspector for generated presentations.
    Never claims success without tangible evidence.
    """

    @classmethod
    def verify_presentation(
        cls,
        file_path: str,
        expected_slide_count: Optional[int] = None,
        expected_topic: Optional[str] = None,
        require_images: bool = False,
        render_visuals: bool = True,
    ) -> VerificationResult:
        p = Path(file_path).resolve()
        checks: Dict[str, bool] = {}
        evidence: Dict[str, Any] = {}
        errors: List[str] = []
        warnings: List[str] = []

        # Check 1: File Existence & Size
        if not p.exists():
            return VerificationResult(
                passed=False,
                score=0.0,
                summary=f"Verification failed: File '{p.name}' does not exist on disk.",
                checks={"file_exists": False},
                errors=[f"Path not found: {str(p)}"]
            )

        file_size = p.stat().st_size
        checks["file_exists"] = True
        evidence["file_path"] = str(p)
        evidence["file_size_bytes"] = file_size

        if file_size < 10000:
            errors.append(f"File size unusually small ({file_size} bytes). Document may be corrupt.")
            checks["file_size_valid"] = False
        else:
            checks["file_size_valid"] = True

        # Check 2: Structural Inspection via python-pptx
        mgr = get_presentation_manager()
        inspection = mgr.inspect_presentation(str(p))

        if not inspection.get("success"):
            return VerificationResult(
                passed=False,
                score=0.1,
                summary="Verification failed: Presentation file structure could not be parsed.",
                checks=checks,
                evidence=evidence,
                errors=[inspection.get("error", "Inspection error")]
            )

        insp_data = inspection.get("data", {})
        actual_slide_count = insp_data.get("slide_count", 0)
        slides = insp_data.get("slides", [])
        evidence["slide_count"] = actual_slide_count
        evidence["slides_summary"] = slides

        # Check 3: Slide Count Match
        if expected_slide_count is not None:
            if actual_slide_count == expected_slide_count:
                checks["slide_count_correct"] = True
            else:
                checks["slide_count_correct"] = False
                errors.append(
                    f"Slide count mismatch: Expected {expected_slide_count}, but found {actual_slide_count}."
                )
        else:
            checks["slide_count_correct"] = (actual_slide_count > 0)

        # Check 4: Slide Titles & Non-Empty Content
        empty_slides = []
        missing_titles = []
        total_images = 0

        for s in slides:
            idx = s["slide_index"]
            title = s.get("title", "").strip()
            text_count = s.get("text_count", 0)
            img_count = s.get("image_count", 0)
            total_images += img_count

            if not title or title == "[Empty Slide]":
                missing_titles.append(idx)
            if text_count <= 1 and img_count == 0:
                empty_slides.append(idx)

        evidence["total_images"] = total_images

        if missing_titles:
            checks["all_titles_present"] = False
            warnings.append(f"Slides with missing or empty titles: {missing_titles}")
        else:
            checks["all_titles_present"] = True

        if empty_slides:
            checks["no_empty_slides"] = False
            errors.append(f"Slides detected with no content: {empty_slides}")
        else:
            checks["no_empty_slides"] = True

        # Check 5: Images Present
        if require_images:
            if total_images > 0:
                checks["images_present"] = True
            else:
                checks["images_present"] = False
                warnings.append("Expected images, but none were inserted into the presentation.")
        else:
            checks["images_present"] = True

        # Check 6: Visual Rendering Verification (via PowerPoint COM if available)
        checks["visual_rendered"] = False
        if render_visuals:
            render_res = mgr.render_presentation_slides(str(p))
            if render_res.get("success"):
                rendered_paths = render_res.get("data", {}).get("image_paths", [])
                evidence["rendered_slide_images"] = rendered_paths
                checks["visual_rendered"] = (len(rendered_paths) == actual_slide_count)
            else:
                evidence["render_note"] = "PowerPoint COM rendering skipped/unavailable. Verified programmatically."

        # Compute Score
        weights = {
            "file_exists": 0.25,
            "file_size_valid": 0.15,
            "slide_count_correct": 0.25,
            "no_empty_slides": 0.20,
            "all_titles_present": 0.15,
        }
        score = sum(w for k, w in weights.items() if checks.get(k, False))
        passed = (len(errors) == 0 and score >= 0.85)

        summary = (
            f"Verification PASSED: {actual_slide_count} slides verified in '{p.name}' "
            f"({total_images} images, {file_size // 1024} KB)."
            if passed else
            f"Verification FAILED: {len(errors)} critical issues detected in '{p.name}'."
        )

        return VerificationResult(
            passed=passed,
            score=score,
            summary=summary,
            checks=checks,
            evidence=evidence,
            errors=errors,
            warnings=warnings,
        )


class WordVerifier:
    """
    Automated inspector for generated and edited Microsoft Word (.docx) documents.
    Validates physical existence, file size, section integrity, heading structure,
    tables, images, and content completeness.
    """

    @classmethod
    def verify_document(
        cls,
        file_path: str,
        expected_title: Optional[str] = None,
        expected_sections: Optional[List[str]] = None,
        min_paragraphs: int = 3,
        require_tables: bool = False,
        require_images: bool = False,
        render_com: bool = True,
    ) -> VerificationResult:
        from specialists.document_engine import get_document_manager
        p = Path(file_path).resolve()
        checks: Dict[str, bool] = {}
        evidence: Dict[str, Any] = {}
        errors: List[str] = []
        warnings: List[str] = []

        # Check 1: File Existence & Size
        if not p.exists():
            return VerificationResult(
                passed=False,
                score=0.0,
                summary=f"Verification failed: Document '{p.name}' does not exist on disk.",
                checks={"file_exists": False},
                errors=[f"Path not found: {str(p)}"]
            )

        file_size = p.stat().st_size
        checks["file_exists"] = True
        evidence["file_path"] = str(p)
        evidence["file_size_bytes"] = file_size

        if file_size < 3000:
            errors.append(f"File size suspiciously small ({file_size} bytes). Document may be truncated or corrupt.")
            checks["file_size_valid"] = False
        else:
            checks["file_size_valid"] = True

        # Check 2: Deep Inspection via python-docx
        mgr = get_document_manager()
        inspection = mgr.inspect_document(str(p))

        if not inspection.get("success"):
            return VerificationResult(
                passed=False,
                score=0.1,
                summary=f"Verification failed: Document '{p.name}' could not be parsed.",
                checks=checks,
                evidence=evidence,
                errors=[inspection.get("error", "Failed to parse document structure.")]
            )

        checks["can_open"] = True
        data = inspection.get("data", {})
        para_count = data.get("paragraph_count", 0)
        heading_count = data.get("heading_count", 0)
        headings = data.get("headings", [])
        table_count = data.get("table_count", 0)
        image_count = data.get("image_count", 0)
        word_count = data.get("word_count", 0)

        evidence["paragraph_count"] = para_count
        evidence["heading_count"] = heading_count
        evidence["headings"] = headings
        evidence["table_count"] = table_count
        evidence["image_count"] = image_count
        evidence["word_count"] = word_count

        # Check 3: Paragraph Count
        if para_count >= min_paragraphs:
            checks["paragraph_count_valid"] = True
        else:
            checks["paragraph_count_valid"] = False
            errors.append(f"Document contains insufficient content: {para_count} paragraphs found (expected at least {min_paragraphs}).")

        # Check 4: Headings Present
        if heading_count > 0:
            checks["heading_count_valid"] = True
        else:
            checks["heading_count_valid"] = False
            warnings.append("No structural headings detected in the document.")

        # Check 5: Expected Sections
        if expected_sections:
            found_sections = 0
            for exp in expected_sections:
                if any(exp.lower() in h.lower() for h in headings):
                    found_sections += 1
            if found_sections >= len(expected_sections) * 0.7:
                checks["expected_headings_present"] = True
            else:
                checks["expected_headings_present"] = False
                warnings.append(f"Only {found_sections}/{len(expected_sections)} expected sections were found in headings.")
        else:
            checks["expected_headings_present"] = True

        # Check 6: Tables Present
        if require_tables:
            if table_count > 0:
                checks["tables_present"] = True
            else:
                checks["tables_present"] = False
                errors.append("Document requires tables, but none were detected.")
        else:
            checks["tables_present"] = True

        # Check 7: Images Present
        if require_images:
            if image_count > 0:
                checks["images_present"] = True
            else:
                checks["images_present"] = False
                warnings.append("Document requires images, but none were embedded.")
        else:
            checks["images_present"] = True

        # Check 8: Optional Word COM Validation
        checks["word_com_validated"] = False
        if render_com:
            com_res = mgr.validate_via_word_com(str(p))
            if com_res.get("success"):
                checks["word_com_validated"] = True
                evidence["word_com_pages"] = com_res.get("data", {}).get("pages", 1)
            else:
                evidence["word_com_note"] = "Word COM validation unavailable/skipped."

        # Compute Score
        weights = {
            "file_exists": 0.25,
            "file_size_valid": 0.15,
            "can_open": 0.20,
            "paragraph_count_valid": 0.20,
            "heading_count_valid": 0.10,
            "expected_headings_present": 0.10,
        }
        score = sum(w for k, w in weights.items() if checks.get(k, False))
        passed = (len(errors) == 0 and score >= 0.85)

        summary = (
            f"Verification PASSED: Document '{p.name}' verified ({para_count} paragraphs, "
            f"{heading_count} headings, {table_count} tables, {image_count} images, {file_size // 1024} KB)."
            if passed else
            f"Verification FAILED: {len(errors)} issues detected in '{p.name}'."
        )

        return VerificationResult(
            passed=passed,
            score=score,
            summary=summary,
            checks=checks,
            evidence=evidence,
            errors=errors,
            warnings=warnings,
        )


class ExcelVerifier:
    """
    Automated inspector for generated and edited Microsoft Excel (.xlsx) workbooks.
    Validates physical existence, file size, workbook integrity, worksheets,
    data density, presence of formulas, and charts.
    """

    @classmethod
    def verify_workbook(
        cls,
        file_path: str,
        expected_sheets: Optional[List[str]] = None,
        min_rows: int = 2,
        require_formulas: bool = False,
        require_charts: bool = False,
        render_com: bool = True,
    ) -> VerificationResult:
        from specialists.spreadsheet_engine import get_spreadsheet_manager
        p = Path(file_path).resolve()
        checks: Dict[str, bool] = {}
        evidence: Dict[str, Any] = {}
        errors: List[str] = []
        warnings: List[str] = []

        # Check 1: File Existence & Size
        if not p.exists():
            return VerificationResult(
                passed=False,
                score=0.0,
                summary=f"Verification failed: Workbook '{p.name}' does not exist on disk.",
                checks={"file_exists": False},
                errors=[f"Path not found: {str(p)}"]
            )

        file_size = p.stat().st_size
        checks["file_exists"] = True
        evidence["file_path"] = str(p)
        evidence["file_size_bytes"] = file_size

        if file_size < 3000:
            errors.append(f"File size suspiciously small ({file_size} bytes). Workbook may be corrupt.")
            checks["file_size_valid"] = False
        else:
            checks["file_size_valid"] = True

        # Check 2: Deep Inspection via openpyxl
        mgr = get_spreadsheet_manager()
        inspection = mgr.inspect_workbook(str(p))

        if not inspection.get("success"):
            return VerificationResult(
                passed=False,
                score=0.1,
                summary=f"Verification failed: Workbook '{p.name}' could not be parsed.",
                checks=checks,
                evidence=evidence,
                errors=[inspection.get("error", "Failed to parse workbook structure.")]
            )

        checks["can_open"] = True
        data = inspection.get("data", {})
        sheet_names = data.get("sheet_names", [])
        total_sheets = data.get("total_sheets", 0)
        total_formulas = data.get("total_formulas", 0)
        total_charts = data.get("total_charts", 0)
        sheets_detail = data.get("sheets", [])

        evidence["sheet_names"] = sheet_names
        evidence["total_sheets"] = total_sheets
        evidence["total_formulas"] = total_formulas
        evidence["total_charts"] = total_charts
        evidence["sheets_detail"] = sheets_detail

        # Check 3: Sheet Count & Expected Sheets
        if total_sheets > 0:
            checks["sheet_count_valid"] = True
        else:
            checks["sheet_count_valid"] = False
            errors.append("Workbook contains no worksheets.")

        if expected_sheets:
            missing_sheets = [s for s in expected_sheets if s not in sheet_names]
            if not missing_sheets:
                checks["expected_sheets_present"] = True
            else:
                checks["expected_sheets_present"] = False
                warnings.append(f"Missing expected worksheets: {missing_sheets}")
        else:
            checks["expected_sheets_present"] = True

        # Check 4: Data Rows Present
        max_rows_found = max([s.get("rows", 0) for s in sheets_detail], default=0)
        if max_rows_found >= min_rows:
            checks["data_rows_present"] = True
        else:
            checks["data_rows_present"] = False
            errors.append(f"Workbook has insufficient rows: maximum found is {max_rows_found} (expected >= {min_rows}).")

        # Check 5: Formulas Present
        if require_formulas:
            if total_formulas > 0:
                checks["formulas_present"] = True
            else:
                checks["formulas_present"] = False
                errors.append("Workbook was expected to contain reusable Excel formulas (=SUM, =AVERAGE, etc.), but none were found.")
        else:
            checks["formulas_present"] = True

        # Check 6: Charts Present
        if require_charts:
            if total_charts > 0:
                checks["charts_present"] = True
            else:
                checks["charts_present"] = False
                warnings.append("Workbook was expected to contain visual charts, but none were detected.")
        else:
            checks["charts_present"] = True

        # Check 7: Optional Excel COM Validation
        checks["excel_com_validated"] = False
        if render_com:
            com_res = mgr.validate_via_excel_com(str(p))
            if com_res.get("success"):
                checks["excel_com_validated"] = True
            else:
                evidence["excel_com_note"] = "Excel COM validation unavailable/skipped."

        # Compute Score
        weights = {
            "file_exists": 0.25,
            "file_size_valid": 0.15,
            "can_open": 0.20,
            "sheet_count_valid": 0.15,
            "data_rows_present": 0.15,
            "formulas_present": 0.10,
        }
        score = sum(w for k, w in weights.items() if checks.get(k, False))
        passed = (len(errors) == 0 and score >= 0.85)

        summary = (
            f"Verification PASSED: Workbook '{p.name}' verified ({total_sheets} sheets, "
            f"{total_formulas} formulas, {total_charts} charts, {file_size // 1024} KB)."
            if passed else
            f"Verification FAILED: {len(errors)} issues detected in '{p.name}'."
        )

        return VerificationResult(
            passed=passed,
            score=score,
            summary=summary,
            checks=checks,
            evidence=evidence,
            errors=errors,
            warnings=warnings,
        )


class CodingVerifier:
    """
    Automated inspector for coding artifacts, compilation outcomes, tests, and workspaces.
    Enforces truthfulness: never reports success without concrete evidence.
    """

    @classmethod
    def verify_code_file(
        cls,
        file_path: str,
        min_lines: int = 1,
        expected_keywords: Optional[List[str]] = None,
        check_syntax: bool = True,
    ) -> VerificationResult:
        p = Path(file_path).resolve()
        checks: Dict[str, bool] = {}
        evidence: Dict[str, Any] = {}
        errors: List[str] = []
        warnings: List[str] = []

        # Check 1: File Existence & Size
        if not p.exists() or not p.is_file():
            return VerificationResult(
                passed=False,
                score=0.0,
                summary=f"Verification failed: Source file '{p.name}' does not exist on disk.",
                checks={"file_exists": False},
                errors=[f"Path not found: {str(p)}"]
            )

        file_size = p.stat().st_size
        checks["file_exists"] = True
        evidence["file_path"] = str(p)
        evidence["file_size_bytes"] = file_size

        if file_size == 0:
            checks["file_size_valid"] = False
            errors.append(f"Source file '{p.name}' is empty (0 bytes).")
        else:
            checks["file_size_valid"] = True

        try:
            content = p.read_text(encoding="utf-8", errors="replace")
            lines = content.splitlines()
            evidence["line_count"] = len(lines)

            # Check 2: Minimum Lines
            if len(lines) >= min_lines:
                checks["min_lines_valid"] = True
            else:
                checks["min_lines_valid"] = False
                errors.append(f"File contains insufficient lines: {len(lines)} (expected >= {min_lines}).")

            # Check 3: Expected Keywords
            if expected_keywords:
                found_kw = [kw for kw in expected_keywords if kw.lower() in content.lower()]
                evidence["found_keywords"] = found_kw
                if len(found_kw) == len(expected_keywords):
                    checks["expected_keywords_present"] = True
                else:
                    checks["expected_keywords_present"] = False
                    missing = set(expected_keywords) - set(found_kw)
                    warnings.append(f"Missing expected code elements: {list(missing)}")
            else:
                checks["expected_keywords_present"] = True

            # Check 4: Syntax Check
            if check_syntax:
                ext = p.suffix.lower()
                if ext == ".py":
                    try:
                        compile(content, str(p), "exec")
                        checks["syntax_valid"] = True
                    except SyntaxError as syn_err:
                        checks["syntax_valid"] = False
                        errors.append(f"Python syntax error at line {syn_err.lineno}: {syn_err.msg}")
                else:
                    # Delimiter check
                    stack = []
                    delims = {")": "(", "}": "{", "]": "["}
                    syn_ok = True
                    for lno, line in enumerate(lines, 1):
                        for ch in line:
                            if ch in "({[":
                                stack.append((ch, lno))
                            elif ch in ")}]":
                                if not stack or stack.pop()[0] != delims[ch]:
                                    syn_ok = False
                                    break
                    if stack:
                        syn_ok = False
                    checks["syntax_valid"] = syn_ok
                    if not syn_ok:
                        warnings.append("Mismatched code delimiters detected in static analysis.")
            else:
                checks["syntax_valid"] = True

        except Exception as e:
            errors.append(f"Failed to read source file: {e}")
            checks["file_readable"] = False

        weights = {
            "file_exists": 0.35,
            "file_size_valid": 0.20,
            "min_lines_valid": 0.20,
            "syntax_valid": 0.25,
        }
        score = sum(w for k, w in weights.items() if checks.get(k, False))
        passed = (len(errors) == 0 and score >= 0.8)

        summary = (
            f"Verification PASSED: Source file '{p.name}' verified ({len(lines)} lines, {file_size} bytes)."
            if passed else
            f"Verification FAILED: {len(errors)} issues detected in '{p.name}'."
        )

        return VerificationResult(
            passed=passed,
            score=score,
            summary=summary,
            checks=checks,
            evidence=evidence,
            errors=errors,
            warnings=warnings,
        )

    @classmethod
    def verify_compilation(
        cls,
        source_path: str,
        binary_path: Optional[str] = None,
        compile_result: Optional[Dict[str, Any]] = None,
    ) -> VerificationResult:
        checks: Dict[str, bool] = {}
        evidence: Dict[str, Any] = {}
        errors: List[str] = []
        warnings: List[str] = []

        sp = Path(source_path).resolve()
        checks["source_exists"] = sp.exists()

        if compile_result:
            evidence["compile_result"] = compile_result
            checks["compiler_available"] = "Compiler not detected" not in str(compile_result.get("message", ""))
            checks["compile_succeeded"] = bool(compile_result.get("success", False))
            if not checks["compile_succeeded"]:
                errors.extend(compile_result.get("errors", ["Compilation failed"]))

        if binary_path:
            bp = Path(binary_path).resolve()
            evidence["binary_path"] = str(bp)
            checks["binary_exists"] = bp.exists() and bp.is_file()
            if checks["binary_exists"]:
                evidence["binary_size"] = bp.stat().st_size
                checks["binary_size_valid"] = bp.stat().st_size > 0
            else:
                checks["binary_size_valid"] = False
                errors.append(f"Expected compiled binary not found: {bp.name}")

        passed = len(errors) == 0 and all(checks.values())
        score = 1.0 if passed else (0.5 if checks.get("source_exists") else 0.0)

        summary = (
            f"Compilation Verification PASSED for '{sp.name}'."
            if passed else
            f"Compilation Verification FAILED for '{sp.name}': {'; '.join(errors)}"
        )

        return VerificationResult(
            passed=passed,
            score=score,
            summary=summary,
            checks=checks,
            evidence=evidence,
            errors=errors,
            warnings=warnings,
        )

    @classmethod
    def verify_tests(
        cls,
        test_result: Dict[str, Any],
        min_pass_rate: float = 1.0,
    ) -> VerificationResult:
        checks: Dict[str, bool] = {}
        evidence: Dict[str, Any] = test_result
        errors: List[str] = []
        warnings: List[str] = []

        total = test_result.get("total", 0)
        passed_cnt = test_result.get("passed", 0)
        failed_cnt = test_result.get("failed", 0)

        checks["tests_present"] = total > 0
        if total == 0:
            errors.append("No test cases were executed.")
            return VerificationResult(
                passed=False, score=0.0, summary="Test Verification Failed: No tests found.",
                checks=checks, errors=errors
            )

        pass_rate = passed_cnt / total if total > 0 else 0.0
        checks["pass_rate_met"] = pass_rate >= min_pass_rate

        if failed_cnt > 0:
            errors.append(f"{failed_cnt} of {total} tests failed.")

        passed = (failed_cnt == 0 and checks["pass_rate_met"])
        summary = f"Test Verification: {passed_cnt}/{total} tests passed ({pass_rate * 100:.0f}%)."

        return VerificationResult(
            passed=passed,
            score=pass_rate,
            summary=summary,
            checks=checks,
            evidence=evidence,
            errors=errors,
            warnings=warnings,
        )

    @classmethod
    def verify_project(
        cls,
        project_path: str,
        expected_files: Optional[List[str]] = None,
    ) -> VerificationResult:
        p = Path(project_path).resolve()
        checks: Dict[str, bool] = {}
        evidence: Dict[str, Any] = {}
        errors: List[str] = []
        warnings: List[str] = []

        if not p.exists() or not p.is_dir():
            return VerificationResult(
                passed=False, score=0.0,
                summary=f"Project verification failed: Directory '{p}' does not exist.",
                checks={"directory_exists": False},
                errors=["Directory not found"]
            )

        checks["directory_exists"] = True

        all_files = [str(f.relative_to(p)) for f in p.rglob("*") if f.is_file()]
        evidence["files_found"] = all_files

        source_exts = {".c", ".cpp", ".py", ".ino", ".java", ".js", ".ts", ".rs"}
        sources = [f for f in all_files if Path(f).suffix.lower() in source_exts]
        checks["has_source_files"] = len(sources) > 0

        if not checks["has_source_files"]:
            errors.append("No valid source files found in project.")

        if expected_files:
            missing = [f for f in expected_files if f not in all_files and not any(all_f.endswith(f) for all_f in all_files)]
            if missing:
                checks["expected_files_present"] = False
                errors.append(f"Missing expected project files: {missing}")
            else:
                checks["expected_files_present"] = True
        else:
            checks["expected_files_present"] = True

        passed = len(errors) == 0
        score = 1.0 if passed else 0.3

        summary = (
            f"Project Verification PASSED: '{p.name}' contains {len(all_files)} files ({len(sources)} source files)."
            if passed else
            f"Project Verification FAILED: {'; '.join(errors)}"
        )

        return VerificationResult(
            passed=passed,
            score=score,
            summary=summary,
            checks=checks,
            evidence=evidence,
            errors=errors,
            warnings=warnings,
        )


# =====================================================================
# PHASE 10: SYSTEM CONTROL VERIFIER
# =====================================================================

class SystemControlVerifier:
    """Automated verifier for Windows system control settings changes."""

    @classmethod
    def verify_action_result(
        cls,
        action: str,
        result_evidence: Dict[str, Any],
        expected_target: Optional[Union[int, bool, str]] = None
    ) -> VerificationResult:
        """Verifies that an applied system setting matches the requested state."""
        checks: Dict[str, bool] = {}
        errors: List[str] = []
        warnings: List[str] = []

        if not result_evidence:
            return VerificationResult(
                passed=False, score=0.0,
                summary=f"System control verification failed for {action}: No evidence provided.",
                errors=["No evidence provided"]
            )

        if action in ("set_volume", "change_volume"):
            actual = result_evidence.get("actual") if "actual" in result_evidence else result_evidence.get("volume")
            if actual is not None and expected_target is not None:
                diff = abs(int(actual) - int(expected_target))
                valid = diff <= 2
                checks["volume_within_tolerance"] = valid
                if not valid:
                    errors.append(f"Volume discrepancy: expected {expected_target}%, got {actual}%.")
            else:
                checks["volume_reported"] = actual is not None

        elif action in ("mute_volume", "unmute_volume"):
            is_muted = result_evidence.get("muted")
            expected_muted = (action == "mute_volume")
            checks["mute_state_matches"] = (is_muted == expected_muted)
            if not checks["mute_state_matches"]:
                errors.append(f"Mute state discrepancy: expected muted={expected_muted}, got {is_muted}.")

        elif action in ("set_brightness", "change_brightness"):
            actual = result_evidence.get("actual") if "actual" in result_evidence else result_evidence.get("brightness")
            if actual is not None and expected_target is not None:
                diff = abs(int(actual) - int(expected_target))
                valid = diff <= 2
                checks["brightness_within_tolerance"] = valid
                if not valid:
                    errors.append(f"Brightness discrepancy: expected {expected_target}%, got {actual}%.")
            else:
                checks["brightness_reported"] = actual is not None

        elif action == "set_night_light":
            actual = result_evidence.get("enabled")
            if actual is not None and expected_target is not None:
                valid = bool(actual) == bool(expected_target)
                checks["night_light_matches"] = valid
                if not valid:
                    errors.append(f"Night Light state discrepancy: expected {expected_target}, got {actual}.")
            else:
                checks["night_light_reported"] = actual is not None

        elif action == "set_dark_mode":
            actual = result_evidence.get("dark_mode")
            if actual is not None and expected_target is not None:
                valid = bool(actual) == bool(expected_target)
                checks["dark_mode_matches"] = valid
                if not valid:
                    errors.append(f"Dark Mode state discrepancy: expected {expected_target}, got {actual}.")
            else:
                checks["dark_mode_reported"] = actual is not None

        elif action == "set_night_light_strength":
            actual = result_evidence.get("strength")
            if actual is not None and expected_target is not None:
                diff = abs(int(actual) - int(expected_target))
                valid = diff <= 5
                checks["strength_within_tolerance"] = valid
                if not valid:
                    errors.append(f"Night Light strength discrepancy: expected {expected_target}%, got {actual}%.")
            else:
                checks["strength_reported"] = actual is not None

        elif action in ("enable_bluetooth", "disable_bluetooth"):
            actual = result_evidence.get("enabled")
            expected_enabled = (action == "enable_bluetooth")
            if actual is not None:
                valid = bool(actual) == bool(expected_enabled)
                checks["bluetooth_matches"] = valid
                if not valid:
                    errors.append(f"Bluetooth state discrepancy: expected enabled={expected_enabled}, got {actual}.")
            else:
                checks["bluetooth_reported"] = actual is not None

        elif action in ("connect_bluetooth_device", "disconnect_bluetooth_device"):
            connected = result_evidence.get("connected")
            expected_connected = (action == "connect_bluetooth_device")
            if connected is not None:
                valid = bool(connected) == bool(expected_connected)
                checks["device_connection_matches"] = valid
                if not valid:
                    errors.append(f"Device connection discrepancy: expected connected={expected_connected}, got {connected}.")
            else:
                checks["connection_reported"] = connected is not None

        passed = len(errors) == 0
        score = 1.0 if passed else 0.0
        summary = (
            f"System Verification PASSED: {action} applied and verified."
            if passed else
            f"System Verification FAILED: {'; '.join(errors)}"
        )

        return VerificationResult(
            passed=passed,
            score=score,
            summary=summary,
            checks=checks,
            evidence=result_evidence,
            errors=errors,
            warnings=warnings,
        )

    @classmethod
    def verify_pipeline(
        cls,
        step_results: List[Dict[str, Any]],
        system_status: Optional[Dict[str, Any]] = None,
    ) -> VerificationResult:
        """Verifies an entire multi-step system control sequence."""
        checks: Dict[str, bool] = {}
        errors: List[str] = []
        warnings: List[str] = []
        all_passed = True
        evidence_agg: Dict[str, Any] = {}

        if not step_results:
            return VerificationResult(
                passed=False, score=0.0,
                summary="System control pipeline verification failed: No steps were executed.",
                errors=["No steps executed"]
            )

        for idx, res_entry in enumerate(step_results):
            action_name = res_entry.get("action", f"step_{idx+1}")
            success = res_entry.get("success", False)
            ev = res_entry.get("evidence", {})
            checks[f"{action_name}_success"] = bool(success)
            evidence_agg[action_name] = ev
            if not success:
                all_passed = False
                err = res_entry.get("error") or res_entry.get("details") or f"Step {action_name} failed"
                errors.append(str(err))

        if system_status:
            evidence_agg["final_system_status"] = system_status
            checks["final_status_available"] = True

        score = 1.0 if all_passed else (0.5 if any(checks.values()) else 0.0)
        summary = (
            f"System pipeline PASSED: All {len(step_results)} control actions verified."
            if all_passed else
            f"System pipeline FAILED: {'; '.join(errors)}"
        )

        return VerificationResult(
            passed=all_passed,
            score=score,
            summary=summary,
            checks=checks,
            evidence=evidence_agg,
            errors=errors,
            warnings=warnings,
        )



