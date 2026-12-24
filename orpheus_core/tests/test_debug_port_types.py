"""Validate the debugger wire boundary for audio, bulk data, and triggers."""

from types import SimpleNamespace

from fastapi import HTTPException
import pytest

from orpheus_core.server.debug_session import _Session, _wire_command


def _case(port_type, channels, frames, *, fmt="f32", direction="input"):
    port = "input_value" if direction == "input" else "published_value"
    ident = {"seq": 19, "node": "observe", "direction": direction, "port": port}
    body = dict(ident, op="snapshot", session_id="test", run_id=4, snapshot_id=12)
    cfg = {
        direction + "_ports": [port],
        "port_signatures": {port: {"type": port_type, "channels": channels,
                                      "frames": frames, "sample_format": fmt}},
    }
    plan = SimpleNamespace(node_configs={"observe": cfg})
    session = SimpleNamespace(plan=plan, snapshot_limit=128, identity={"session_id": "test"},
                              last={"pause_id": 3})
    samples = [float(i) / 128 for i in range(channels * frames)]
    if fmt == "i32":
        samples = [i - 64 for i in range(channels * frames)]
    evt_kind = "ENTER" if direction == "input" else "PUBLISH"
    snap = dict(ident, run_id=4, snapshot_id=12, kind=evt_kind, channels=channels,
                valid_frames=frames, stride=channels, format=fmt, samples=samples, non_finite=0,
                status="ok")
    return session, body, {"state": "PAUSED", "run_id": 4, "pause_id": 3, "snapshot": snap}


@pytest.mark.parametrize("port_type,channels,frames,fmt,direction", [
    ("audio", 1, 1, "f32", "input"),
    ("bulk", 1, 1, "f32", "input"),
    ("bulk", 1, 128, "f32", "input"),
    ("bulk", 4, 32, "i32", "output"),
])
def test_value_snapshot_validates_original_shape_and_samples(port_type, channels, frames, fmt, direction):
    session, command, reply = _case(port_type, channels, frames, fmt=fmt, direction=direction)
    assert _wire_command(command, session.plan) == {"op": "snapshot", "run_id": 4, "snapshot_id": 12}
    snap = _Session._snapshot(session, command, reply)["snapshot"]
    assert (snap["channels"], snap["valid_frames"], snap["format"]) == (channels, frames, fmt)
    assert snap["samples"] == reply["snapshot"]["samples"]
    assert snap["kind"] == ("ENTER" if direction == "input" else "PUBLISH")


def test_trigger_is_not_a_scalar_snapshot_even_if_shape_matches():
    session, command, _ = _case("trigger", 1, 1)
    with pytest.raises(HTTPException) as exc:
        _wire_command(command, session.plan)
    assert exc.value.status_code == 400


@pytest.mark.parametrize("invalid", ["stale_pause", "short_payload", "wrong_port", "float_in_i32"])
def test_bulk_snapshot_never_relabels_or_silently_truncates_malformed_history(invalid):
    session, command, reply = _case("bulk", 4, 32, fmt="i32")
    snap = reply["snapshot"]
    if invalid == "stale_pause":
        reply["pause_id"] += 1
    elif invalid == "short_payload":
        snap["samples"].pop()
    elif invalid == "wrong_port":
        snap["port"] = "not_the_observed_port"
    else:
        snap["samples"][0] = 0.25
    with pytest.raises(HTTPException) as exc:
        _Session._snapshot(session, command, reply)
    assert exc.value.status_code == (409 if invalid in {"stale_pause", "wrong_port"} else 502)
