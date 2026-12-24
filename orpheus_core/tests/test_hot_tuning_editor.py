"""Live tuning server/Bridge contract; no actual audio device or native executable."""
from __future__ import annotations

import importlib
import json
from pathlib import Path
import shutil
import struct
import threading
from types import SimpleNamespace
from unittest.mock import Mock
import uuid

import pytest

from editor_client import EditorClient
from orpheus_core.bridge import BridgeSession
from orpheus_core.link import message
from orpheus_core.tuning_package import (
    TuningEntry, TuningGroup, TuningPackage, decode_package, encode_json,
)

ROOT = Path(__file__).resolve().parents[2]
app_module = importlib.import_module("orpheus_core.server.app")


def _session():
    session = object.__new__(BridgeSession)
    session._closed = threading.Event()
    session._stopping = session._hot_tuning_uncertain = False
    session.transport = SimpleNamespace(running=True)
    session.identity_verified = True
    session.identity = {"flags": message.IDENTITY_WRITABLE}
    session.hello = {"capabilities": message.CAP_TUNING_HOT_APPLY}
    session.call = Mock(return_value={"error": False, "payload": struct.pack("<3I", 0, 2, 2)})
    return session


def test_bridge_hot_one_call_no_retry_and_no_raw_bypass():
    s = _session()
    path = r"C:\example\compiled.ophtune"
    assert s.apply_hot_tuning(path, 2) == {"outcome": 0, "written": 2, "verified": 2}
    s.call.assert_called_once_with(message.ROUTE_TUNING_HOT_APPLY,
        struct.pack("<I", len(path.encode()))+path.encode(), timeout=20.0, retries=0)
    with pytest.raises(RuntimeError, match="validated project package"):
        s.msg(message.make_call(message.ROUTE_TUNING_HOT_APPLY, 4).hex(), 4)
    assert s.call.call_count == 1


def test_bridge_hot_old_host_and_timeout_fail_closed():
    s = _session()
    s.hello["capabilities"] = 0
    with pytest.raises(RuntimeError, match="no negotiated"):
        s.apply_hot_tuning("unused", 2)
    s.call.assert_not_called()
    s.hello["capabilities"] = message.CAP_TUNING_HOT_APPLY
    s.call.side_effect = RuntimeError("no response")
    with pytest.raises(RuntimeError, match="no response"):
        s.apply_hot_tuning("unused", 2)
    assert not s.hot_tuning_supported
    with pytest.raises(RuntimeError, match="uncertain"):
        s.apply_hot_tuning("unused", 2)
    assert s.call.call_count == 1
    with pytest.raises(RuntimeError, match="uncertain"):
        s.write_id(1, 1)


@pytest.mark.parametrize("payload", [b"", struct.pack("<3I", 0, 2, 1),
    struct.pack("<3I", 1, 1, 0), struct.pack("<3I", 0, 1, 1), struct.pack("<3I", 3, 1, 1)])
def test_bridge_hot_invalid_confirmation_disallows_further_write(payload):
    s = _session()
    s.call.return_value = {"error": False, "payload": payload}
    if payload == struct.pack("<3I", 3, 1, 1):
        assert s.apply_hot_tuning("x", 2)["outcome"] == 3
    else:
        with pytest.raises((RuntimeError, ValueError)):
            s.apply_hot_tuning("x", 2)
    assert s.call.call_count == 1 and not s.hot_tuning_supported


class FakeProcessSession:
    made = []
    capable = True
    bulk_capable = False
    def __init__(self, argv, *_args, **_kwargs):
        self.session_id = uuid.uuid4().hex
        self.proc = SimpleNamespace(pid=42, poll=lambda: None if self.running else 0)
        self.running = True
        self._hot_tuning_uncertain = False
        self.host_plan = json.loads(Path(argv[1]).read_text(encoding="utf-8"))
        self.calls = []
        self.outcome = 0
        self.end_during_switch = False
        self.loaded_at_start = "--load-tuning" in argv
        if "--tuning-receipt" in argv:
            Path(argv[argv.index("--tuning-receipt")+1]).write_text("loaded\nmock fixture\n", encoding="utf-8", newline="\n")
        self.made.append(self)

    @property
    def hot_tuning_supported(self):
        return self.capable and self.running and not self._hot_tuning_uncertain

    @property
    def hot_tuning_bulk_supported(self):
        return self.hot_tuning_supported and self.bulk_capable

    def apply_hot_tuning(self, path, count, *, includes_bulk=False):
        package = decode_package(Path(path).read_bytes())
        assert len(package.groups) == 1
        assert len(package.groups[0].entries) == count
        assert includes_bulk == any(e.shape for e in package.groups[0].entries)
        assert not includes_bulk or self.hot_tuning_bulk_supported
        assert package.compatibility == self.host_plan["tuning_binding"]["compatibility"]
        self.calls.append((package.groups[0].id, count, str(path)))
        if self.end_during_switch: self.running = False
        if self.outcome == "timeout": raise RuntimeError("no reply")
        written = count if self.outcome == 0 else 0
        return {"outcome": self.outcome, "written": written, "verified": written}

    def stop(self):
        self.running = False

    close = stop

    def snapshot(self):
        return {"running": self.running, "session_id": self.session_id}


