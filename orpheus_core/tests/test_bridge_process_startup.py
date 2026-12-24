"""Process startup diagnostics without audio devices."""
from pathlib import Path
import sys

import pytest

from orpheus_core.server.bridge_process_session import ProcessBridgeSession


def test_process_startup_preserves_natural_exit_diagnostics(tmp_path: Path):
    log = tmp_path / "startup.log"
    with pytest.raises(RuntimeError) as raised:
        ProcessBridgeSession(
            [sys.executable, "-c",
             "import sys; print('Input device not found: missing-test-device', file=sys.stderr, flush=True); sys.exit(23)"],
            tmp_path, [], expected_id_map_hash=0, log_path=log,
            connect_timeout=1.0, probe_interval=0.0,
        )
    error = str(raised.value)
    assert "exit code 23" in error
    assert "Input device not found: missing-test-device" in error
    assert "Bridge handshake:" in error
    assert "Input device not found: missing-test-device" in log.read_text(encoding="utf-8")


@pytest.mark.skipif(sys.platform != "win32", reason="Windows NTSTATUS")
def test_process_startup_decodes_windows_loader_status_without_stderr(tmp_path: Path):
    # Simulate the actual HRESULT/NTSTATUS reported by a child that never
    # reaches the Bridge endpoint; no physical device is involved.
    with pytest.raises(RuntimeError) as raised:
        ProcessBridgeSession(
            [sys.executable, "-c", "import ctypes; ctypes.windll.kernel32.ExitProcess(0xC0000139)"],
            tmp_path, [], expected_id_map_hash=0, log_path=tmp_path / "startup.log",
            connect_timeout=1.0, probe_interval=0.0,
        )
    error = str(raised.value)
    assert "3221225785" in error or "-1073741511" in error
    assert "0xC0000139 STATUS_ENTRYPOINT_NOT_FOUND" in error
    assert "DLL dependencies" in error
    assert f"Host executable: {sys.executable}" in error
    assert "Bridge handshake:" in error


def test_describe_native_exit_preserves_ordinary_errors():
    from orpheus_core.server.bridge_process_session import describe_native_exit
    assert describe_native_exit(23) == "exit code 23"


@pytest.mark.parametrize(("code", "expected"), [
    (0xC0000139, "STATUS_ENTRYPOINT_NOT_FOUND"),
    (-1073741511, "STATUS_ENTRYPOINT_NOT_FOUND"),
    (0xC0000135, "STATUS_DLL_NOT_FOUND"),
    (0xC000007B, "STATUS_INVALID_IMAGE_FORMAT"),
    (0xC0000142, "STATUS_DLL_INIT_FAILED"),
])
def test_describe_native_exit_decodes_windows_loader_codes(monkeypatch, code, expected):
    from orpheus_core.server import bridge_process_session
    monkeypatch.setattr(bridge_process_session.sys, "platform", "win32")
    assert expected in bridge_process_session.describe_native_exit(code)
