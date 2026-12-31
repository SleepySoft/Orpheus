"""Opt-in public native paced capture and deterministic producer stress checks.

ORPHEUS_LIVE_NATIVE_TEST=1 builds an isolated host/components and native test;
it never modifies the active build, workspace, or editor process.
"""
import json
import math
import os
from pathlib import Path
import struct
import subprocess
import time
import uuid

import pytest

from orpheus_core.builder import ComponentBuilder
from orpheus_core.compiler import GraphCompiler
from orpheus_core.project import ProjectLoader
from orpheus_core.registry import Registry
from orpheus_core.server.bridge_process_session import ProcessBridgeSession
from orpheus_core.subgraph import flatten_project


pytestmark = pytest.mark.skipif(os.environ.get("ORPHEUS_LIVE_NATIVE_TEST") != "1",
                                reason="native isolated build opt-in")
ROOT = Path(__file__).resolve().parents[2]
EXE = ".exe" if os.name == "nt" else ""
RECORD = struct.Struct("<4sIQQQQQdIIII")


@pytest.fixture(scope="module")
def native(tmp_path_factory):
    folder = tmp_path_factory.mktemp("live_native")
    r = Registry([ROOT / "components"])
    r.scan()
    nodes = [
        ("clock", "task_source", {"period_frames": 24, "duration_s": 1.0}),
        ("hz", "scalar_source", {"value": 440.0}),
        ("osc", "quadrature_oscillator", {"frequency_scale": 1.0, "harmonic_order": 1}),
        ("decim", "resample", {"channels": 2, "factor": 4, "input_frames": 24,
                                "output_frames": 6, "mode": 0}),
        ("scope", "probe_waveform", {"channels": 2}),
    ]
    connections = [("clock:out", "hz:tick"), ("hz:out", "osc:rpm"),
                   ("clock:out", "osc:run"), ("osc:out", "decim:in"),
                   ("clock:out", "decim:tick"), ("decim:out", "scope:in")]
    doc = {"version": "0.1.0", "metadata": {"name": "live capture test"},
           "sample_rate": 48000, "block_size": 24, "target": "win",
           "flow_mode": "task_sequence",
           "graph": {
               "nodes": [{"id": n, "component": "orpheus.builtin." + c, "params": p}
                         for n, c, p in nodes],
               "connections": [{"from": a, "to": b, **({"propagate_drive": False} if a == "hz:out" else {})}
                               for a, b in connections]}}
    plan = GraphCompiler(r).compile(flatten_project(ProjectLoader(r).load_document(doc, folder / "test.yaml"), r),
                                    backend="dynamic")
    plan_path = folder / "plan.json"
    plan_path.write_text(json.dumps(plan.__dict__), encoding="utf-8")
    builder = ComponentBuilder(ROOT, folder / "build", r)
    exe = builder.build_dir / ("orpheus_runtime" + EXE)
    builder.build_components(["orpheus.builtin." + c for _, c, _ in nodes],
                             runtime_target=("orpheus_runtime", exe))
    smoke = builder._run_cmake(["cmake", "--build", str(builder.build_dir),
                                "--parallel", "8", "--target", "live_observation_smoke"])
    assert smoke.returncode == 0, smoke.stdout + smoke.stderr
    return folder, builder.build_dir, exe, plan_path, plan


def config_files(folder, *, duration=None, budget=128*1024*1024, nodes=("osc", "decim")):
    run = uuid.uuid4().hex
    config, artifact = folder / (run + ".json"), folder / (run + ".olv")
    doc = dict(schema=1, run_id=run, max_bytes=budget,
               tracks=[dict(node=n, name="out", kind="output", mode="publication", every=1) for n in nodes])
    if duration is not None:
        doc["duration_frames"] = duration
    config.write_text(json.dumps(doc), encoding="utf-8")
    return config, artifact


def read_capture(path):
    with path.open("rb") as stream:
        header = json.loads(stream.readline())
        data = stream.read()
    records = []
    cursor = 0
    while cursor + RECORD.size <= len(data):
        magic, kind, seq, frame, graph, tick, epoch, rate, track, frames, flags, size = RECORD.unpack_from(data, cursor)
        assert magic == b"OLV1"
        end = cursor + RECORD.size + size
        if end > len(data):
            break
        payload = data[cursor+RECORD.size:end]
        records.append((kind, seq, frame, graph, tick, epoch, rate, track, frames, flags, payload))
        cursor = end
    return header, records


def launch(native, config, artifact):
    folder, build, exe, plan_path, plan = native
    return ProcessBridgeSession([str(exe), str(plan_path), str(build / "components"),
                                 "--bridge-stdio", "--pace", "--live-observe-config", str(config),
                                 "--live-observe-output", str(artifact)], folder, plan.id_map,
                                expected_graph_hash=plan.bridge_identity["graph_hash"],
                                expected_id_map_hash=plan.bridge_identity["id_map_hash"],
                                log_path=artifact.with_suffix(".log"), probe_interval=0)


def footer_wait(path):
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        header, rows = read_capture(path)
        if rows and rows[-1][0] == 3:
            return header, rows[:-1], json.loads(rows[-1][-1])
        time.sleep(.02)
    pytest.fail("capture footer not written")


def test_paced_dual_rate_exact_samples_and_early_duration(native):
    config, artifact = config_files(native[0], duration=9600)
    session = launch(native, config, artifact)
    try:
        header, records, footer = footer_wait(artifact)
        assert session.proc.poll() is None
        assert footer["status"] == "duration_limit"
        assert footer["processed_frames"] == 9600
        assert [t["rate"] for t in header["tracks"]] == [48000, 12000]
        values = [[], []]
        seen = [0, 0]
        for kind, seq, frame, graph, tick, epoch, rate, track, frames, flags, payload in records:
            assert kind == 1
            assert rate == [48000, 12000][track]
            assert frames == [24, 6][track]
            assert frame == seen[track] * frames
            assert graph == seen[track] * 24
            assert seq == seen[track] + 1 and epoch == 1
            seen[track] += 1
            values[track].extend(struct.unpack("<" + "f" * (len(payload)//4), payload)[::2])
        assert seen == [400, 400]
        assert max(abs(v-math.cos(2*math.pi*440*i/48000)) for i,v in enumerate(values[0])) < 1e-5
        assert max(abs(v-sum(values[0][k:k+4])/4)
                   for k,v in zip(range(0,len(values[0]),4),values[1])) < 1e-6
    finally:
        session.stop()


def test_budget_footer_and_host_continues(native):
    config, artifact = config_files(native[0], budget=128*1024)
    session = launch(native, config, artifact)
    try:
        _, records, footer = footer_wait(artifact)
        assert footer["status"] == "byte_budget"
        assert records and artifact.stat().st_size <= 128*1024
        assert session.proc.poll() is None
    finally:
        session.stop()


def test_deterministic_single_sample_peak_and_slow_consumer_gap(native):
    folder, build, _, plan_path, _ = native
    config, artifact = config_files(folder, nodes=("osc",))
    result = subprocess.run([str(build/"tests"/("live_observation_smoke"+EXE)), str(plan_path),
                             str(build/"components"), str(config), str(artifact)],
                            capture_output=True, text=True, timeout=15)
    assert result.returncode == 0, (result.returncode, result.stdout, result.stderr)
    assert "24-frame gap" in result.stdout