def _ok(response):
    assert response.status_code == 200, response.text
    return response.json()


def _raw(host_plan):
    bind = host_plan["tuning_binding"]
    slot = next(x for x in bind["slots"] if x["host_candidate"] and x["startup_key"] and
                x["dtype"] == "f32" and x["policy"] == "smoothed")
    groups = tuple(TuningGroup(gid, gid, {}, (TuningEntry(tuple(slot["instance_path"]),
        slot["slot"], "f32", (), value),)) for gid, value in [("a",1.0),("b",2.0)])
    return encode_json(TuningPackage(bind["compatibility"], groups))


def test_empty_start_live_upload_select_apply_stop_reopen_and_timeout(monkeypatch):
    name = "test_editor_hot_" + uuid.uuid4().hex[:12]
    dest = ROOT/"workspace"/name
    shutil.copytree(ROOT/"examples"/"16_stereo_clarity", dest)
    assert dest.resolve().parent == (ROOT/"workspace").resolve()
    FakeProcessSession.made = []
    FakeProcessSession.capable = True
    monkeypatch.setattr(app_module, "ProcessBridgeSession", FakeProcessSession)
    monkeypatch.setattr(app_module.ComponentBuilder, "build_runtime_target", lambda _self, _target, output, **_: output)
    monkeypatch.setattr(app_module, "component_status", lambda *_args, **_kwargs: {
        "can_generate": False, "generation": {"current": True}, "build": {"current": True}})
    try:
        with EditorClient(app_module.create_app(ROOT)) as client:
            project = f"/api/projects/{name}"
            base = project+"/tuning"
            # Crucially no selected package existed when the host started.
            start = _ok(client.post(project+"/run"))
            first = FakeProcessSession.made[-1]
            assert not first.loaded_at_start
            assert first.tuning_live_launch is not None
            assert start["tuning"]["live"]["supported"]
            s = _ok(client.get(base+"/status"))
            assert s["live"]["active_group_ids"] == [] and s["package"] is None
            raw = _raw(first.host_plan)
            def upload(s):
                return _ok(client.post(base+"/import", params={"generation":s["generation"]},
                    files={"file":("profiles.json",raw,"application/json")}))
            def select(s,ids):
                return _ok(client.post(base+"/select",json={"generation":s["generation"],"group_ids":ids}))
            def apply(s,session_id=None):
                return client.post(base+"/hot_apply",json={"generation":s["generation"],
                    "session_id":session_id or s["live"]["session_id"]})
            s=upload(s);s=select(s,["a"])
            assert s["hot_selection_valid"] and not first.calls
            assert apply(s,"wrong").status_code == 409
            assert apply({**s,"generation":"stale"}).status_code == 409
            assert not first.calls
            s=_ok(apply(s))
            assert first.calls[0][:2] == ("a",1)
            assert not Path(first.calls[0][2]).exists()
            assert s["last_hot_application"]["status"] == "applied"
            assert s["last_application"] is None and s["live"]["active_group_ids"] == ["a"]
            s=select(s,[])
            assert s["live"]["active_group_ids"] == ["a"] and len(first.calls)==1
            assert apply(s).status_code == 409
            s=select(s,["b"])
            first.outcome=1
            s=_ok(apply(s))
            assert s["last_hot_application"]["status"] == "rejected" and s["live"]["active_group_ids"] == ["a"]
            first.outcome=2
            s=_ok(apply(s))
            assert s["last_hot_application"]["status"] == "rolled_back" and s["live"]["active_group_ids"] == ["a"]
            _ok(client.post(project+"/rt/stop"))
            assert apply(s).status_code == 409
            _ok(client.post(project+"/run"))
            second=FakeProcessSession.made[-1]
            s=_ok(client.get(base+"/status"))
            assert second.loaded_at_start and first.session_id != second.session_id
            assert s["last_hot_application"]["session_id"] == first.session_id
            assert apply(s,first.session_id).status_code == 409 and not second.calls
            # An externally changed saved project revision is not the live graph.
            project_yaml=dest/"project.yaml"
            before=project_yaml.read_bytes()
            project_yaml.write_bytes(before+b"\n# external edit\n")
            s_new=_ok(client.get(base+"/status"))
            assert not s_new["live"]["supported"]
            assert apply(s_new).status_code == 409 and not second.calls
            project_yaml.write_bytes(before)
            _ok(client.post(project+"/rt/stop"))
            # An old host cannot even import an allegedly live package.
            FakeProcessSession.capable=False
            _ok(client.post(project+"/run"))
            s=_ok(client.get(base+"/status"))
            assert not s["live"]["supported"] and apply(s).status_code == 409
            assert client.post(base+"/import",files={"file":("x.json",raw)}).status_code==409
            _ok(client.post(project+"/rt/stop"))
            FakeProcessSession.capable=True
            _ok(client.post(project+"/run"))
            fourth=FakeProcessSession.made[-1]
            s=_ok(client.get(base+"/status"))
            assert s["live"]["supported"]
            fourth.outcome="timeout"
            s=_ok(apply(s))
            assert s["last_hot_application"]["status"] == "unknown"
            assert not s["live"]["supported"] and s["live"]["active_group_ids"] is None
            assert len(fourth.calls)==1 and Path(fourth.calls[0][2]).is_file()
            assert apply(s).status_code == 409 and len(fourth.calls)==1
            _ok(client.post(project+"/rt/stop"))
            _ok(client.post(project+"/run"))
            fifth=FakeProcessSession.made[-1]
            s=_ok(client.get(base+"/status"))
            fifth.end_during_switch=True
            s=_ok(apply(s))
            assert s["last_hot_application"]["status"]=="unknown" and not s["live"]["running"]
    finally:
        FakeProcessSession.capable=True
        if dest.resolve().parent == (ROOT/"workspace").resolve() and dest.name.startswith("test_editor_hot_"):
            shutil.rmtree(dest)


