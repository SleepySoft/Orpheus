"""Selected-ID data fragments backed by actual Runtime snapshots."""
from __future__ import annotations

import hashlib
import importlib
import os
from pathlib import Path
import shutil
import time
import uuid

import pytest
from editor_client import EditorClient
from orpheus_core.server.app import create_app
from orpheus_core.tuning_package import decode_package, encode_json, parse_package
from test_editor_tuning import _materialize, _ok

ROOT=Path(__file__).resolve().parents[2]
TARGETS=("mud","side_high","air")
OTHER="side_low"

def _key(row):
    return (tuple(row["instance_path"]),row["slot"])

def _rows(client,base,source):
    return _ok(client.get(base+"/fragments/catalog",params={"source":source}))

def _export(client,base,catalog,keys,fmt):
    response=client.post(base+"/fragments/export",json=dict(format=fmt,source=catalog["source"],
        snapshot_run_id=catalog["snapshot"]["run_id"],
        entries=[dict(instance_path=list(path),slot=slot) for path,slot in keys]))
    assert response.status_code==200,response.text
    return response.content

def _choose(catalog,names):
    rows=[next(row for row in catalog["rows"] if row["instance_path"][-2:]==["core",name] and
         row["slot"]=="gain_db") for name in names]
    assert all(row["selectable"] and row["dtype"]=="f32" and row["shape"]==[] for row in rows)
    return rows

def _values(raw):
    return {_key(entry):entry["value"] for group in decode_package(raw).to_dict()["groups"] for entry in group["entries"]}

def _upload(client,base,status,raw,filename):
    return _ok(client.post(base+"/import",params={"generation":status["generation"]},
        files={"file":(filename,raw,"application/octet-stream")}))

def _remove(dest):
    root=(ROOT/"workspace").resolve()
    if dest.resolve().parent==root and dest.name.startswith("test_editor_fragment_"):
        shutil.rmtree(dest)

