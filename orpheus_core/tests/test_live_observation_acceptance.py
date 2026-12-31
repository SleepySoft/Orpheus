"""Independent acceptance of a live publication recording, not probe polling.

Run with pytest -q -s orpheus_core/tests/test_live_observation_acceptance.py.
Uses only newly named public fixtures (no hardware or existing workspace projects).
Optionally set ORPHEUS_LIVE_TEST_ROOT to an isolated public checkout with native build.
"""
from __future__ import annotations

import json
import math
import os
from pathlib import Path
import shutil
import struct
import time
import uuid

import pytest
import yaml
from editor_client import EditorClient
from orpheus_core.server.app import create_app
from orpheus_core.server import live_observation as live

ROOT = Path(os.environ.get("ORPHEUS_LIVE_TEST_ROOT", Path(__file__).resolve().parents[2])).resolve()
WIRE = struct.Struct("<4sIQQQQQdIIII")
UNKNOWN = (1 << 64) - 1


def _ok(response):
    assert response.is_success, (response.status_code, response.text)
    return response.json()


def _sample(sequence, frame, values, rate=48000., track=0, epoch=1):
    payload = struct.pack(f"<{len(values)}f", *values)
    return WIRE.pack(b"OLV1", 1, sequence, frame, frame, frame // 24, epoch,
                     rate, track, len(values), 0, len(payload)) + payload


def test_recording_pixels_preserve_impulse_and_real_gap(tmp_path):
    """One 48kHz second, 600 pixels, one 24-frame hole and one sample spike."""
    run_id = "a" * 32
    req, artifact = live.paths(tmp_path, run_id)
    req.parent.mkdir(parents=True)
    target = dict(node="tone", kind="output", name="out", mode="publication", every=1,
                  rate=48000., channels=1, frame_capacity=24)
    cfg = dict(run_id=run_id, live=True, max_bytes=1024*1024, plan_identity={},
               tracks=[target], track_metadata=[target])
    req.write_text(json.dumps(cfg), encoding="utf8")
    header = dict(format="orpheus-live-f32-v1", schema=1, run_id=run_id,
                  max_bytes=cfg["max_bytes"], tracks=[dict(target, dtype="f32", interleaved=True)])
    with artifact.open("wb") as f:
        f.write((json.dumps(header)+"\n").encode())
        for i in range(2000):
            start = 24*i
            if i == 500:
                f.write(WIRE.pack(b"OLV1", 2, i+1, UNKNOWN, UNKNOWN, UNKNOWN, UNKNOWN,
                                  48000., 0, 1, 0, 0))
                continue
            values = [0.] * 24
            if start <= 24001 < start+24:
                values[24001-start] = 0.9875
            f.write(_sample(i+1, start, values))
        footer = json.dumps(dict(status="complete", tracks=[dict(frames=47976)])).encode()
        f.write(WIRE.pack(b"OLV1", 3, 0, 0, 0, 0, 0, 0., 0xffffffff, 0, 0, len(footer)))
        f.write(footer)
    files = (req, artifact, cfg)
    view = live.window(tmp_path, files, seconds=1., pixels=600)
    assert view["rate"] == 48000 and view["start_frame"] == 0 and view["end_frame"] == 48000
    segments = view["segments"]
    assert [(seg["start_frame"], seg["end_frame"]) for seg in segments] == [(0, 12000), (12024, 48000)]
    bins = [b for seg in segments for b in seg["bins"]]
    assert len(bins) <= 602
    peak = max(bins, key=lambda b: b["max"])
    assert peak["start"] <= 24001 < peak["end"] and peak["max"] == pytest.approx(0.9875)
    assert sum(b["count"] for b in bins) == 47976
    assert any(g.get("start_frame") == 12000 and g.get("end_frame") == 12024 for g in view["gaps"])
    assert (12024-12000)/view["rate"] == pytest.approx(.0005)
    raw = live.window(tmp_path, files, start=23995, end=24010, pixels=0)
    assert raw["segments"][0]["values"] == pytest.approx([0.]*6 + [.9875] + [0.]*8)
    # A stale / truncated output cannot be reported complete.
    with artifact.open("rb+") as f:
        f.truncate(artifact.stat().st_size - 10)
    assert live.status(tmp_path, files, running=False)["status"] == "incomplete"
    print("Fixture: 1s at 600px, exact spike 0.9875, 24-frame/0.5ms gap, 47976 actual frames")