def test_real_native_editor_hot_apply_without_soundcard(monkeypatch, tmp_path):
    """Opt-in with an explicitly built fixture host, no hardware opens."""
    import os
    configured = os.environ.get("ORPHEUS_HOT_TEST_HOST")
    if not configured:
        pytest.skip("set ORPHEUS_HOT_TEST_HOST to the native fixture host")
    executable = Path(configured).resolve()
    if not executable.is_file() or not executable.is_relative_to((ROOT/"build").resolve()):
        pytest.fail("fixture host must be an explicitly selected executable in the build tree")
    from orpheus_core.server.bridge_process_session import ProcessBridgeSession
    name = "test_editor_hot_native_" + uuid.uuid4().hex[:12]
    dest = ROOT/"workspace"/name
    shutil.copytree(ROOT/"examples"/"16_stereo_clarity", dest)
    capture = tmp_path/"capture.f32"
    sessions=[]
    def fixture_process(argv,*args,**kwargs):
        actual=[*argv]
        configured_tree=os.environ.get('ORPHEUS_HOT_TEST_COMPONENTS')
        if configured_tree:
            tree=Path(configured_tree).resolve()
            assert tree.is_dir() and tree.is_relative_to((ROOT/'build').resolve())
            actual[2]=str(tree)
        session=ProcessBridgeSession([*actual,"--test-pcm-clock",str(capture)],*args,**kwargs)
        sessions.append(session)
        return session
    monkeypatch.setattr(app_module,"ProcessBridgeSession",fixture_process)
    monkeypatch.setattr(app_module.ComponentBuilder,"build_runtime_target",lambda *_a,**_k:executable)
    monkeypatch.setattr(app_module,"component_status",lambda *_a,**_k:{
        "can_generate":False,"generation":{"current":True},"build":{"current":True}})
    try:
        with EditorClient(app_module.create_app(ROOT)) as client:
            project=f"/api/projects/{name}";base=project+"/tuning"
            start=_ok(client.post(project+"/run"))
            s=start["tuning"];run=s["live"]["session_id"]
            assert s["live"]["supported"] and not s["package"]
            assert s["live"]["active_group_ids"]==[]
            assert s["snapshot"]["available"]
            session=sessions[-1];binding=session.tuning_live_launch.binding
            slot=next(x for x in binding.slots if x["instance_path"][-2:]==["core","side_high"] and x["slot"]=="gain_db")
            ids=slot["data_id"]
            groups=tuple(TuningGroup(gid,gid,{},(TuningEntry(tuple(slot["instance_path"]),slot["slot"],
                        "f32",(),value),TuningEntry(("removed_node",),"gain_db","f32",(),1.0))) for gid,value in [("gentle",1.0),("open",3.0)])
            raw=encode_json(TuningPackage({"graph_sha256":"f"*64},groups))
            s=_ok(client.post(base+"/import",params={"generation":s["generation"]},
                  files={"file":("profiles.json",raw,"application/json")}))
            for group,expected in [("gentle",1.0),("open",3.0)]:
                s=_ok(client.post(base+"/select",json={"generation":s["generation"],"group_ids":[group]}))
                assert s["hot_selection_valid"]
                assert s["hot_selection_summary"]["match"]["matched"]==1 and s["hot_selection_summary"]["match"]["file_only"]==1
                s=_ok(client.post(base+"/hot_apply",json={"generation":s["generation"],"session_id":run}))
                assert s["last_hot_application"]["status"]=="applied",s
                assert s["last_hot_application"]["written"]==s["last_hot_application"]["verified"]==1
                assert s["live"]["session_id"]==run and s["live"]["active_group_ids"]==[group]
                assert s["snapshot"]["stale"],"cold snapshot is historical after a hot switch"
                v=_ok(client.post(project+"/rt/read",json={"id":ids}))
                assert v["value"]==pytest.approx(expected,abs=.01)
            assert len(sessions)==1 and session.running
            stop=_ok(client.post(project+"/rt/stop"))
            assert stop["exit_code"]==0
        assert capture.stat().st_size>0
    finally:
        if dest.resolve().parent == (ROOT/"workspace").resolve() and dest.name.startswith("test_editor_hot_native_"):
            shutil.rmtree(dest)


