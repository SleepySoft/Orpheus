"""WAV 采样率失配必须在两条执行实现启动时拒绝，不能静默变速。"""
from dataclasses import asdict
import json
from pathlib import Path
import struct
import subprocess
import wave

import pytest

from orpheus_core.builder import run_cmake_with_msvc_env
from orpheus_core.compiler import GraphCompiler
from orpheus_core.generator import CodeGenerator
from orpheus_core.project import Connection,Graph,Node,PortRef,Project,Task
from orpheus_core.registry import Registry
from test_generated_double_bank import _build

ROOT=Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def registry():
    registry=Registry([ROOT/"components"]);registry.scan()
    result=run_cmake_with_msvc_env(["cmake","--build",str(ROOT/"build"),"--target",
        "orpheus_runtime","orpheus_builtin_wav_in","orpheus_builtin_null_sink"],cwd=ROOT,build_dir=ROOT/"build")
    assert result.returncode==0,result.stdout+result.stderr
    return registry


@pytest.mark.parametrize("file_rate,graph_rate",[(44100,48000),(48000,44100),(44100,44100),(48000,48000)])
def test_sample_rate_checked_before_processing(tmp_path,registry,file_rate,graph_rate):
    path=tmp_path/"input.wav"
    with wave.open(str(path),"wb") as stream:
        stream.setparams((2,2,file_rate,0,"NONE","not compressed"))
        stream.writeframes(struct.pack("<hh",1000,-1000)*256)
    project=Project(flow_mode="task_sequence",sample_rate=graph_rate,block_size=128,
        tasks={"default":Task("default",sample_rate=graph_rate,block_size=128)},graph=Graph(nodes={
            "source":Node("source","orpheus.builtin.wav_in",params={"file_path":str(path),"channels":2}),
            "output":Node("output","orpheus.builtin.null_sink",params={"channels":2}),
        },connections=[Connection(PortRef("source","out"),PortRef("output","in"))]))
    plan=GraphCompiler(registry).compile(project)
    plan_path=tmp_path/"plan.json";plan_path.write_text(json.dumps(asdict(plan)),encoding="utf-8")
    generated=tmp_path/"generated";CodeGenerator(registry,ROOT).generate(plan,generated)
    executable=_build(generated,tmp_path)
    commands=[
        [str(ROOT/"build/orpheus_runtime.exe"),str(plan_path),str(ROOT/"build/components"),"--map"],
        [str(executable),"1"],
    ]
    for command in commands:
        result=subprocess.run(command,cwd=tmp_path,capture_output=True,text=True,encoding="utf-8")
        if file_rate==graph_rate:
            assert result.returncode==0,result.stdout+result.stderr
        else:
            assert result.returncode!=0
            assert "WAV 采样率不匹配" in result.stderr
            assert str(file_rate) in result.stderr and str(graph_rate) in result.stderr
            assert "mp3_in" in result.stderr and "拒绝启动" in result.stderr