def _new_project(document=None, example=None):
    name = "test_live_acceptance_" + uuid.uuid4().hex[:12]
    path = ROOT / "workspace" / name
    if example:
        shutil.copytree(ROOT / "examples" / example, path)
        data = yaml.safe_load((path / "project.yaml").read_text(encoding="utf8"))
        data["active_environment"] = next(n for n,p in data["environment_files"].items() if p.endswith("realtime_850.yaml"))
        (path / "project.yaml").write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf8")
    else:
        path.mkdir(parents=True)
        (path / "project.yaml").write_text(yaml.safe_dump(document, allow_unicode=True, sort_keys=False), encoding="utf8")
    return name, path


def _cleanup(path):
    assert path.resolve().parent == (ROOT / "workspace").resolve() and path.name.startswith("test_live_acceptance_")
    shutil.rmtree(path)


def _wait(check, seconds=30, interval=.15):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        value = check()
        if value:
            return value
        time.sleep(interval)
    pytest.fail("Live acceptance timed out")


def _start(client, base, selectors, duration, budget):
    targets = _ok(client.post(base + "/observations/targets"))
    catalog = {(t["node"], t["name"]): t for t in targets["targets"] if t["kind"] == "output"}
    tracks = []
    for node, name in selectors:
        assert "publication" in catalog[(node,name)]["modes"]
        tracks.append(dict(node=node, name=name, kind="output", mode="publication", every=1))
    cfg = dict(schema=1, revision=targets["revision"], plan_identity=targets["plan_identity"],
               duration_seconds=duration, max_bytes=budget, tracks=tracks)
    job_id = _ok(client.post(base + "/jobs",json=dict(operation="run",pace=True,observation=cfg)))["job_id"]
    def finished():
        job = _ok(client.get("/api/jobs/" + job_id))
        return job if job["state"] != "running" else None
    job = _wait(finished, seconds=240)
    assert job["state"] == "done", job
    obs = job["result"]["observation"]
    return obs, base+"/observations/"+obs["run_id"]+"/live"


def _download(client, base, obs):
    response = client.get(base + "/files/" + obs["artifact"])
    assert response.status_code == 200
    data = response.content
    assert len(data) <= obs["max_bytes"]
    line, _, body = data.partition(b"\n")
    header = json.loads(line)
    assert header["run_id"] == obs["run_id"]
    assert header["format"] == "orpheus-live-f32-v1"
    offset, records, footer = 0, [], None
    while offset < len(body):
        assert offset + WIRE.size <= len(body), "incomplete header"
        (magic,typ,seq,frame,gf,tick,epoch,rate,tr,frames,flags,nbytes) = WIRE.unpack_from(body,offset)
        assert magic == b"OLV1"
        offset += WIRE.size
        payload=body[offset:offset+nbytes]; assert len(payload) == nbytes
        offset+=nbytes
        if typ == 1:
            assert nbytes == 4*frames*header["tracks"][tr]["channels"]
            records.append(dict(seq=seq,frame=frame,epoch=epoch,rate=rate,track=tr,frames=frames,
                                values=struct.unpack(f"<{nbytes//4}f",payload)))
        elif typ == 3:
            assert offset == len(body)
            footer = json.loads(payload)
        else:
            assert typ == 2 and nbytes == 0
    assert footer is not None
    return header, records, footer, len(data)


def _require_native():
    executable = ROOT / "build" / ("orpheus_runtime.exe" if os.name == "nt" else "orpheus_runtime")
    if not executable.is_file():
        pytest.skip("native runtime not built")


