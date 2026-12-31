"""真实 DLL 重复交付：停在 A 发布之后，保留 B 的旧副本并从原生调用栈继续。"""

import json
import os
import subprocess
from dataclasses import asdict
from pathlib import Path

import pytest

from orpheus_core.builder import run_cmake_with_msvc_env
from orpheus_core.compiler import GraphCompiler
from orpheus_core.project import Connection, Graph, Node, PortRef, Project
from orpheus_core.registry import Registry
from test_interface_delivery import (
    ROOT, SOURCE, CAPTURE, TRIGGER_SOURCE, TRIGGER_CAPTURE, audio, create_component, scalar, runtime_library_dir,
)


HARNESS = r'''
#include "orpheus_runtime/runtime.h"
#include "orpheus_runtime/debug_execution.h"
#include <chrono>
#include <iostream>
#include <thread>

int main(int argc, char** argv) {
    if (argc != 4) return 1;
    orpheus::Runtime runtime;
    if (runtime.load_plan(orpheus::Plan::load_from_file(argv[1]), argv[2])) return 2;
    OrpheusValue value{};
    value.type = ORPHEUS_VALUE_INT;
    value.value.i32 = argv[3][0] - '0';
    const bool fail = value.value.i32 == 3;
    if (runtime.set_parameter("source", "mode", value)) return 3;
    if (fail) {
        value.type = ORPHEUS_VALUE_BOOL;
        value.value.b = true;
        if (runtime.set_parameter("capture", "fail", value)) return 4;
    }
    orpheus::DebugExecution d;
    if (!runtime.set_inspector(&d) || !d.set_breakpoint("source", "PUBLISH", "a")) return 5;
    int rc = 0;
    std::thread worker([&] { rc = runtime.process_task("task_source", 8); });
    int result = 6;
    for (int i = 0; i < 2000; ++i) {
        auto s = d.status(0, 0);
        if (s.paused) {
            std::cout << d.status_json() << '\n';
            if (d.command("Continue", s.pause_id)) result = 0;
            break;
        }
        std::this_thread::sleep_for(std::chrono::milliseconds(1));
    }
    if (result) d.drain();
    worker.join();
    std::cout << d.status_json() << '\n';
    return rc == (fail ? ORPHEUS_ERR_UNSUPPORTED : ORPHEUS_OK) ? result : 7;
}
'''


def _archive(directory, name):
    return next(path.as_posix() for path in directory.glob(f"*{name}.*")
                if path.suffix in {".a", ".lib"})