def test_hot_selection_rebinds_identity_and_requires_one_group_and_scalar_policy():
    from orpheus_core.server.editor_tuning import _hot_selection, EditorTuningError
    compatibility={key:"1"*64 for key in ("graph_sha256","plan_sha256","id_map_sha256")}
    slot={"instance_path":["gain"],"node":"gain","slot":"gain_db","data_id":1,"dtype":"f32","shape":[],
          "policy":"smoothed","category":"tuning","startup_key":"gain_db","eligible":True,
          "host_candidate":True,"count":1,"range":[-12,12]}
    binding=SimpleNamespace(compatibility=compatibility,slots=[slot])
    g=TuningGroup("a","a",{},(TuningEntry(("gain",),"gain_db","f32",(),1.0),))
    pack=TuningPackage(compatibility,(g,))
    assert _hot_selection(binding,pack,["a"])[1]==1
    with pytest.raises(EditorTuningError):
        _hot_selection(binding,pack,[])
    from orpheus_core.tuning_package import decode_package
    migrated=_hot_selection(binding,TuningPackage({"graph_sha256":"2"*64},(g,)),["a"])
    assert migrated.count==1 and not migrated.match["fingerprint_matches"]
    assert dict(decode_package(migrated.raw).compatibility)==compatibility
    for policy in ("restart_required","transactional"):
        binding.slots=[{**slot,"policy":policy}]
        with pytest.raises(EditorTuningError):
            _hot_selection(binding,pack,["a"])
    binding.slots=[{**slot,"shape":[2],"count":2,"startup_key":None}]
    bulk=TuningGroup("a","a",{},(TuningEntry(("gain",),"gain_db","f32",(2,),(1.,2.)),))
    with pytest.raises(EditorTuningError):
        _hot_selection(binding,TuningPackage(compatibility,(bulk,)),["a"])
    binding.slots=[slot]
    huge=TuningGroup("a","a",{"note":"z"*(1024*1024-30)},g.entries)
    with pytest.raises(EditorTuningError):
        _hot_selection(binding,TuningPackage(compatibility,(huge,)),["a"])


def test_bridge_mixed_negotiation_receipt_and_single_call():
    s=_session()
    assert s.hot_tuning_supported and not s.hot_tuning_bulk_supported
    with pytest.raises(RuntimeError,match="no negotiated transactional BULK"):
        s.apply_hot_tuning("x",2,includes_bulk=True)
    s.call.assert_not_called()
    assert s.hot_tuning_supported
    s.hello["capabilities"] |= message.CAP_TUNING_HOT_BULK
    assert s.hot_tuning_bulk_supported
    s.call.return_value={"error":False,"payload":struct.pack("<3I",0,256,256)}
    receipt=s.apply_hot_tuning("x",256,includes_bulk=True)
    assert receipt=={"outcome":0,"written":256,"verified":256}
    s.call.assert_called_once_with(message.ROUTE_TUNING_HOT_APPLY,
        struct.pack("<I",1)+b"x",timeout=20.0,retries=0)
    with pytest.raises(ValueError):
        s.apply_hot_tuning("x",129)
    assert s.call.call_count==1


