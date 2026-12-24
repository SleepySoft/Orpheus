import struct
import threading

import pytest

from orpheus_core.bridge import BridgeSession
from orpheus_core.link import message


def test_host_audio_payload_distinguishes_no_ring_and_zero_level():
    no_ring = message.decode_host_audio(struct.pack("<6I", 0, 0, 0, 0, 0, 0))
    empty = message.decode_host_audio(struct.pack("<6I", 1, 0, 0, 4800, 0, 0))
    assert no_ring["bridge"] is False and empty["bridge"] is True
    assert empty["capacity"] == 4800
    with pytest.raises(ValueError):
        message.decode_host_audio(struct.pack("<6I", 1, 1, 9, 8, 0, 0))
    with pytest.raises(ValueError):
        message.decode_host_audio(b"")
    with pytest.raises(ValueError):
        message.decode_host_audio(struct.pack("<6I", 0, 0, 1, 0, 0, 0))


def test_host_audio_optional_probe_poll_no_stale_or_graph_probe_loss():
    # Pure transport-independent polling seam: no audio hardware or background thread.
    session = object.__new__(BridgeSession)
    session.identity_verified = True
    session.hello = {"capabilities": 0}
    session._id_map = []
    session._condition = threading.Condition()
    session._probes = {"level_meter": {"rms": 0.2}}
    calls = []
    payload = struct.pack("<6I", 1, 1, 1440, 4800, 3, 4)

    def call(route):
        calls.append(route)
        return {"payload": payload}

    session.call = call
    session._check_ok = lambda *_: None
    assert session.poll_observations() == 0 and calls == []
    assert "__host__" not in session._probes
    session.hello["capabilities"] = message.CAP_HOST_AUDIO
    assert session.poll_observations() == 1 and calls == [message.ROUTE_HOST_AUDIO]
    assert session._probes["__host__"]["rb"]["level"] == 1440
    assert session._probes["level_meter"] == {"rms": 0.2}
    payload = b"bad"
    assert session.poll_observations() == 0
    assert "__host__" not in session._probes
    assert session._probes["level_meter"] == {"rms": 0.2}
