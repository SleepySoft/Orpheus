"""工程运行会话的互斥、停止与回收。"""

from __future__ import annotations

import os
import threading
from typing import Any


class RuntimeSessionManager:
    """每个工程最多持有一个 Bridge 会话。"""

    def __init__(self) -> None:
        self._sessions: dict[str, Any] = {}
        self._starting: dict[str, tuple[object, bool]] = {}
        self._lock = threading.Lock()

    @staticmethod
    def _key(name: str) -> str:
        # Windows project paths are case-insensitive; POSIX names are not.
        return name.casefold() if os.name == "nt" else name

    @staticmethod
    def _session_busy(session: Any) -> bool:
        if session.running:
            return True
        # A local transport may disconnect before its child exits. Do not
        # allow a new host/delete while the old PID can still touch files.
        poll = getattr(getattr(session, "proc", None), "poll", None)
        return callable(poll) and poll() is None

    def _running_locked(self, key: str) -> bool:
        return any(self._key(name) == key and self._session_busy(session)
                   for name, session in self._sessions.items())

    def reserve(self, name: str, *, runtime: bool = True) -> object:
        """Reserve one project's entire compile/build/launch, not the server."""
        key = self._key(name)
        with self._lock:
            if key in self._starting or self._running_locked(key):
                raise RuntimeError("Project already running or starting; stop it first")
            token = object()
            self._starting[key] = (token, runtime)
            return token

    def release(self, name: str, token: object) -> None:
        key = self._key(name)
        with self._lock:
            current = self._starting.get(key)
            if current is not None and current[0] is token:
                del self._starting[key]

    def is_starting(self, name: str) -> bool:
        # A debug-open reservation belongs to the debugger's status API.
        with self._lock:
            reservation = self._starting.get(self._key(name))
            return bool(reservation is not None and reservation[1])

    def is_reserved(self, name: str) -> bool:
        with self._lock:
            return self._key(name) in self._starting

    def is_busy(self, name: str) -> bool:
        key = self._key(name)
        with self._lock:
            return key in self._starting or self._running_locked(key)

    def adopt(self, name: str, session: Any) -> None:
        with self._lock:
            key = self._key(name)
            previous_name = next((n for n in self._sessions if self._key(n) == key), name)
            old = self._sessions.get(previous_name)
            if old and self._session_busy(old):
                raise RuntimeError(f"realtime session already running for {name}")
            if old:
                old.close()
                self._sessions.pop(previous_name, None)
            self._sessions[name] = session

    def status(self, name: str) -> tuple[Any | None, bool]:
        with self._lock:
            key = self._key(name)
            session = next((session for n, session in self._sessions.items()
                            if self._key(n) == key), None)
            reservation = self._starting.get(key)
            return session, bool(reservation is not None and reservation[1])

    def get(self, name: str) -> Any | None:
        return self.status(name)[0]

    def forget_stopped(self, name: str) -> None:
        """Remove a deleted project's historical session without stopping a live one."""
        key = self._key(name)
        with self._lock:
            previous_name = next((n for n in self._sessions if self._key(n) == key), None)
            session = self._sessions.get(previous_name)
            if session is None or self._session_busy(session):
                return
            self._sessions.pop(previous_name, None)
        session.close()

    def stop(self, name: str) -> None:
        session = self.get(name)
        if session:
            session.stop()

    def has_device_session(self) -> bool:
        """声卡互斥也覆盖静态生成宿主；不拦截不占设备的串口和远程 Bridge。"""
        with self._lock:
            return any(getattr(s, "uses_audio_device", False) and self._session_busy(s)
                       for s in self._sessions.values())

    def running_names(self) -> list[str]:
        """构建前检查持有动态库的本机会话。"""
        with self._lock:
            return [name for name, session in self._sessions.items() if self._session_busy(session) and getattr(session, "uses_local_component_build", False)]

    def stop_all(self) -> None:
        with self._lock:
            sessions = list(self._sessions.values())
            self._sessions.clear()
            self._starting.clear()
        for session in sessions:
            try:
                mark_stop = getattr(session, "mark_stop_requested", None)
                if mark_stop is not None:
                    mark_stop("server_shutdown")
                session.stop()
            except Exception:
                try:
                    session.close()
                except Exception:
                    pass
