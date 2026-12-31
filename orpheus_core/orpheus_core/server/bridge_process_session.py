"""后端拥有的 Bridge 子进程会话：握手、日志与升级停止。"""

from __future__ import annotations

import subprocess
import sys
import threading
import time
from collections import deque
from pathlib import Path
from typing import Any, Sequence

from orpheus_core.bridge import (
    AsyncFileLogSink,
    BridgeSession,
    LengthPrefixCodec,
    ProcessTransport,
)


# These are NTSTATUS process exit codes, not ordinary application error codes.
# Windows can terminate during executable/DLL initialization before stderr or
# the Bridge endpoint have even been created.
_WINDOWS_LOADER_STATUS = {
    0xC0000139: ("STATUS_ENTRYPOINT_NOT_FOUND", "A required executable/DLL entry point could not be resolved."),
    0xC0000135: ("STATUS_DLL_NOT_FOUND", "A required DLL could not be found."),
    0xC000007B: ("STATUS_INVALID_IMAGE_FORMAT", "An executable/DLL has an invalid or incompatible image format."),
    0xC0000142: ("STATUS_DLL_INIT_FAILED", "A DLL failed to initialize."),
}


def describe_native_exit(returncode: int) -> str:
    result = f"exit code {returncode}"
    if sys.platform != "win32":
        return result
    # Some callers report the signed equivalent of the 32-bit NTSTATUS.
    status = returncode & 0xFFFFFFFF
    loader = _WINDOWS_LOADER_STATUS.get(status)
    if loader:
        name, explanation = loader
        result += f" / 0x{status:08X} {name}: {explanation}"
        result += (" Check the host and its DLL dependencies (including their architecture,"
                   " compiler runtime version and DLLs adjacent to the executable)."
                   " Run the host directly with --list-devices for orpheus_rt_host"
                   " to isolate startup from the audio graph. Do not change audio parameters"
                   " to resolve this loader error.")
    return result