def test_data_fragment_prepare_defaults_and_portable_partial_roundtrip():
    if not (ROOT/"build"/("orpheus_runtime.exe" if os.name=="nt" else "orpheus_runtime")).is_file():
        pytest.skip("native host not built")
    name="test_editor_fragment_"+uuid.uuid4().hex[:12]
    dest=_materialize(name,"16_stereo_clarity/recipe_offline.yaml")
    yaml=dest/"project.yaml";yaml_hash=hashlib.sha256(yaml.read_bytes()).hexdigest()
    try:
        with EditorClient(create_app(ROOT)) as client:
            base=f"/api/projects/{name}/tuning"
            status=_ok(client.get(base+"/status"))
            assert not status["default_snapshot"]["available"] and not status["snapshot"]["available"]
            assert client.get(base+"/fragments/catalog").status_code==409
            status=_ok(client.post(base+"/prepare",json={"generation":status["generation"],"defaults_only":True}))
            assert status["default_snapshot"]["kind"]=="prepare_defaults"
            assert not status["snapshot"]["available"]
            catalog=_rows(client,base,"default")
            assert catalog["snapshot"]["kind"]=="prepare_defaults" and catalog["eligible_count"]>=3
            rows=_choose(catalog,TARGETS);keys=[_key(row) for row in rows]
            fragment=_export(client,base,catalog,keys,"binary")
            original=_values(fragment)
            assert set(original)==set(keys)
            assert original==_values(_export(client,base,catalog,keys,"json"))
            one=_values(_export(client,base,catalog,keys[:1],"json"))
            assert one=={keys[0]:original[keys[0]]}
            # Strict source snapshot, exact stable identities; never silently drop
            # a requested export ID, and never accept an ambiguous selection.
            good=[dict(instance_path=list(path),slot=slot) for path,slot in keys]
            payload=dict(format="json",source="default",snapshot_run_id=catalog["snapshot"]["run_id"],entries=good)
            # Read-only viewers may download immutable history; no lease mutation.
            assert client.post(base+"/fragments/export",json=payload,headers={"X-Orpheus-Edit-Token":""}).status_code==200
            no_lease={"X-Orpheus-Edit-Token":""}
            assert client.post(base+"/import",params={"generation":status["generation"]},
                files={"file":("fragment.ophtune",fragment,"application/octet-stream")},headers=no_lease).status_code==409
            assert client.post(base+"/prepare",json={"generation":status["generation"]},headers=no_lease).status_code==409
            assert client.get(base+"/status").json()["generation"]==status["generation"]
            for bad,code in [({"entries":[]},400),({"entries":[good[0],good[0]]},400),
                             ({"entries":[{"instance_path":["missing"],"slot":"nope"}]},409),
                             ({"snapshot_run_id":"old"},409),({"format":"dump"},400),
                             ({"entries":[{"instance_path":"not-a-path","slot":"bad"}]},400)]:
                assert client.post(base+"/fragments/export",json={**payload,**bad}).status_code==code
            defaults=client.get(base+"/export",params={"format":"json","category":"all","source":"default"})
            assert defaults.status_code==200,defaults.text
            all_defaults=_values(defaults.content)
            assert len(all_defaults)>len(keys)
            # A fragment may span TUNE and RTC and contain a complete BULK slot.
            mixed_rows=[next(r for r in catalog["rows"] if r["instance_path"]==["core","encode"]
                             and r["slot"]=="matrix"),
                        next(r for r in catalog["rows"] if r["instance_path"]==["core","ab"]
                             and r["slot"]=="select")]
            assert all(r["selectable"] for r in mixed_rows) and mixed_rows[0]["shape"]==[4]
            mixed_keys=[_key(r) for r in mixed_rows]
            mixed=_values(_export(client,base,catalog,mixed_keys,"binary"))
            assert mixed=={k:all_defaults[k] for k in mixed_keys}
            assert len(mixed[mixed_keys[0]])==4
            # Load a modified fragment, explicitly leaving all non-selected
            # data at its existing fresh-runtime default.
            modified=decode_package(fragment).to_dict()
            for entry in modified["groups"][0]["entries"]:
                entry["value"]+=0.5
            changed=encode_json(parse_package(modified))
            status=_upload(client,base,status,changed,"fragment.json")
            assert status["selected_match"]["matched"]==3
            assert status["selected_match"]["model_only"]>0
            assert status["selected_match"]["file_only"]==0 and status["selected_match"]["incompatible"]==0
            status=_ok(client.post(base+"/prepare",json={"generation":status["generation"]}))
            current_id=status["snapshot"]["run_id"]
            assert status["snapshot"]["kind"]=="prepare_only"
            current=_values(client.get(base+"/export",params={"format":"json","category":"all"}).content)
            assert current.keys()==all_defaults.keys()
            assert all(current[k]==pytest.approx(original[k]+0.5,abs=1e-5) for k in keys)
            assert all(current[k]==v for k,v in all_defaults.items() if k not in keys)
            # Default capture after an import is a distinct real runtime, does
            # not apply the selected package and does not replace current data.
            selected=status["selected_group_ids"].copy();generation=status["generation"]
            status=_ok(client.post(base+"/prepare",json={"generation":generation,"defaults_only":True}))
            assert status["selected_group_ids"]==selected and status["generation"]==generation
            assert status["snapshot"]["run_id"]==current_id
            default2=_rows(client,base,"default")
            assert default2["snapshot"]["run_id"]!=catalog["snapshot"]["run_id"]
            assert _values(_export(client,base,default2,keys,"binary"))==original
            assert client.post(base+"/fragments/export",json=payload).status_code==409
            # Restore from the original fragment through the existing import path.
            status=_upload(client,base,status,fragment,"saved-fragment.ophtune")
            assert status["selected_match"]["matched"]==3
            status=_ok(client.post(base+"/prepare",json={"generation":status["generation"]}))
            result=_values(client.get(base+"/export",params={"format":"json","category":"all"}).content)
            assert result==all_defaults
            assert hashlib.sha256(yaml.read_bytes()).hexdigest()==yaml_hash
    finally:
        _remove(dest)


