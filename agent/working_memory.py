"""
agent/working_memory.py — Short-Term Ephemeral Task Working Memory

Keeps temporary task state, plan steps, retry budgets, and intermediate artifacts
strictly isolated from long-term user profile memory.
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


@dataclass
class StepState:
    step_id: int
    name: str
    tool: str
    parameters: Dict[str, Any]
    status: str = "pending"          # 'pending', 'running', 'completed', 'failed', 'skipped'
    result: Optional[Any] = None
    error: Optional[str] = None
    retries_used: int = 0
    duration_sec: float = 0.0


@dataclass
class TaskWorkingMemory:
    task_id: str
    goal: str
    category: str
    requirements: Dict[str, Any]
    steps: List[StepState] = field(default_factory=list)
    artifacts: Dict[str, Any] = field(default_factory=dict)   # E.g. 'presentation_path': '...'
    verification_data: Dict[str, Any] = field(default_factory=dict)
    replan_count: int = 0
    max_replans: int = 2
    max_step_retries: int = 2
    started_at: float = field(default_factory=time.time)
    finished_at: Optional[float] = None
    status: str = "in_progress"     # 'in_progress', 'verified_success', 'failed_with_report'

    def add_step(self, step_id: int, name: str, tool: str, parameters: Dict[str, Any]) -> StepState:
        s = StepState(step_id=step_id, name=name, tool=tool, parameters=parameters)
        self.steps.append(s)
        return s

    def get_step(self, step_id: int) -> Optional[StepState]:
        for s in self.steps:
            if s.step_id == step_id:
                return s
        return None

    def mark_completed(self, step_id: int, result: Any) -> None:
        s = self.get_step(step_id)
        if s:
            s.status = "completed"
            s.result = result

    def mark_failed(self, step_id: int, error: str) -> None:
        s = self.get_step(step_id)
        if s:
            s.status = "failed"
            s.error = error
            s.retries_used += 1

    def can_retry_step(self, step_id: int) -> bool:
        s = self.get_step(step_id)
        return s is not None and s.retries_used <= self.max_step_retries

    def record_artifact(self, key: str, value: Any) -> None:
        self.artifacts[key] = value

    def to_summary_dict(self) -> Dict[str, Any]:
        return {
            "task_id": self.task_id,
            "goal": self.goal,
            "status": self.status,
            "duration_sec": round((self.finished_at or time.time()) - self.started_at, 2),
            "completed_steps": sum(1 for s in self.steps if s.status == "completed"),
            "total_steps": len(self.steps),
            "artifacts": self.artifacts,
            "verification": self.verification_data,
        }


def create_task_working_memory(goal: str, category: str, requirements: Dict[str, Any]) -> TaskWorkingMemory:
    return TaskWorkingMemory(
        task_id=f"task_{uuid.uuid4().hex[:8]}",
        goal=goal,
        category=category,
        requirements=requirements,
    )