def test_hot_mixed_selection_proves_inventory_receives_limits_and_excludes_graph_writer():
    from orpheus_core.server.editor_tuning import _hot_selection, EditorTuningError
    from orpheus_core.tuning_import import TuningImportError
    ident={key:"1"*64 for key in ("graph_sha256","plan_sha256","id_map_sha256")}
    scalar={"instance_path":["scalar"],"node":"scalar","slot":"gain_db","data_id":1,"dtype":"f32",
            "shape":[],"policy":"smoothed","category":"tuning","startup_key":"gain_db",
            "eligible":True,"host_candidate":True,"count":1,"range":[-12,12],"kind":"setting"}
    bulk={"instance_path":["vector"],"node":"vector","slot":"gains","data_id":2,"dtype":"f32",
          "shape":[2],"policy":"block_boundary","category":"tuning","startup_key":None,
          "eligible":False,"host_candidate":True,"count":2,"range":[-12,12],"kind":"setting",
          "double_bank":True,"reason":"requires runtime discovery"}
    ent=TuningEntry(("scalar",),"gain_db","f32",(),1.0)
    array=TuningEntry(("vector",),"gains","f32",(2,),(1.0,.8))
    def package(entries):
        return TuningPackage(ident,(TuningGroup("mix","mix",{},tuple(entries)),))
    binding=SimpleNamespace(compatibility=ident,slots=[scalar,bulk])
    mixed=package([ent,array])
    inventory=frozenset({(("vector",),"gains")})
    with pytest.raises(EditorTuningError,match="BULK"):
        _hot_selection(binding,mixed,["mix"])
    with pytest.raises(EditorTuningError):
        _hot_selection(binding,mixed,["mix"],bulk_supported=True)
    result=_hot_selection(binding,mixed,["mix"],bulk_supported=True,registered_runtime_slots=inventory)
    assert result.count==2 and result.scalar_slots==1 and result.bulk_slots==1 and result.numeric_bytes==12
    assert result.transaction_bytes >= 12+8*2+4
    for altered in ({"policy":"restart_required"},{"hot_bulk_candidate":False}):
        binding.slots=[scalar,{**bulk,**altered}]
        with pytest.raises((EditorTuningError,TuningImportError)):
            _hot_selection(binding,mixed,["mix"],bulk_supported=True,registered_runtime_slots=inventory)
    for altered in ({"host_candidate":False,"reason":"graph writer"},{"dtype":"bool"},{"shape":[1,2]},{"count":3}):
        binding.slots=[scalar,{**bulk,**altered}]
        filtered=_hot_selection(binding,mixed,["mix"],bulk_supported=True,registered_runtime_slots=inventory)
        assert filtered.count==1 and filtered.bulk_slots==0 and filtered.match["incompatible"]==1
    binding.slots=[scalar,{**bulk,"policy":"transactional"}]
    assert _hot_selection(binding,mixed,["mix"],bulk_supported=True,registered_runtime_slots=inventory).bulk_slots==1

    count=16385
    binding.slots=[{**bulk,"shape":[count],"count":count}]
    too_many_bytes=package([TuningEntry(("vector",),"gains","f32",(count,),tuple([1.0]*count))])
    with pytest.raises(EditorTuningError,match="64 KiB"):
        _hot_selection(binding,too_many_bytes,["mix"],bulk_supported=True,registered_runtime_slots=inventory)
    count=16383
    binding.slots=[{**bulk,"shape":[count],"count":count},scalar]
    # 65536 numeric bytes fit, but 8-byte aligned staging spans 65540.
    alignment_overflow=package([TuningEntry(("vector",),"gains","f32",(count,),tuple([1.0]*count)),ent])
    with pytest.raises(EditorTuningError,match="64 KiB"):
        _hot_selection(binding,alignment_overflow,["mix"],bulk_supported=True,registered_runtime_slots=inventory)
    binding.slots=[{**scalar,"node":f"s{i}","instance_path":[f"s{i}"],"data_id":i} for i in range(129)]
    too_many_scalar=package([TuningEntry((f"s{i}",),"gain_db","f32",(),1.0) for i in range(129)])
    with pytest.raises(EditorTuningError):
        _hot_selection(binding,too_many_scalar,["mix"],bulk_supported=True)
    binding.slots=[{**bulk,"node":f"v{i}","instance_path":[f"v{i}"],"data_id":i,"shape":[1],"count":1} for i in range(1025)]
    too_many_slots=package([TuningEntry((f"v{i}",),"gains","f32",(1,),(1.0,)) for i in range(1025)])
    with pytest.raises(EditorTuningError):
        _hot_selection(binding,too_many_slots,["mix"],bulk_supported=True)