def test_native_live_fragment_restore_leaves_other_current_value(monkeypatch,tmp_path):
    """Existing native hot transaction: no actual soundcard is opened."""
    configured=os.environ.get("ORPHEUS_HOT_TEST_HOST")
    if not configured:pytest.skip("set ORPHEUS_HOT_TEST_HOST to an explicit fixture host")
    exe=Path(configured).resolve()
    if not exe.is_file() or not exe.is_relative_to((ROOT/"build").resolve()):
        pytest.fail("fixture host must be an explicitly selected executable under build")
    module=importlib.import_module("orpheus_core.server.app")
    from orpheus_core.server.bridge_process_session import ProcessBridgeSession
    name="test_editor_fragment_live_"+uuid.uuid4().hex[:12]
    dest=ROOT/"workspace"/name
    shutil.copytree(ROOT/"examples"/"16_stereo_clarity",dest)
    capture=tmp_path/"fragment-capture.f32"
    sessions=[]
    def fixture(argv,*args,**kwargs):
        actual=list(argv)
        actual[0]=str(exe)
        if os.environ.get("ORPHEUS_HOT_TEST_COMPONENTS"):
            tree=Path(os.environ["ORPHEUS_HOT_TEST_COMPONENTS"]).resolve()
            assert tree.is_dir() and tree.is_relative_to((ROOT/"build").resolve())
            actual[2]=str(tree)
        session=ProcessBridgeSession([*actual,"--test-pcm-clock",str(capture)],*args,**kwargs)
        sessions.append(session)
        return session
    monkeypatch.setattr(module,"ProcessBridgeSession",fixture)
    def prebuilt_batch(self, component_ids, *, runtime_target=None, **kwargs):
        assert component_ids and runtime_target is not None
        target, output = runtime_target
        assert target == "orpheus_rt_host"
        assert output.parent.resolve() == self.build_dir.resolve()
        return []
    monkeypatch.setattr(module.ComponentBuilder, "build_components", prebuilt_batch)
    try:
        with EditorClient(create_app(ROOT)) as client:
            project=f"/api/projects/{name}";base=project+"/tuning"
            status=_ok(client.post(project+"/run"))["tuning"]
            session_id=status["live"]["session_id"]
            assert status["live"]["supported"],(status["live"],status["binding_error"],sessions[-1].identity_verified,sessions[-1].hello,getattr(sessions[-1],"tuning_live_launch",None) is not None)
            catalog=_rows(client,base,"current")
            rows=_choose(catalog,TARGETS+(OTHER,))
            keys=[_key(row) for row in rows[:3]]
            fragment=_export(client,base,catalog,keys,"binary")
            defaults=_values(fragment)
            old={_key(row):row["preview"] for row in rows}
            def live_values():
                return {_key(row):_ok(client.post(project+"/rt/read",json={"id":row["data_id"]}))["value"] for row in rows}
            def assert_values(expected):
                deadline=time.monotonic()+4
                while True:
                    actual=live_values()
                    if all(actual[k]==pytest.approx(v,abs=.02) for k,v in expected.items()):return
                    assert time.monotonic()<deadline, (expected,actual)
                    time.sleep(.1)
            changed={k:v+1.0 for k,v in old.items()}
            for row in rows:
                _ok(client.post(project+"/rt/write",json={"id":row["data_id"],"value":changed[_key(row)]}))
            assert_values(changed)
            status=_upload(client,base,status,fragment,"saved-fragment.ophtune")
            assert status["hot_selection_valid"]
            assert status["selected_match"]["matched"]==3
            status=_ok(client.post(base+"/hot_apply",json={"generation":status["generation"],"session_id":session_id}))
            assert status["last_hot_application"]["status"]=="applied",status
            assert status["last_hot_application"]["verified"]==3
            assert_values(defaults | {_key(rows[3]):changed[_key(rows[3])]})
            assert len(sessions)==1 and sessions[0].running
            _ok(client.post(project+"/rt/stop"))
        assert capture.stat().st_size>0
    finally:
        _remove(dest)
