"""工程运行会话的互斥、停止与回收。"""

from __future__ import annotations

import threading
from typing import Any


class RuntimeSessionManager:
    """每个工程最多持有一个 Bridge 会话。"""

    def __init__(self) -> None:
        self._sessions: dict[str, Any] = {}
        self._lock = threading.Lock()

    def adopt(self, name: str, session: Any) -> None:
        with self._lock:
            old = self._sessions.get(name)
            if old and old.running:
                raise RuntimeError(f"realtime session already running for {name}")
            if old:
                old.close()
            self._sessions[name] = session

    def get(self, name: str) -> Any | None:
        with self._lock:
            return self._sessions.get(name)

    def stop(self, name: str) -> None:
        with self._lock:
            session = self._sessions.get(name)
        if session:
            session.stop()

    def has_device_session(self) -> bool:
        """声卡互斥也覆盖静态生成宿主；不拦截不占设备的串口和远程 Bridge。"""
        with self._lock:
            return any(getattr(s, "uses_audio_device", False) and s.running
                       for s in self._sessions.values())

    def running_names(self) -> list[str]:
        """构建前检查持有动态库的本机会话。"""
        with self._lock:
            return [name for name, session in self._sessions.items() if session.running and getattr(session, "uses_local_component_build", False)]

    def stop_all(self) -> None:
        with self._lock:
            sessions = list(self._sessions.values())
            self._sessions.clear()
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
