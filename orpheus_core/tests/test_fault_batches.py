"""同步批处理也通过Bridge获取最终错误状态，正常双路径保持WAV字节一致。"""
from pathlib import Path
import struct
import uuid
import wave

import pytest
from editor_client import EditorClient as TestClient
from orpheus_core.server.app import create_app

ROOT=Path(__file__).resolve().parents[2]

@pytest.mark.parametrize("missing",[False,True])
def test_batch_run_returns_bridge_fault_snapshot(tmp_path,missing):
    name="test_fault_batch_"+uuid.uuid4().hex[:8]
    source=tmp_path/"input.wav"
    if not missing:
        with wave.open(str(source),"wb") as stream:
            stream.setparams((2,2,48000,0,"NONE","not compressed"))
            stream.writeframes(struct.pack("<hh",1000,-1000)*384)
    with TestClient(create_app(ROOT)) as client:
        assert client.post("/api/projects",json={"name":name}).status_code==201
        try:
            document=client.get(f"/api/projects/{name}").json()
            document.update(sample_rate=48000,block_size=128,flow_mode="task_sequence",graph={"nodes":[
                {"id":"source","component":"orpheus.builtin.wav_in","params":{"file_path":str(source),"channels":2}},
                {"id":"output","component":"orpheus.builtin.wav_out","params":{"file_path":"outputs/result.wav","channels":2}},
            ],"connections":[{"from":"source:out","to":"output:in"}]})
            assert client.put(f"/api/projects/{name}",json=document).status_code==200
            previous=None
            for action in ("run","run_generated"):
                response=client.post(f"/api/projects/{name}/{action}")
                assert response.status_code==200,response.text
                result=response.json()
                assert result["fault_ready"] and result["fault_supported"]
                assert result["fault_final_complete"] and result["session_id"]
                faults={entry["node"]:entry for entry in result["faults"]}
                if missing:
                    assert result["status"]=="error" and result["endpoint_faulted"]
                    assert faults["source"]["flags"]==0x20000000
                    assert faults["source"]["code"]==-6
                else:
                    assert result["status"]=="ok",result
                    assert not any(entry["flags"] for entry in faults.values())
                    output=ROOT/"workspace"/name/"outputs/result.wav"
                    with wave.open(str(output),"rb") as stream:
                        assert stream.getnframes()==384
                    if previous is not None:assert output.read_bytes()==previous
                    previous=output.read_bytes()
        finally:
            client.delete(f"/api/projects/{name}")