def _mixed_device_project(dest):
    """Simple disposable device graph with scalar and actual rank-2 arrays.
    Device names are intentionally nonexistent, so a real-device open cannot succeed.
    """
    import yaml
    dest.mkdir()
    nodes=[
        {"id":"source","component":"orpheus.builtin.device_in","params":{
            "channels":2,"sample_rate":48000,"source":"loopback","device":"HOT_FIXTURE_NO_REAL_INPUT"}},
        {"id":"scalar","component":"orpheus.builtin.gain","params":{"channels":2,"gain_mode":0,"gain_db":0.0}},
        {"id":"vector","component":"orpheus.builtin.gain","params":{"channels":2,"gain_mode":2,"gains":"1,1"}},
        {"id":"matrix","component":"orpheus.builtin.matrix_mul","params":{"rows":2,"cols":2,"matrix":"1,0,0,1"}},
        {"id":"fir","component":"orpheus.builtin.fir_bank","params":{"channels":2,"num_taps":3,
             "coefs_mode":"per_channel","initial_coefs_per_channel":"1,0,0,1,0,0"}},
        {"id":"sink","component":"orpheus.builtin.device_out","params":{
            "channels":2,"sample_rate":48000,"device":"HOT_FIXTURE_NO_REAL_OUTPUT"}},
    ]
    document={"version":"0.1.0","metadata":{"name":dest.name},"sample_rate":48000,"block_size":128,
              "flow_mode":"task_sequence","target":"win","graph":{"nodes":nodes,"connections":[
                  {"from":f"{a['id']}:out","to":f"{b['id']}:in"} for a,b in zip(nodes,nodes[1:])]}}
    (dest/"project.yaml").write_text(yaml.safe_dump(document,sort_keys=False),encoding="utf8",newline="\n")


def _mixed_package(binding):
    targets=[("scalar","gain_db",()),("vector","gains",(2,)),("matrix","matrix",(4,)),("fir","coefs_per_channel",(6,))]
    slots=[next(s for s in binding.slots if s['instance_path']==[node] and s['slot']==key) for node,key,_ in targets]
    assert slots[2]["catalog_shape"]==[2,2] and slots[3]["catalog_shape"]==[2,3]
    assert all(slot["shape"]==list(shape) for slot,(_,_,shape) in zip(slots,targets))
    groups_values=[
        ("a",(-3.0,(.5,1.25),(.8,0.,0.,.9),(1.,0.,0.,.5,0.,0.))),
        ("b",(-1.0,(.7,.9),(.5,.1,.2,.5),(.5,0.,0.,.8,0.,0.))),
    ]
    groups=tuple(TuningGroup(gid,gid,{},tuple(TuningEntry((node,),key,"f32",shape,value)
        for (node,key,shape),value in zip(targets,values))) for gid,values in groups_values)
    return encode_json(TuningPackage(binding.compatibility,groups)), slots, groups_values


