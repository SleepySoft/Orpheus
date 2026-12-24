"""Real editor tuning API lifecycle; temporary workspaces, actual native host, no devices."""
from __future__ import annotations
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import uuid
import wave

import pytest
from editor_client import EditorClient
from orpheus_core.server.app import create_app
from orpheus_core.tuning_package import decode_package, encode_json, parse_package

ROOT=Path(__file__).resolve().parents[2]


def _ok(response):
    assert response.status_code==200,response.text
    return response.json()


def _materialize(name,recipe):
    dest=ROOT/"workspace"/name
    assert not dest.exists()
    result=subprocess.run([sys.executable,str(ROOT/"scripts/materialize_example_recipe.py"),
                           recipe,str(dest)],cwd=ROOT,capture_output=True,text=True,encoding="utf-8",errors="replace",timeout=60)
    assert result.returncode==0,result.stdout+result.stderr
    return dest


def _digest(path):return hashlib.sha256(path.read_bytes()).hexdigest()


def _entry(package,node,slot):
    return next(e for g in package.to_dict()["groups"] for e in g["entries"]
                if e["instance_path"][-2:]==["core",node] and e["slot"]==slot)


def test_editor_native_tuning_roundtrip():
    if not (ROOT/"build"/("orpheus_runtime.exe" if os.name=="nt" else "orpheus_runtime")).is_file():
        pytest.skip("native host not built")
    name="test_editor_tuning_"+uuid.uuid4().hex[:8]
    other=name+"_other"
    dest=_materialize(name,"16_stereo_clarity/recipe_offline.yaml")
    other_dest=_materialize(other,"04_speaker_management/recipe_crossover_lr4.yaml")
    output=dest/"outputs/stereo_clarity.wav"
    output.parent.mkdir(exist_ok=True)
    shutil.copy2(dest/"assets/test_stereo.wav",output)
    old_hash=_digest(output)
    try:
        with EditorClient(create_app(ROOT)) as client:
            base=f"/api/projects/{name}/tuning"
            s=_ok(client.get(base+"/status"));assert s["status"]=="empty" and not s["snapshot"]["available"]
            assert client.get(base+"/export",params={"format":"json","category":"all"}).status_code==409
            s=_ok(client.post(base+"/prepare",json={"generation":s["generation"]}))
            assert s["snapshot"]["available"] and s["snapshot"]["kind"]=="prepare_only"
            assert _digest(output)==old_hash, "prepare-only overwrote existing real WAV"
            exported=client.get(base+"/export",params={"format":"json","category":"all"})
            assert exported.status_code==200,exported.text
            snapshot=decode_package(exported.content)
            entry=_entry(snapshot,"side_high","gain_db")
            assert entry["value"]==2.0
            groups=[]
            for gid,value in (("gentle",1.0),("open",3.0)):
                groups.append({"id":gid,"name":gid.title(),"metadata":{"role":"test"},
                               "entries":[{**entry,"value":value},{**entry,"instance_path":["removed_node"],"value":value}]})
            package=encode_json(parse_package({"version":1,"compatibility":{"graph_sha256":"f"*64},"groups":groups}))
            old_generation=s["generation"]
            s=_ok(client.post(base+"/import",params={"generation":old_generation},files={"file":("alternatives.json",package,"application/json")}))
            assert s["status"]=="ready" and not s["selected_group_ids"]
            assert all(g["match"]["matched"]==1 and g["match"]["file_only"]==1 for g in s["package"]["groups"])
            assert client.post(base+"/select",json={"group_ids":["gentle"],"generation":old_generation}).status_code==409
            assert client.post(base+"/select",json={"group_ids":["gentle","open"],"generation":s["generation"]}).status_code==400
            s=_ok(client.post(base+"/select",json={"group_ids":["gentle"],"generation":s["generation"]}))
            assert s["selected_valid"] and s["last_application"] is None
            assert client.post(f"/api/projects/{name}/run_generated").status_code==409
            assert client.post(f"/api/projects/{name}/debug/open",json={}).status_code==409
            assert client.post(f"/api/projects/{name}/rt/start",json={"target":"local"}).status_code==409
            s=_ok(client.post(base+"/prepare",json={"generation":s["generation"]}))
            assert s["snapshot"]["kind"]=="prepare_only" and s["last_application"] is None
            assert _digest(output)==old_hash
            for fmt in ("json","binary","dump"):
                response=client.get(base+"/export",params={"format":fmt,"category":"all"})
                assert response.status_code==200,response.text
                if fmt!="dump":
                    assert _entry(decode_package(response.content),"side_high","gain_db")["value"]==1.0
                    if fmt=="binary": portable=response.content
                else:dump=response.content
            # Exercise actual Runtime load/readback of each exported format in a new
            # prepare-only instance, not merely parser/preflight acceptance.
            s=_ok(client.post(base+"/import",params={"generation":s["generation"]},files={"file":("runtime.ophtune",portable,"application/octet-stream")}))
            assert s["package"]["format"]=="binary"
            previous_snapshot=s["snapshot"]["run_id"]
            s=_ok(client.post(base+"/prepare",json={"generation":s["generation"]}))
            assert s["snapshot"]["kind"]=="prepare_only" and _digest(output)==old_hash
            assert s["snapshot"]["run_id"]!=previous_snapshot
            assert _entry(decode_package(client.get(base+"/export",params={"format":"json","category":"all"}).content),"side_high","gain_db")["value"]==1.0
            # Explicitly import the actual captured layout-bound dump; not a mock.
            s=_ok(client.post(base+"/import",params={"generation":s["generation"]},files={"file":("runtime.opdump",dump,"application/octet-stream")}))
            assert s["package"]["format"]=="dump" and s["selected_group_ids"]==["runtime-dump"]
            previous_snapshot=s["snapshot"]["run_id"]
            s=_ok(client.post(base+"/prepare",json={"generation":s["generation"]}))
            assert s["snapshot"]["kind"]=="prepare_only" and _digest(output)==old_hash
            assert s["snapshot"]["run_id"]!=previous_snapshot
            assert _entry(decode_package(client.get(base+"/export",params={"format":"json","category":"all"}).content),"side_high","gain_db")["value"]==1.0
            s=_ok(client.post(base+"/import",params={"generation":s["generation"]},files={"file":("alternatives.json",package,"application/json")}))
            s=_ok(client.post(base+"/select",json={"group_ids":["gentle"],"generation":s["generation"]}))
            # A different valid graph can inspect its portable overlap, but cannot see this project snapshot.
            other_url=f"/api/projects/{other}/tuning"
            other_result=_ok(client.post(other_url+"/import",files={"file":("other.json",package,"application/json")}))
            assert all(not g["match"]["fingerprint_matches"] for g in other_result["package"]["groups"])
            assert all(g["match"]["matched"]==0 for g in other_result["package"]["groups"])
            assert not other_result["selected_group_ids"]
            assert client.post(other_url+"/select",json={"group_ids":["gentle"],"generation":other_result["generation"]}).status_code==400
            assert client.get(other_url+"/export",params={"format":"json","category":"all"}).status_code==409
            # Actual ordinary editor job; no realtime device/serial/debug.
            launch=_ok(client.post(f"/api/projects/{name}/jobs",json={"operation":"run","pace":False}))
            jid=launch["job_id"];deadline=time.monotonic()+120
            while True:
                job=_ok(client.get(f"/api/jobs/{jid}"))
                if job["state"]!="running":break
                assert time.monotonic()<deadline
                time.sleep(.1)
            assert job["state"]=="done",job
            result=job["result"]
            assert result["status"]=="ok",result
            s=result["tuning"]
            assert s["last_application"]["status"]=="loaded" and s["last_application"]["run_id"]==jid
            assert s["last_application"]["match"]["matched"]==1 and s["last_application"]["match"]["file_only"]==1
            assert s["last_application"]["verified"]==1
            assert s["snapshot"]["kind"]=="post_run" and s["snapshot"]["run_id"]==jid
            post=client.get(base+"/export",params={"format":"binary","category":"all"})
            assert post.status_code==200,post.text
            assert _entry(decode_package(post.content),"side_high","gain_db")["value"]==1.0
            with wave.open(str(output),"rb") as f:assert f.getnframes()>0
            assert _digest(output)!=old_hash
            s=_ok(client.post(base+"/select",json={"group_ids":[],"generation":s["generation"]}))
            assert s["package"] and not s["selected_group_ids"]
            s=_ok(client.delete(base+"/selection",params={"generation":s["generation"]}))
            assert s["status"]=="empty" and s["snapshot"]["available"]
    finally:
        workspace=(ROOT/"workspace").resolve()
        for p in (dest,other_dest):
            resolved=p.resolve()
            if resolved.parent==workspace and resolved.name.startswith("test_editor_tuning_") and resolved.is_dir():
                shutil.rmtree(resolved)


def test_editor_device_prepare_only_no_device_open():
    if not (ROOT/"build"/("orpheus_rt_host.exe" if os.name=="nt" else "orpheus_rt_host")).is_file():
        pytest.skip("native realtime host not built")
    name="test_editor_tuning_device_"+uuid.uuid4().hex[:8]
    dest=ROOT/"workspace"/name
    shutil.copytree(ROOT/"examples/16_stereo_clarity",dest)
    try:
        with EditorClient(create_app(ROOT)) as client:
            base=f"/api/projects/{name}/tuning"
            s=_ok(client.get(base+"/status"));assert s["supported_run"]["device"]
            # The live example has deliberately unconfigured device placeholders.
            # Native --prepare-only must succeed without even resolving those names.
            s=_ok(client.post(base+"/prepare",json={"generation":s["generation"]}))
            assert s["snapshot"]["kind"]=="prepare_only" and s["snapshot"]["available"]
            assert s["last_application"] is None
    finally:
        workspace=(ROOT/"workspace").resolve();resolved=dest.resolve()
        if resolved.parent==workspace and resolved.name.startswith("test_editor_tuning_device_") and resolved.is_dir():shutil.rmtree(resolved)
