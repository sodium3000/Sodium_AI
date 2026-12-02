"""
core/cursor_lock.py — Cursor Control Ownership & Mutual Exclusivity Manager

Guarantees thread-safe single-owner control of the physical Windows cursor between:
- HAND_CONTROL (manual gesture tracking)
- JARVIS_AI / PHYSICAL_BROWSER_CONTROL (automated AI computer control)
- NONE / USER (idle / human user)
"""

from __future__ import annotations

import logging
import threading
import time
from contextlib import contextmanager
from enum import Enum
from typing import Optional

logger = logging.getLogger("JARVIS_CURSOR_LOCK")


class CursorOwner(Enum):
    NONE = "NONE"
    USER = "USER"
    HAND_CONTROL = "HAND_CONTROL"
    JARVIS_AI = "JARVIS_AI"
    PHYSICAL_BROWSER_CONTROL = "PHYSICAL_BROWSER_CONTROL"


class CursorLockManager:
    """
    Mutex managing exclusive ownership of the physical cursor.
    """

    def __init__(self):
        self._lock = threading.RLock()
        self._cond = threading.Condition(self._lock)
        self._current_owner: Optional[str] = None
        self._acquired_at: float = 0.0

    @property
    def current_owner(self) -> Optional[str]:
        with self._lock:
            return self._current_owner

    def is_locked(self) -> bool:
        with self._lock:
            return self._current_owner is not None

    def can_control(self, owner: str | CursorOwner) -> bool:
        """Returns True if the given owner currently has permission to move the cursor."""
        req = owner.value if isinstance(owner, CursorOwner) else str(owner)
        with self._lock:
            return self._current_owner is None or self._current_owner == req

    def acquire(self, owner: str | CursorOwner, timeout: float = 0.0) -> bool:
        """
        Attempts to acquire exclusive cursor control for the specified owner.
        If timeout == 0, returns immediately.
        """
        req = owner.value if isinstance(owner, CursorOwner) else str(owner)
        start_t = time.time()

        with self._cond:
            if self._current_owner is None or self._current_owner == req:
                self._current_owner = req
                self._acquired_at = time.time()
                logger.debug(f"[CursorLock] Acquired by {req}")
                return True

            if timeout <= 0.0:
                logger.debug(f"[CursorLock] Rejection: Held by {self._current_owner}, requested by {req}")
                return False

            while self._current_owner is not None and self._current_owner != req:
                elapsed = time.time() - start_t
                rem = timeout - elapsed
                if rem <= 0.0:
                    logger.debug(f"[CursorLock] Timeout: Held by {self._current_owner}, requested by {req}")
                    return False
                self._cond.wait(timeout=min(rem, 0.05))

            self._current_owner = req
            self._acquired_at = time.time()
            logger.debug(f"[CursorLock] Acquired by {req} after wait")
            return True

    def release(self, owner: str | CursorOwner) -> bool:
        """Releases the cursor lock if held by the specified owner."""
        req = owner.value if isinstance(owner, CursorOwner) else str(owner)
        with self._cond:
            if self._current_owner == req:
                self._current_owner = None
                self._acquired_at = 0.0
                self._cond.notify_all()
                logger.debug(f"[CursorLock] Released by {req}")
                return True
            return False

    def force_release(self) -> None:
        """Emergency release of any cursor ownership."""
        with self._cond:
            self._current_owner = None
            self._acquired_at = 0.0
            self._cond.notify_all()
            logger.warning("[CursorLock] Force-released cursor ownership.")

    @contextmanager
    def cursor_ownership(self, owner: str | CursorOwner, timeout: float = 2.0):
        acquired = self.acquire(owner, timeout=timeout)
        if not acquired:
            raise RuntimeError(
                f"Could not acquire cursor control for '{owner}'. "
                f"Currently controlled by: '{self.current_owner}'."
            )
        try:
            yield
        finally:
            self.release(owner)


_cursor_lock = CursorLockManager()


def get_cursor_lock() -> CursorLockManager:
    return _cursor_lock