def test_mixed_group_rejected_on_old_host_and_without_live_registration(monkeypatch):
    name="test_editor_hot_mixed_mock_"+uuid.uuid4().hex[:12];dest=ROOT/"workspace"/name
    _mixed_device_project(dest)
    FakeProcessSession.made=[];FakeProcessSession.capable=True;FakeProcessSession.bulk_capable=False
    monkeypatch.setattr(app_module,"ProcessBridgeSession",FakeProcessSession)
    monkeypatch.setattr(app_module.ComponentBuilder,"build_runtime_target",lambda _self,_target,output,**_:output)
    monkeypatch.setattr(app_module,"component_status",lambda *_a,**_k:{
        "can_generate":False,"generation":{"current":True},"build":{"current":True}})
    try:
        with EditorClient(app_module.create_app(ROOT)) as client:
            project=f"/api/projects/{name}";base=project+"/tuning"
            s=_ok(client.post(project+"/run"))["tuning"]
            session=FakeProcessSession.made[-1]
            raw,slots,_=_mixed_package(session.tuning_live_launch.binding)
            s=_ok(client.post(base+"/import",params={"generation":s["generation"]},
                files={"file":("mixed.json",raw,"application/json")}))
            s=_ok(client.post(base+"/select",json={"generation":s["generation"],"group_ids":["a"]}))
            def apply(s):
                return client.post(base+"/hot_apply",json={"generation":s["generation"],"session_id":session.session_id})
            assert not s["live"]["bulk_supported"] and s["selected_valid"] and not s["hot_selection_valid"]
            assert apply(s).status_code==409 and not session.calls and s["last_hot_application"] is None
            FakeProcessSession.bulk_capable=True
            s=_ok(client.get(base+"/status"))
            assert s["live"]["bulk_supported"] and not s["live"]["bulk_inventory_verified"]
            assert not s["hot_selection_valid"] and apply(s).status_code==409 and not session.calls
            # Explicit MOCK registration proof, actual test below uses native startup dump.
            session.tuning_live_launch.registered_runtime_slots=frozenset((tuple(v["instance_path"]),v["slot"]) for v in slots[:-1])
            s=_ok(client.get(base+"/status"))
            assert s["live"]["bulk_inventory_verified"] and not s["hot_selection_valid"]
            assert apply(s).status_code==409 and not session.calls
            session.tuning_live_launch.registered_runtime_slots=frozenset((tuple(v["instance_path"]),v["slot"]) for v in slots)
            s=_ok(client.get(base+"/status"))
            assert s["hot_selection_valid"]
            assert s["hot_selection_summary"]["bulk_slots"]==3
            assert s["hot_selection_summary"]["scalar_slots"]==1
            assert s["hot_selection_summary"]["numeric_bytes"]==52
            assert [r["catalog_shape"] for r in s["hot_selection_summary"]["flat_layouts"]]==[[2,2],[2,3]]
            s=_ok(apply(s));assert session.calls[0][:2]==("a",4)
            assert s["last_hot_application"]["status"]=="applied" and s["last_hot_application"]["bulk_slots"]==3
            assert s["live"]["active_group_ids"]==["a"]
            _ok(client.post(project+"/rt/stop"))
    finally:
        FakeProcessSession.capable=True;FakeProcessSession.bulk_capable=False
        if dest.resolve().parent==(ROOT/"workspace").resolve() and dest.name.startswith("test_editor_hot_mixed_mock_"):
            shutil.rmtree(dest)


def test_real_native_editor_hot_mixed_flat_layout_without_soundcard(monkeypatch,tmp_path):
    """Actual mixed scalar/2x2 matrix/2x3 FIR/Gain BULK in one Bridge CALL."""
    import os
    configured=os.environ.get("ORPHEUS_HOT_TEST_HOST")
    components=os.environ.get("ORPHEUS_HOT_TEST_COMPONENTS")
    if not configured or not components:
        pytest.skip("set ORPHEUS_HOT_TEST_HOST and ORPHEUS_HOT_TEST_COMPONENTS to isolated new host/component trees")
    executable=Path(configured).resolve();component_root=Path(components).resolve()
    if (not executable.is_file() or not component_root.is_dir() or
            not executable.is_relative_to((ROOT/"build").resolve()) or not component_root.is_relative_to((ROOT/"build").resolve())):
        pytest.fail("fixture executable/components must be explicitly selected build-tree paths")
    from orpheus_core.server.bridge_process_session import ProcessBridgeSession
    name="test_editor_hot_mixed_native_"+uuid.uuid4().hex[:12];dest=ROOT/"workspace"/name
    _mixed_device_project(dest)
    capture=tmp_path/"capture.f32";sessions=[]
    def fixture_process(argv,*args,**kwargs):
        actual=[*argv];actual[2]=str(component_root)
        session=ProcessBridgeSession([*actual,"--test-pcm-clock",str(capture)],*args,**kwargs)
        sessions.append(session)
        return session
    monkeypatch.setattr(app_module,"ProcessBridgeSession",fixture_process)
    monkeypatch.setattr(app_module.ComponentBuilder,"build_runtime_target",lambda *_a,**_k:executable)
    monkeypatch.setattr(app_module,"component_status",lambda *_a,**_k:{
        "can_generate":False,"generation":{"current":True},"build":{"current":True}})
    try:
        with EditorClient(app_module.create_app(ROOT)) as client:
            project=f"/api/projects/{name}";base=project+"/tuning"
            s=_ok(client.post(project+"/run"))["tuning"];run=s["live"]["session_id"]
            assert s["live"]["supported"] and s["live"]["bulk_supported"] and s["live"]["bulk_inventory_verified"],s
            assert s["snapshot"]["available"],s
            session=sessions[-1];pid=session.proc.pid
            raw,slots,groups_values=_mixed_package(session.tuning_live_launch.binding)
            # Native startup ORPHDUMP yields flat vectors with retained catalog
            # dimensional layout metadata; no nested value schema was required.
            exported=decode_package(client.get(base+"/export",params={"format":"json","category":"all"}).content)
            metadata=exported.to_dict()["groups"][0]["metadata"]
            layouts={(tuple(row["instance_path"]),row["slot"]):row for row in metadata["array_layouts"]}
            assert layouts[(("matrix",),"matrix")]["catalog_shape"]==[2,2]
            assert layouts[(("fir",),"coefs_per_channel")]["shape"]==[6]
            assert layouts[(("fir",),"coefs_per_channel")]["storage_order"]=="row_major"
            s=_ok(client.post(base+"/import",params={"generation":s["generation"]},
                files={"file":("mixed.json",raw,"application/json")}))
            for gid,values in groups_values:
                s=_ok(client.post(base+"/select",json={"generation":s["generation"],"group_ids":[gid]}))
                assert s["hot_selection_valid"],s["hot_selection_error"]
                s=_ok(client.post(base+"/hot_apply",json={"generation":s["generation"],"session_id":run}))
                assert s["last_hot_application"]["status"]=="applied",s
                assert s["last_hot_application"]["written"]==s["last_hot_application"]["verified"]==4
                assert s["last_hot_application"]["bulk_slots"]==3
                assert s["live"]["session_id"]==run and s["live"]["active_group_ids"]==[gid]
                for slot,value in zip(slots,values):
                    if slot["shape"]:
                        got=_ok(client.post(project+"/rt/read_bulk",json={"id":slot["data_id"]}))
                        assert got["values"]==pytest.approx(value,abs=1e-6)
                    else:
                        got=_ok(client.post(project+"/rt/read",json={"id":slot["data_id"]}))
                        assert got["value"]==pytest.approx(value,abs=.01)
                assert s["snapshot"]["stale"]
            assert len(sessions)==1 and session.running and session.proc.pid==pid
            assert _ok(client.post(project+"/rt/stop"))["exit_code"]==0
        assert capture.stat().st_size>0
    finally:
        if dest.resolve().parent==(ROOT/"workspace").resolve() and dest.name.startswith("test_editor_hot_mixed_native_"):
            shutil.rmtree(dest)


