"""使用两种真实宿主的回调，无声卡验证跨环尾、不同设备周期和 XRun 计数。"""
from dataclasses import asdict
import json
from pathlib import Path
import shutil
import subprocess

from orpheus_core.builder import run_cmake_with_msvc_env
from orpheus_core.compiler import GraphCompiler
from orpheus_core.generator import CodeGenerator
from orpheus_core.project import Connection,Graph,Node,PortRef,Project
from orpheus_core.registry import Registry
from test_generated_double_bank import _build

ROOT=Path(__file__).resolve().parents[2]


def test_real_host_callbacks_preserve_wrapped_audio(tmp_path):
    registry=Registry([ROOT/"components"]);registry.scan()
    project=Project(flow_mode="task_sequence",block_size=128,graph=Graph(nodes={
        "input":Node("input","orpheus.builtin.device_in",params={"channels":2}),
        "output":Node("output","orpheus.builtin.device_out",params={"channels":2}),
    },connections=[Connection(PortRef("input","out"),PortRef("output","in"))]))
    plan=GraphCompiler(registry).compile(project,target="win")
    path=tmp_path/"plan.json";path.write_text(json.dumps(asdict(plan)),encoding="utf-8")
    generated=tmp_path/"generated";CodeGenerator(registry,ROOT).generate(plan,generated)
    for filename in ("host_ring_callbacks_generated.c","host_ring_callbacks.inc"):
        shutil.copy2(ROOT/"tests"/filename,generated/"src"/filename)
    with (generated/"CMakeLists.txt").open("a",encoding="utf-8",newline="\n") as file:
        file.write("\nadd_executable(host_ring_callbacks src/host_ring_callbacks_generated.c)\n"
            "target_link_libraries(host_ring_callbacks PRIVATE orpheus_graph)\n"
            "if(WIN32)\n target_link_libraries(host_ring_callbacks PRIVATE ole32 oleaut32 uuid winmm)\n"
            "elseif(APPLE)\n target_link_libraries(host_ring_callbacks PRIVATE "
            '"-framework CoreFoundation" "-framework CoreAudio" "-framework AudioToolbox" pthread m)\n'
            "else()\n target_link_libraries(host_ring_callbacks PRIVATE pthread m ${CMAKE_DL_LIBS})\nendif()\n")
    build=run_cmake_with_msvc_env(["cmake","--build",str(ROOT/"build"),"--target",
        "host_ring_callbacks_dynamic","orpheus_builtin_device_in","orpheus_builtin_device_out"],cwd=ROOT,build_dir=ROOT/"build")
    assert build.returncode==0,build.stdout+build.stderr
    _build(generated,tmp_path)
    commands=[
        [str(ROOT/"build/tests/host_ring_callbacks_dynamic.exe"),str(path),str(ROOT/"build/components")],
        [str(generated/"build/host_ring_callbacks.exe")],
    ]
    for command in commands:
        result=subprocess.run(command,cwd=tmp_path,capture_output=True,text=True,encoding="utf-8")
        assert result.returncode==0,result.stdout+result.stderr
