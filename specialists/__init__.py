"""
specialists package — Domain-specific document, spreadsheet, and presentation engines for JARVIS.
"""

from specialists.document_engine import (
    DocumentEngineManager,
    DocumentSession,
    DocumentTheme,
    DOCUMENT_THEMES,
    get_document_manager,
    get_doc_theme,
)
from specialists.spreadsheet_engine import (
    SpreadsheetEngineManager,
    SpreadsheetSession,
    SpreadsheetTheme,
    SPREADSHEET_THEMES,
    get_spreadsheet_manager,
    get_sheet_theme,
)
from specialists.coding_engine import (
    CodingManager,
    CodingActionResult,
    ToolchainDetector,
    CodingSafetyGuard,
    CollegeLabGenerator,
    get_coding_manager,
    DEFAULT_LABS_WORKSPACE,
)

__all__ = [
    "DocumentEngineManager",
    "DocumentSession",
    "DocumentTheme",
    "DOCUMENT_THEMES",
    "get_document_manager",
    "get_doc_theme",
    "SpreadsheetEngineManager",
    "SpreadsheetSession",
    "SpreadsheetTheme",
    "SPREADSHEET_THEMES",
    "get_spreadsheet_manager",
    "get_sheet_theme",
    "CodingManager",
    "CodingActionResult",
    "ToolchainDetector",
    "CodingSafetyGuard",
    "CollegeLabGenerator",
    "get_coding_manager",
    "DEFAULT_LABS_WORKSPACE",
    "SystemActionResult",
    "SystemControlSpecialist",
    "get_system_controller",
]

from specialists.system_control import (
    SystemActionResult,
    SystemControlSpecialist,
    get_system_controller,
)

