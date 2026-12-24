"""故障协议拒绝不完整/越界分页，REST只转发Bridge服务。"""
import importlib
import struct
from pathlib import Path

import pytest
from editor_client import EditorClient as TestClient
from orpheus_core.link.message import decode_fault_page, decode_fault_names
from orpheus_core.server.session_manager import RuntimeSessionManager


def test_decode_flags_and_signed_code():
    record=struct.pack("<10I",0,0x80000000,0x80000000,0xFFFFFFFB,2,3,7,1,9,2)
    entry=decode_fault_page(struct.pack("<4I",0,1,1,0)+record)["entries"][0]
    assert entry["flags"]==0x80000000 and entry["code"]==-5
    assert entry["frame_index"]==2**32+7 and entry["epoch"]==2*2**32+9


@pytest.mark.parametrize("payload",[b"",struct.pack("<4I",2,1,0,0),struct.pack("<4I",0,1,1,0),struct.pack("<4I",0,0,0,0)+b"extra"])
def test_reject_invalid_fault_page(payload):
    with pytest.raises(ValueError):decode_fault_page(payload)


def test_names_are_utf8_and_bound_to_indices():
    name="播放器__增益".encode()
    payload=struct.pack("<4I",3,4,1,0)+struct.pack("<2I",3,len(name))+name
    payload+=bytes((-len(name))%4)
    assert decode_fault_names(payload)["names"]==["播放器__增益"]
    with pytest.raises(ValueError):decode_fault_names(payload[:-1])
    with pytest.raises(ValueError):decode_fault_names(payload[:16]+struct.pack("<2I",2,len(name))+payload[24:])


def test_rest_faults_use_session_bridge_and_validate_clear(monkeypatch):
    module=importlib.import_module("orpheus_core.server.app")
    manager=RuntimeSessionManager()
    class Session:
        running=True
        session_id='run-a'
        def poll_faults(self):return [{"index":0,"node":"gain","flags":1,"generation":4}]
        def snapshot(self):return {"faults":self.poll_faults(),"running":True}
        def clear_fault(self,index,generation,mask,*,session_id=None):self.request=(index,generation,mask)
        def stop(self):self.running=False
        def close(self):pass
    session=Session();manager.adopt("demo",session)
    monkeypatch.setattr(module,"RuntimeSessionManager",lambda:manager)
    with TestClient(module.create_app(Path(__file__).resolve().parents[2])) as client:
        assert client.get("/api/projects/demo/rt/faults").json()["faults"][0]["flags"]==1
        response=client.post("/api/projects/demo/rt/faults/clear",json={"index":0,"generation":4,"session_id":"run-a"})
        assert response.json()=={"status":"queued"}
        assert session.request==(0,4,0xFFFFFFFF)
        session.running=False
        replacement=Session();replacement.session_id='run-b'
        manager.adopt('demo',replacement)
        response=client.post("/api/projects/demo/rt/faults/clear",json={"index":0,"generation":4,"session_id":"run-a"})
        assert response.status_code==409
        assert not hasattr(replacement,'request')
        assert client.post("/api/projects/demo/rt/faults/clear",json={"index":0,"generation":4}).status_code==422
        assert client.post("/api/projects/demo/rt/faults/clear",json={"index":-1,"generation":4}).status_code==422
        assert client.post("/api/projects/demo/rt/faults/clear",json={"index":0,"generation":2**32}).status_code==422


def test_sparse_fault_page_cursor_can_skip_healthy_instances():
    record=struct.pack("<10I",7,0,1,0,1,2,0,0,0,0)
    page=decode_fault_page(struct.pack("<4I",0,1000,1,1000)+record)
    assert page["next"]==1000 and page["entries"][0]["instance_index"]==7
    assert page["entries"][0]["count"]==1  # 已解除的历史仍需传输
    page=decode_fault_page(struct.pack("<4I",0,1000,0,1000))
    assert page["entries"]==[] and page["next"]==1000