@pytest.fixture(scope="module", params=[False, True], ids=["audio", "trigger"])
def debug_delivery(tmp_path_factory, request):
    work = tmp_path_factory.mktemp("debug_delivery")
    trigger = request.param
    registry = Registry()
    outputs = {"a": audio("output", drive_port_no=1), "b": audio("output", drive_port_no=2),
               "mode": scalar("int", 0)}
    inputs = {"a": audio("input", process=True), "b": audio("input", process=True),
              "trace": scalar("int", 0), "calls": scalar("int", 0),
              "last": scalar("float", 0.0), "total": scalar("float", 0.0),
              "frame": scalar("int", 0), "epoch": scalar("int", 0),
              "fail": scalar("bool", False)}
    if trigger:
        for ports in (inputs, outputs):
            for key in ("a", "b"):
                ports[key].pop("channels")
                ports[key].pop("sample_format")
                ports[key]["type"] = "trigger"
    source = create_component(work, "interface_source", outputs,
                              TRIGGER_SOURCE if trigger else SOURCE, source=True)
    capture = create_component(work, "interface_capture", inputs,
                               TRIGGER_CAPTURE if trigger else CAPTURE)
    components = [registry.add_manifest(m) for m in (source, capture)]
    project = Project(flow_mode="task_sequence", block_size=8, graph=Graph(
        nodes={"source": Node("source", "orpheus.test.interface_source"),
               "capture": Node("capture", "orpheus.test.interface_capture")},
        connections=[Connection(PortRef("source", key), PortRef("capture", key))
                     for key in ("a", "b")],
    ))
    plan = GraphCompiler(registry).compile(project)
    (work / "plan.json").write_text(json.dumps(asdict(plan)), encoding="utf-8")
    (work / "step.cpp").write_text(HARNESS, encoding="utf-8")

    # 可使用单独构建的运行库，避免误连旧缓存；只在临时目录编译此测试的组件和宿主。
    native = Path(os.environ.get("ORPHEUS_DEBUG_BUILD_DIR", ROOT / "build")).resolve()
    runtime = _archive(runtime_library_dir(native), "orpheus_runtime_lib")
    bridge = _archive(native / "orpheus_abi", "orpheus_bridge_endpoint")
    cmake = [
        "cmake_minimum_required(VERSION 3.16)", "project(debug_delivery C CXX)",
        "set(CMAKE_C_STANDARD 11)", "set(CMAKE_CXX_STANDARD 11)",
        "if(MSVC)", "add_compile_options(/utf-8 /EHsc)", "endif()",
        "find_package(Threads REQUIRED)", "add_executable(step step.cpp)",
        f'include_directories("{ROOT.as_posix()}/orpheus_runtime/include" '
        f'"{ROOT.as_posix()}/orpheus_abi/include")',
        f'target_link_libraries(step PRIVATE "{runtime}" "{bridge}" Threads::Threads ${{CMAKE_DL_LIBS}})',
        "if(WIN32)", "target_link_libraries(step PRIVATE ws2_32)", "endif()",
    ]
    for info in components:
        name = info.id.replace(".", "_")
        cmake.extend([
            f"add_library({name} SHARED",
            *[f'  "{p.as_posix()}"' for p in registry.source_files(info)], ")",
            f'target_compile_definitions({name} PRIVATE ORPHEUS_BUILDING_COMPONENT)',
            f'target_include_directories({name} PRIVATE '
            + " ".join(f'"{p.as_posix()}"' for p in registry.include_dirs(info)) + ")",
            f'set_target_properties({name} PROPERTIES PREFIX "lib")',
        ])
    (work / "CMakeLists.txt").write_text("\n".join(cmake) + "\n", encoding="utf-8")
    build = work / "build"
    args = ["cmake", "-S", str(work), "-B", str(build), "-G", "Ninja", "-DCMAKE_BUILD_TYPE=Release"]
    for line in (native / "CMakeCache.txt").read_text(encoding="utf-8").splitlines():
        if line.startswith(("CMAKE_C_COMPILER:", "CMAKE_CXX_COMPILER:")):
            args.append(f"-D{line.split(':', 1)[0]}={line.split('=', 1)[1]}")
    for cmd in (args, ["cmake", "--build", str(build)]):
        result = run_cmake_with_msvc_env(cmd, work, native)
        assert result.returncode == 0, result.stdout + result.stderr
    return work, build, trigger


@pytest.mark.parametrize("mode", [2, 3], ids=["repeat", "child-error"])
def test_stackful_delivery(debug_delivery, mode):
    work, build, trigger = debug_delivery
    exe = build / ("step.exe" if os.name == "nt" else "step")
    result = subprocess.run([str(exe), str(work / "plan.json"), str(build), str(mode)],
                            capture_output=True, timeout=15, text=True, encoding="utf-8")
    assert result.returncode == 0, result.stdout + result.stderr
    before, after = [json.loads(line) for line in result.stdout.splitlines()]
    assert before["paused"] and before["current"]["port"] == "a"
    assert not after["paused"] and after["current"]["kind"] == "TICK_END"
    assert before["events"] == after["events"][:len(before["events"])]
    events = after["events"]
    pubs = [e for e in events if e["kind"] == "PUBLISH"]
    consumers = [e for e in events if e["node"] == "capture" and e["kind"] == "ENTER"]
    assert [e["port"] for e in pubs] == (["b", "a", "b"] if mode == 2 else ["b", "a"])
    assert [e["parent_emit_id"] for e in consumers] == [e["emit_id"] for e in pubs]
    assert len({e["call_id"] for e in pubs}) == 1
    assert len({e["call_id"] for e in consumers}) == len(pubs)
    assert [e["frame_index"] for e in consumers] == ([0, 0, 5] if mode == 2 else [0, 0])
    assert not any(e["kind"] == "ENTER" and e["node"] == "capture" and e["port"] == "a"
                   for e in before["events"])
    if trigger:
        assert all(not e["samples"] and e["channels"] == 0 for e in pubs + consumers)
    else:
        assert [e["samples"] for e in pubs] == [[x] * 8 for x in [2, 1, 3][:len(pubs)]]
    returns = [e for e in events if e["node"] == "capture" and e["kind"] == "RETURN"]
    if mode == 2:
        assert [e["values"]["trace"] for e in returns] == [2, 21, 212]
        assert [e["values"]["total"] for e in returns] == ([2, 3, 5] if trigger else [16, 24, 48])
        assert events[-1]["rc"] == 0
    else:
        assert returns[-1]["values"]["trace"] == 2
        assert [e["kind"] for e in events[-4:]] == ["RETURN", "RESUME", "RETURN", "TICK_END"]
        assert all(e["rc"] == -2 for e in events[-4:])
