"""
coding_engine.py — Bridge export for specialists.coding_engine
"""

from specialists.coding_engine import (
    CodingActionResult,
    ToolchainDetector,
    CodingSafetyGuard,
    CollegeLabGenerator,
    CodingManager,
    get_coding_manager,
    DEFAULT_LABS_WORKSPACE,
)

__all__ = [
    "CodingActionResult",
    "ToolchainDetector",
    "CodingSafetyGuard",
    "CollegeLabGenerator",
    "CodingManager",
    "get_coding_manager",
    "DEFAULT_LABS_WORKSPACE",
]
