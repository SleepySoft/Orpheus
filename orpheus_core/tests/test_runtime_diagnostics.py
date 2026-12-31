"""Runtime diagnostics report actual stop requests and receive-order log cursors."""
import io
import threading
from collections import deque
from types import SimpleNamespace

import pytest

from orpheus_core.bridge import BridgeSession, LengthPrefixCodec, StreamTransport
from orpheus_core.bridge.core import MAX_LOG_LINES
from orpheus_core.server.bridge_process_session import ProcessBridgeSession


def _diagnostic_session():
    # No native spawn or protocol mock: exercise the pure process diagnostic
    # state with a separately controllable poll result.
    s = ProcessBridgeSession.__new__(ProcessBridgeSession)
    s._execution_lock = threading.Lock()
    s._execution_description = {}
    s._execution_started_at = 10
    s._execution_started_mono = 1
    s._execution_ended_at = None
    s._execution_ended_mono = None
    s._execution_exit_code = None
    s._stop_requested = None
    proc = SimpleNamespace(returncode=None)
    proc.poll = lambda: proc.returncode
    s.proc = proc
    s.configure_execution(mode="offline_live", planned_frames=14400000,
                          sample_rate=48000, duration_source="plan", time_cap_seconds=300.5)
    return s, proc


@pytest.mark.parametrize("requested,code,expected", [
    (None, 0, "process_exit"),
    ("user_stop", 0, "user_stop"),
    ("time_cap", 0, "time_cap"),
    ("server_shutdown", 0, "server_shutdown"),
    (None, 23, "process_error"),
    ("user_stop", 23, "process_error"),
])
def test_execution_cause_and_monotonic_elapsed(monkeypatch, requested, code, expected):
    from orpheus_core.server import bridge_process_session as mod
    clock = [2, 20]
    monkeypatch.setattr(mod.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(mod.time, "time", lambda: clock[1])
    s, proc = _diagnostic_session()
    initial = s.execution_metadata()
    assert initial["planned_seconds"] == 300 and initial["elapsed_seconds"] == 1
    assert initial["ended_at"] is None and initial["stop_reason"] is None
    if requested:
        s.mark_stop_requested(requested)
        # A later cleanup or timer cannot overwrite the first real request.
        s.mark_stop_requested("cleanup")
        assert s.execution_metadata()["stop_requested"] == requested
    proc.returncode = code
    clock[:] = [5, 40]
    final = s.execution_metadata()
    assert final["stop_requested"] == requested and final["stop_reason"] == expected
    assert final["ended_at"] == 40 and final["elapsed_seconds"] == 4
    clock[:] = [100, 2000]
    s.mark_stop_requested("user_stop")  # already exited; do not fabricate intent
    assert s.execution_metadata() == final


def test_native_and_bridge_logs_share_receive_sequence_and_ring():
    # Construct base session with in-memory transport; invoke stderr receiver
    # on the same base ring to exercise actual append/snapshot logic.
    s = ProcessBridgeSession.__new__(ProcessBridgeSession)
    s._endpoint_logs = deque(maxlen=500)
    written = []
    s._endpoint_log_sink = SimpleNamespace(emit=written.append)
    s.proc = SimpleNamespace(stderr=io.BytesIO(b"same\nsame\n"))
    BridgeSession.__init__(s, StreamTransport(io.BytesIO(), io.BytesIO()),
                           LengthPrefixCodec(), [], probe_interval=0)
    try:
        s._log("bridge")
        s._read_stderr()
        s._log("bridge")
        snapshot = BridgeSession.snapshot(s, max_logs=4)
        assert snapshot["logs"] == ["bridge", "same", "same", "bridge"]
        assert snapshot["log_end_seq"] - snapshot["log_start_seq"] == 4
        assert written == ["same", "same"]  # endpoint file sink sees each line once
        for i in range(MAX_LOG_LINES + 5):
            s._log(str(i))
        snapshot = BridgeSession.snapshot(s, max_logs=MAX_LOG_LINES)
        assert len(snapshot["logs"]) == MAX_LOG_LINES
        assert snapshot["logs"][-1] == str(MAX_LOG_LINES + 4)
        assert snapshot["log_end_seq"] - snapshot["log_start_seq"] == MAX_LOG_LINES
        empty = BridgeSession.snapshot(s, max_logs=0)
        assert empty["logs"] == [] and empty["log_start_seq"] == empty["log_end_seq"]
    finally:
        BridgeSession.close(s)

def test_snapshot_never_contradicts_observed_exit_or_invents_transport_exit(monkeypatch):
    s, proc = _diagnostic_session()
    proc.pid = 123
    s.hello = {}
    s.identity = {}
    s.identity_verified = True
    # Transport might disconnect before the actual process exits.
    monkeypatch.setattr(BridgeSession, "snapshot", lambda self, max_logs=200: {"running": False})
    unknown = s.snapshot()
    assert unknown["running"] is False and unknown["exit_code"] is None
    assert unknown["execution"]["ended_at"] is None
    assert unknown["execution"]["stop_reason"] is None
    # The base transport can report running just before a real process exit.
    monkeypatch.setattr(BridgeSession, "snapshot", lambda self, max_logs=200: {"running": True})
    proc.returncode = 17
    ended = s.snapshot()
    assert ended["running"] is False and ended["exit_code"] == 17
    assert ended["execution"]["ended_at"] is not None
    assert ended["execution"]["stop_reason"] == "process_error"