def test_rank2_projection_preserves_legacy_fingerprints_and_scalar_package(tmp_path):
    from copy import deepcopy
    from orpheus_core.registry import Registry
    from orpheus_core.project import ProjectLoader
    from orpheus_core.tuning_import import inspect_model,preflight,TuningImportError
    dest=tmp_path/"project";_mixed_device_project(dest)
    registry=Registry([ROOT/"components"]);registry.scan()
    old=deepcopy(registry)
    for cid in ["orpheus.builtin.gain","orpheus.builtin.matrix_mul","orpheus.builtin.fir_bank"]:
        manifest=old.get(cid).manifest
        for item in manifest.get("parameters",[]):
            if isinstance(item.get("bulk"),dict):
                item["bulk"].pop("update_policy",None)
        for item in manifest.get("bulk_bindings",[]):
            item.pop("update_policy",None)
    new_project=ProjectLoader(registry,package_root=tmp_path).load(dest/"project.yaml")
    old_project=ProjectLoader(old,package_root=tmp_path).load(dest/"project.yaml")
    new=inspect_model(new_project,new_project.registry or registry,target="win",backend="dynamic")
    legacy=inspect_model(old_project,old_project.registry or old,target="win",backend="dynamic")
    assert new.compatibility==legacy.compatibility
    for node,key,catalog_shape in [("matrix","matrix",[2,2]),("fir","coefs_per_channel",[2,3])]:
        lookup=lambda b:next(slot for slot in b.slots if slot["instance_path"]==[node] and slot["slot"]==key)
        a,b=lookup(legacy),lookup(new)
        assert a["data_id"]==b["data_id"]
        assert a["shape"]==catalog_shape and not a["host_candidate"]
        assert b["catalog_shape"]==catalog_shape and b["host_candidate"] and b["storage_order"]=="row_major"
        assert b["shape"]==[a["count"]]
    scalar=TuningEntry(("scalar",),"gain_db","f32",(),1.0)
    old_pack=TuningPackage(legacy.compatibility,(TuningGroup("scalar","scalar",{},(scalar,)),))
    assert preflight(new,encode_json(old_pack),["scalar"])["operations"][0]["value"]==1.0
    raw,_,_=_mixed_package(new)
    assert preflight(new,raw,["a"],allow_runtime_discovery=True)["operations"][-1]["shape"]==[6]
    filtered=preflight(legacy,raw,["a"],allow_runtime_discovery=True)
    assert filtered["match"]["matched"]==2 and filtered["match"]["incompatible"]==2