class ProcessBridgeSession(BridgeSession):
    def __init__(
        self,
        argv: Sequence[str],
        cwd: Path,
        id_map: list[dict[str, Any]],
        *,
        expected_id_map_hash: int,
        expected_graph_hash: int | None = None,
        log_path: Path,
        connect_timeout: float = 10.0,
        probe_interval: float = 0.2,
        auto_stop_after: float | None = None,
    ):
        self._endpoint_logs: deque[str] = deque(maxlen=500)
        self._execution_lock = threading.Lock()
        self._execution_description: dict[str, Any] = {}
        self._execution_started_at = time.time()
        self._execution_started_mono = time.monotonic()
        self._execution_ended_at: float | None = None
        self._execution_ended_mono: float | None = None
        self._stop_requested: str | None = None
        self._execution_exit_code: int | None = None
        self._endpoint_log_sink = AsyncFileLogSink(log_path, include_timestamp=True)
        transport = ProcessTransport(argv, cwd=cwd, stderr=subprocess.PIPE)
        self.proc = transport.process
        super().__init__(
            transport,
            LengthPrefixCodec(),
            id_map,
            call_timeout=0.5,
            call_retries=max(1, int(connect_timeout / 0.5)),
            probe_interval=probe_interval,
        )
        self._stderr_thread = threading.Thread(target=self._read_stderr, daemon=True)
        self._stderr_thread.start()
        try:
            self.connect(expected_id_map_hash=expected_id_map_hash, expected_graph_hash=expected_graph_hash)
        except Exception as exc:
            # Windows may report EINVAL on a pipe whose child already exited.
            # Observe natural exit *before* cleanup terminates the process.
            exit_code = self.proc.poll()
            if exit_code is None:
                try:
                    exit_code = self.proc.wait(timeout=0.2)
                except subprocess.TimeoutExpired:
                    pass
            if exit_code is not None:
                self._stderr_thread.join(timeout=1.0)
            detail = "\n".join(list(self._endpoint_logs)[-12:])[-2000:]
            detail = "".join(ch for ch in detail if ch in "\n\t" or ch.isprintable()).strip()
            self.close()
            if exit_code is not None:
                primary = f"Native host exited before Bridge handshake ({describe_native_exit(exit_code)})"
                if detail:
                    primary += f": {detail}"
                raise RuntimeError(f"{primary}\nHost executable: {argv[0]}\nBridge handshake: {exc}") from exc
            raise
        self._auto_stop_timer: threading.Timer | None = None
        if auto_stop_after is not None and auto_stop_after > 0:
            self._auto_stop_timer = threading.Timer(auto_stop_after, self.stop,
                                                   kwargs={"reason": "time_cap"})
            self._auto_stop_timer.daemon = True
            self._auto_stop_timer.start()

    def _read_stderr(self) -> None:
        stream = self.proc.stderr
        if stream is None:
            return
        while True:
            raw = stream.readline()
            if not raw:
                break
            line = raw.decode("utf-8", errors="replace").rstrip("\r\n")
            self._endpoint_logs.append(line)  # startup failure diagnostic tail
            self._append_log(line)  # same receive-order ring as Bridge messages
            self._endpoint_log_sink.emit(line)

    def configure_execution(self, *, mode: str, planned_frames: int | None,
                            sample_rate: int | None, duration_source: str,
                            time_cap_seconds: float | None = None,
                            environment: str | None = None,
                            project_revision: str | None = None) -> None:
        """Describe the launch plan, not a measured native sample counter."""
        with self._execution_lock:
            self._execution_description = {
                "mode": mode,
                "environment": environment,
                "project_revision": project_revision,
                "planned_frames": planned_frames,
                "sample_rate": sample_rate,
                "planned_seconds": planned_frames / sample_rate
                if planned_frames is not None and sample_rate else None,
                "duration_source": duration_source,
                "time_cap_seconds": time_cap_seconds,
            }

    def _observe_exit_locked(self) -> None:
        code = self.proc.poll()
        if code is not None and self._execution_ended_at is None:
            # First observed process exit; may lag actual exit by the polling
            # interval. Monotonic elapsed time is immune to wall-clock changes.
            self._execution_exit_code = code
            self._execution_ended_at = time.time()
            self._execution_ended_mono = time.monotonic()

    def mark_stop_requested(self, reason: str) -> None:
        with self._execution_lock:
            self._observe_exit_locked()
            if self._execution_ended_at is None and self._stop_requested is None:
                self._stop_requested = reason

    def execution_metadata(self) -> dict[str, Any]:
        with self._execution_lock:
            self._observe_exit_locked()
            ended = self._execution_ended_at
            if ended is None:
                reason = None
            elif self._execution_exit_code != 0:
                reason = "process_error"
            else:
                reason = self._stop_requested or "process_exit"
            elapsed = ((self._execution_ended_mono if self._execution_ended_mono is not None
                        else time.monotonic()) - self._execution_started_mono)
            return {
                **self._execution_description,
                "started_at": self._execution_started_at,
                "ended_at": ended,
                "elapsed_seconds": max(0.0, elapsed),
                "stop_requested": self._stop_requested,
                "stop_reason": reason,
            }

    def stop(self, timeout: float = 3.0, *, reason: str = "internal_stop") -> None:
        self.mark_stop_requested(reason)
        self._capture_final_faults(timeout)
        timer = getattr(self, "_auto_stop_timer", None)
        if timer is not None and timer is not threading.current_thread():
            timer.cancel()
        if self.proc.poll() is None and self.hello is not None:
            try:
                self.stop_endpoint()
                self.proc.wait(timeout=timeout)
            except Exception:
                self.proc.terminate()
                try:
                    self.proc.wait(timeout=2.0)
                except subprocess.TimeoutExpired:
                    self.proc.kill()
                    self.proc.wait(timeout=2.0)
        self.close()

    def close(self) -> None:
        if getattr(self, "_closed", None) is not None and self._closed.is_set():
            return
        self.mark_stop_requested("cleanup")
        super().close()
        if self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=2.0)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(timeout=2.0)
        if hasattr(self, "_stderr_thread"):
            self._stderr_thread.join(timeout=1.0)
        if hasattr(self, "_endpoint_log_sink"):
            self._endpoint_log_sink.close()
        with self._execution_lock:
            self._observe_exit_locked()

    def snapshot(self, max_logs: int = 200) -> dict[str, Any]:
        result = super().snapshot(max_logs=max_logs)
        result["execution"] = self.execution_metadata()
        result["exit_code"] = self._execution_exit_code
        result["running"] = result["execution"]["ended_at"] is None and result["running"]
        result["pid"] = self.proc.pid
        result["endpoint_ready"] = self.hello is not None
        result["bridge_ready"] = self.identity is not None and self.identity_verified
        return result
