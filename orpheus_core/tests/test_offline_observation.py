"""Continuous offline observation: selectors, actual native typed artifact, no GUI debug trace."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import time
import uuid
from pathlib import Path

import pytest
from editor_client import EditorClient
from orpheus_core.server.app import create_app
from test_editor_tuning import _materialize, _ok

ROOT = Path(__file__).resolve().parents[2]


def _wait(client, jid):
    deadline = time.monotonic() + 240
    while time.monotonic() < deadline:
        job = _ok(client.get(f"/api/jobs/{jid}"))
        if job["state"] != "running":
            return job
        time.sleep(.2)
    pytest.fail("Observation job timed out")


def test_editor_offline_observation_actual_native(tmp_path):
    binary = ROOT / "build" / ("orpheus_runtime.exe" if os.name == "nt" else "orpheus_runtime")
    if not binary.is_file():
        pytest.skip("native runtime not built")
    name = "test_observation_" + uuid.uuid4().hex[:10]
    dest = _materialize(name, "16_stereo_clarity/recipe_offline.yaml")
    before = hashlib.sha256((dest/"project.yaml").read_bytes()).hexdigest()
    base = f"/api/projects/{name}"
    try:
        with EditorClient(create_app(ROOT)) as client:
            catalog = _ok(client.post(base + "/observations/targets"))
            # The browser JSON roundtrip must preserve uint64 identities exactly;
            # JS Number cannot represent a general bridge hash above 2**53.
            assert all(isinstance(x, str) and x.isdecimal() for x in catalog["plan_identity"].values())
            assert any(int(x) > 2**53 for x in catalog["plan_identity"].values())
            catalog = json.loads(json.dumps(catalog, ensure_ascii=False))
            targets = catalog["targets"]
            audio = next(x for x in targets if x["kind"] == "output" and x["signal_type"] == "audio" and
                         "publication" in x["modes"])
            slot = next(x for x in targets if x["kind"] == "slot" and
                        x["node"].endswith("__mud") and x["name"] == "gain_db")
            track = lambda x, mode, every: dict(node=x["node"], name=x["name"], kind=x["kind"], mode=mode, every=every)
            config = dict(schema=1, revision=catalog["revision"], plan_identity=catalog["plan_identity"],
                          duration_seconds=.04, max_bytes=2*1024*1024,
                          tracks=[track(audio, "publication", 1), track(slot, "block_end", 2)])
            job = _ok(client.post(base+"/jobs", json={"operation":"run", "pace":False, "observation":config}))
            result = _wait(client, job["job_id"])
            assert result["state"] == "done", result
            run = result["result"]
            assert run["status"] == "ok", run
            observation = run["observation"]
            assert observation["status"] == "complete", observation
            assert observation["processed_frames"] == round(.04 * catalog["sample_rate"])
            artifact = client.get(base + "/files/" + observation["artifact"])
            assert artifact.status_code == 200
            rows = [json.loads(line) for line in artifact.content.splitlines()]
            assert rows[0]["record"] == "header" and rows[-1]["record"] == "footer"
            assert rows[0]["tracks"][0]["dtype"] == "f32"
            samples = rows[1:-1]
            assert len(samples) == observation["rows"]
            pub = [row for row in samples if row["track"] == 0]
            scalar = [row for row in samples if row["track"] == 1]
            assert pub and scalar
            for row in pub:
                assert row["boundary"] == "publication" and row["freshness"] == "published"
                assert row["valid"] and len(row["values"]) == row["channels"] * row["frames"]
            for row in scalar:
                assert row["boundary"] == "block_end" and row["freshness"] == "snapshot_unknown"
                assert row["valid"] and len(row["values"]) == 1
            assert [r["sequence"] for r in scalar] == list(range(1, 2*len(scalar), 2))
            assert [r["graph_frame"] for r in pub] == sorted(r["graph_frame"] for r in pub)
            assert all(r["values"] == scalar[0]["values"] for r in scalar)

            # Unknown exact ports must never resolve to a same-shaped first port.
            # Reject before entering native execution, not silently drop a selector.
            for mutation in (
                {"tracks": [{**config["tracks"][0], "name":"__does_not_exist__"}]},
                {"tracks": [config["tracks"][0], config["tracks"][0]]},
                {"revision":"stale"},
                {"plan_identity": {**catalog["plan_identity"], "plan_hash": "0"}},
                {"plan_identity": {k: float(v) for k, v in catalog["plan_identity"].items()}},
                {"max_bytes":10},
            ):
                bad = _ok(client.post(base+"/jobs",json={"operation":"run","observation":{**config,**mutation}}))
                state = _wait(client,bad["job_id"])
                assert state["state"] == "error", state
            # Explicit capacity limit produces an honest partial artifact.
            quota = _ok(client.post(base+"/jobs",json={"operation":"run","observation":{
                **config,"duration_seconds":.3,"max_bytes":128*1024}}))
            q = _wait(client,quota["job_id"])
            assert q["state"] == "done",q
            qr = q["result"]["observation"]
            assert qr["status"] == "byte_budget", qr
            assert qr["run_complete"] and qr["bytes"] <= 128*1024
            assert hashlib.sha256((dest/"project.yaml").read_bytes()).hexdigest() == before
    finally:
        if dest.resolve().parent == (ROOT/"workspace").resolve() and dest.name.startswith("test_observation_"):
            shutil.rmtree(dest)


def test_native_strict_unknown_output_port(tmp_path):
    binary = ROOT / "build" / ("orpheus_runtime.exe" if os.name == "nt" else "orpheus_runtime")
    if not binary.is_file():
        pytest.skip("native runtime not built")
    name = "test_observation_native_" + uuid.uuid4().hex[:10]
    dest = _materialize(name, "16_stereo_clarity/recipe_offline.yaml")
    try:
        with EditorClient(create_app(ROOT)) as client:
            compiled = _ok(client.post(f"/api/projects/{name}/compile"))
        plan_path = Path(compiled["plan_path"])
        plan = json.loads(plan_path.read_text(encoding="utf8"))
        node = next(n for n, cfg in plan["node_configs"].items()
                    if cfg.get("output_ports") and cfg.get("port_signatures",{}).get(cfg["output_ports"][0],{}).get("type") == "audio")
        spec = tmp_path/"spec.json"; out = tmp_path/"not-created.jsonl"
        spec.write_text(json.dumps({"schema":1,"tracks":[{"node":node,"name":"never-a-port","kind":"output",
                                                        "mode":"block_end","every":1}]}),encoding="utf8")
        result = subprocess.run([str(binary),str(plan_path),str(ROOT/"build/components"),
                                 "--observe-config",str(spec),"--observe-output",str(out)],
                                cwd=dest,capture_output=True,text=True,encoding="utf8",errors="replace",
                                timeout=30)
        assert result.returncode != 0
        assert "observation port" in result.stderr.lower()
        assert not out.exists()
    finally:
        if dest.resolve().parent == (ROOT/"workspace").resolve() and dest.name.startswith("test_observation_native_"):
            shutil.rmtree(dest)
