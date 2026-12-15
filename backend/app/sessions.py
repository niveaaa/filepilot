"""In-memory browser sessions and their safe file/message metadata."""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Any


@dataclass
class SessionState:
    session_id: str
    created_at: float = field(default_factory=time.time)
    touched_at: float = field(default_factory=time.time)
    files: dict[str, dict[str, Any]] = field(default_factory=dict)
    uploads: dict[str, dict[str, Any]] = field(default_factory=dict)
    messages: list[dict[str, Any]] = field(default_factory=list)


class SessionRegistry:
    """Simple single-process session registry with idle expiry."""

    def __init__(self, retention_seconds: int = 24 * 60 * 60) -> None:
        self.retention_seconds = retention_seconds
        self._sessions: dict[str, SessionState] = {}
        self._lock = threading.RLock()

    def create(self, session_id: str) -> SessionState:
        with self._lock:
            state = SessionState(session_id=session_id)
            self._sessions[session_id] = state
            return state

    def get(self, session_id: str | None) -> SessionState | None:
        if not session_id:
            return None
        with self._lock:
            state = self._sessions.get(session_id)
            if state is None:
                return None
            if time.time() - state.touched_at > self.retention_seconds:
                del self._sessions[session_id]
                return None
            state.touched_at = time.time()
            return state

    def purge_expired(self) -> int:
        cutoff = time.time() - self.retention_seconds
        with self._lock:
            expired = [key for key, value in self._sessions.items() if value.touched_at < cutoff]
            for key in expired:
                del self._sessions[key]
            return len(expired)