def test_live_sine_recording_actual_api():
    _require_native()
    document=dict(version="0.1.0", sample_rate=48000, block_size=24, flow_mode="task_sequence",
                  graph=dict(nodes=[dict(id="tone",component="orpheus.builtin.signal_gen",params=dict(
                      channels=1,sample_rate=48000,frequency=440.,amplitude=.25,duration_s=4.)),
                      dict(id="sink",component="orpheus.builtin.null_sink",params=dict(channels=1))],
                      connections=[{"from":"tone:out","to":"sink:in"}]))
    name, path = _new_project(document)
    base = f"/api/projects/{name}"
    try:
        with EditorClient(create_app(ROOT)) as client:
            obs, endpoint = _start(client,base,[("tone","out")],1.,4*1024*1024)
            def latest():
                result = _ok(client.get(base+"/rt/status"))
                return result if result.get("observation",{}).get("status") == "full" else None
            full = _wait(latest,seconds=8)
            assert full["running"], "Recording duration limit stopped the DSP prematurely"
            _ok(client.post(base+"/rt/stop"))
            header, rows, footer, total_bytes = _download(client,base,obs)
            assert footer["status"] == "duration_limit"
            assert sum(r["frames"] for r in rows) == 48000
            assert len(rows) == 2000
            assert all(r["rate"] == 48000 and r["frames"] == 24 for r in rows)
            assert [r["seq"] for r in rows] == list(range(1,2001))
            assert [r["frame"] for r in rows] == list(range(0,48000,24))
            samples=[v for r in rows for v in r["values"]]
            # Original generator accumulates float32 phase. Allow its bounded
            # roundoff, not arbitrary discontinuities or a zero-filled stream.
            error=max(abs(v-.25*math.sin(2*math.pi*440*i/48000)) for i,v in enumerate(samples))
            assert error < .002, error
            window=_ok(client.get(endpoint,params=dict(start=100,end=200,pixels=0)))
            assert window["segments"][0]["values"] == pytest.approx(samples[100:200],abs=1e-7)
            print(f"Native sine: frames={len(samples)}, bytes={total_bytes}, maximum_error={error:.7g}, DSP still running when recorder full")
    finally:
        _cleanup(path)


def test_live_ehc_learning_recording_actual_api():
    _require_native()
    name, path = _new_project(example="19_ehc_learning")
    base = f"/api/projects/{name}"
    def rms(values): return math.sqrt(math.fsum(v*v for v in values)/len(values))
    try:
        with EditorClient(create_app(ROOT)) as client:
            obs, endpoint = _start(client,base,[("dry_rms","out"),("mic_rms","out"),
                                               ("spk_rms","out"),("mic_observe_rate","out")],15.,24*1024*1024)
            def get_window(track, seconds=.10):
                return _ok(client.get(endpoint,params=dict(track=track,seconds=seconds,pixels=0)))
            def samples(w): return [v for s in w["segments"] for v in s["values"]]
            def baseline():
                w=get_window(2)
                return w if w["available_end"]>=12000 and samples(w) else None
            frozen=_wait(baseline,seconds=10)
            assert max(map(abs,samples(frozen))) == 0
            assert rms(samples(get_window(1))) > .08
            w_before = _ok(client.get(endpoint,params=dict(track=1,start=2400,end=4800,pixels=0)))
            runtime=_ok(client.get(base+"/rt/status"))
            session_id=runtime.get("session_id")
            def param(name,value):
                request=dict(node="anc__weights",param=name,value=value)
                if session_id: request["session_id"]=session_id
                _ok(client.post(base+"/rt/param",json=request))
            param("step_size",.018)
            param("learning_enabled",True)
            def converged():
                w=get_window(1)
                return w if w["available_end"] > frozen["available_end"]+24000 and rms(samples(w)) < .02 else None
            final=_wait(converged,seconds=10,interval=.25)
            assert rms(samples(get_window(2))) > .05
            assert final["available_end"] > frozen["available_end"]
            after=_ok(client.get(endpoint,params=dict(track=1,start=2400,end=4800,pixels=0)))
            assert after["segments"] == w_before["segments"], "Historical view changed while DSP advanced"
            _ok(client.post(base+"/rt/stop"))
            header, rows, footer, nbytes = _download(client,base,obs)
            fourth=[r for r in rows if r["track"]==3]
            assert fourth and all(r["rate"]==12000 and r["frames"]==6 for r in fourth)
            assert [r["frame"] for r in fourth] == list(range(0,6*len(fourth),6))
            assert (fourth[1]["frame"]-fourth[0]["frame"])/fourth[1]["rate"] == pytest.approx(.0005)
            again=_ok(client.get(endpoint,params=dict(track=1,start=2400,end=4800,pixels=0)))
            assert again["segments"] == w_before["segments"]
            assert len({r["epoch"] for r in fourth}) == 1
            print(f"Native EHC: baseline residual RMS={rms(samples(w_before)):.6g}, converged RMS={rms(samples(final)):.6g}, 12kHz frames={len(fourth)*6}, total bytes={nbytes}, saved history intact")
    finally:
        _cleanup(path)
