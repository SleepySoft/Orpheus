"""Standalone f32 state through actual generated model API and dynamic runtime."""
import json
import os
import subprocess
from dataclasses import asdict
from pathlib import Path

from orpheus_core.builder import run_cmake_with_msvc_env
from orpheus_core.compiler import GraphCompiler
from orpheus_core.model_export import export_model
from orpheus_core.model_ports import compile_model_plan
from orpheus_core.project import ProjectLoader
from orpheus_core.registry import Registry
from test_generated_double_bank import _build
from test_interface_delivery import runtime_library_dir

ROOT = Path(__file__).resolve().parents[2]
EXE_SUFFIX = ".exe" if os.name == "nt" else ""


def _state_model(tmp_path):
    registry = Registry([ROOT / "components"])
    registry.scan()
    def state(id, direction, endpoint, channels, elements, semantic, shape, **model):
        port = dict(id=id, type="bulk", direction=direction, sample_format="f32",
                    channels=channels, block_size=elements, semantic=semantic,
                    shape=shape, maps_to=endpoint, model_port=model)
        if direction == "input":
            port.update(timing="latest", process=False)
        return port
    doc = dict(version="0.1.0", sample_rate=48000, block_size=24,
               flow_mode="task_sequence", models=["demo.state"],
               graph=dict(nodes=[], connections=[]),
               subcomponents=[dict(id="demo.state", name="State arithmetic",
                   ports=[
                       state("scale", "input", "scaled:gain", 1, 1, "scalar", [], initial=0.5),
                       state("gains", "input", "split:gain", 2, 2, "matrix", [2, 2], initial=[1e-50, 2, 3, 4]),
                       dict(id="tick", type="trigger", direction="input", maps_to="divider:in",
                            model_port=dict(drive=dict(kind="periodic", reference_rate=48000, period_frames=24))),
                       state("result", "output", "scaled:out", 2, 4, "matrix", [4, 2]),
                   ],
                   graph=dict(nodes=[
                       dict(id="divider", component="orpheus.builtin.trigger_divider", params=dict(factor=2, phase=0)),
                       dict(id="seed", component="orpheus.builtin.state_array_source",
                            params=dict(channels=2, elements=4, initial_values="1,1,1,1,1,1,1,1")),
                       dict(id="split", component="orpheus.builtin.complex_gain_split",
                            params=dict(channels=2, elements=2)),
                       dict(id="scaled", component="orpheus.builtin.bulk_scale",
                            params=dict(channels=2, elements=4)),
                   ], connections=[{"from": "divider:out", "to": "seed:tick"},
                                   {"from": "seed:out", "to": "split:in"},
                                   {"from": "split:reverb", "to": "scaled:in"}]))])
    return ProjectLoader(registry).load_document(doc, tmp_path / "project.yaml")


def test_generated_latest_state_set_read_and_persistence(tmp_path):
    project = _state_model(tmp_path)
    output = tmp_path / "generated"
    plan = export_model(project, "demo.state", output, ROOT, target="auto")
    header = (output / "include/orpheus_model.h").read_text(encoding="utf8")
    assert "ORPHEUS_STATE_scale_ELEMENTS = 1" in header
    assert "ORPHEUS_STATE_gains_ELEMENTS = 4" in header
    assert "ORPHEUS_STATE_result_ELEMENTS = 8" in header
    assert "orpheus_model_submit_gains" not in header
    ports = {p["id"]: p for p in json.loads((output / "model_ports.json").read_text(encoding="utf8"))["ports"]}
    assert ports["gains"]["shape"] == [2, 2] and "sample_rate" not in ports["gains"]
    assert ports["tick"]["requires"] == []
    assert plan.node_configs["supply_gains"]["component"] == "orpheus.builtin.state_array_source"
    assert plan.node_configs["capture_result"]["component"] == "orpheus.builtin.probe_bulk"
    (output / "src/main.c").write_text(r"""
#include "orpheus_model.h"
#include <math.h>
#include <stdio.h>
#define CHECK(x) do { if (!(x)) { fprintf(stderr,"line %d: %s\n",__LINE__,#x); return __LINE__; } } while(0)
static int expected(float a, float b, float c, float d) {
    float result[ORPHEUS_STATE_result_ELEMENTS];
    if (orpheus_model_read_result(result,ORPHEUS_STATE_result_ELEMENTS)) return 0;
    const float want[]={a,b,a,b,c,d,c,d};
    for(int i=0;i<8;i++) if(fabsf(result[i]-want[i])>1e-6f) return 0;
    return 1;
}
int main(void) {
    float g[]={2,4,6,8}, bad[]={1,NAN,2,3}, s=0.25f, result[8], v=2;
    CHECK(orpheus_model_set_scale(&s,1));
    CHECK(!orpheus_model_init());
    CHECK(orpheus_model_read_result(result,8));
    CHECK(!orpheus_model_published_result());
    CHECK(!orpheus_model_trigger_tick(0)); // explicit defaults without submit
    CHECK(orpheus_model_published_result()==1);
    CHECK(expected(0,1,1.5f,2));
    CHECK(expected(0,1,1.5f,2)); // non-consuming read
    CHECK(orpheus_model_read_result(NULL,8));
    CHECK(orpheus_model_read_result(result,7));
    CHECK(orpheus_model_set_gains(g,3));
    CHECK(orpheus_model_set_gains(bad,4));
    CHECK(orpheus_model_set_scale(NULL,1));
    CHECK(orpheus_model_set_scale(&s,2));
    CHECK(!orpheus_model_set_scale(&v,1)); // later valid set wins
    CHECK(!orpheus_model_set_scale(&s,1));
    CHECK(!orpheus_model_set_gains(g,4));
    CHECK(expected(0,1,1.5f,2)); // set does not trigger the graph
    CHECK(!orpheus_model_trigger_tick(1));
    CHECK(orpheus_model_published_result()==0); // divider skips publication
    CHECK(expected(0,1,1.5f,2)); // latest state remains available across skipped task
    CHECK(!orpheus_model_trigger_tick(2));
    CHECK(orpheus_model_published_result()==1);
    CHECK(expected(0.5f,1,1.5f,2));
    s=2;
    CHECK(!orpheus_model_set_scale(&s,1));
    CHECK(!orpheus_model_trigger_tick(3));
    CHECK(orpheus_model_published_result()==0 && expected(0.5f,1,1.5f,2));
    CHECK(!orpheus_model_trigger_tick(4));
    CHECK(expected(4,8,12,16));
    CHECK(!orpheus_model_trigger_tick(5));
    CHECK(orpheus_model_published_result()==0 && expected(4,8,12,16));
    CHECK(!orpheus_model_trigger_tick(6));
    CHECK(expected(4,8,12,16)); // state persists without resubmission
    orpheus_model_teardown();
    CHECK(orpheus_model_read_result(result,8));
    CHECK(!orpheus_model_init());
    CHECK(!orpheus_model_trigger_tick(0));
    CHECK(expected(0,1,1.5f,2)); // init restores defaults
    orpheus_model_teardown();
    puts("standalone scalar/matrix latest default, hot update, count, finite, persistence and reset passed");
    return 0;
}
""", encoding="utf8", newline="\n")
    app = _build(output, tmp_path).with_name("orpheus_generated_app" + EXE_SUFFIX)
    result = subprocess.run([app], cwd=tmp_path, encoding="utf8", capture_output=True)
    assert result.returncode == 0, result.stdout + result.stderr


def test_latest_state_array_dynamic_slot_shape_and_runtime(tmp_path):
    project = _state_model(tmp_path)
    flat, _, _ = compile_model_plan(project, "demo.state", target="auto")
    plan = GraphCompiler(project.registry).compile(flat, backend="dynamic")
    slot = next(s for s in plan.id_map if s["node"] == "supply_gains" and s["key"] == "values")
    assert slot["type"] == "float" and slot["count"] == 4
    assert slot["double_bank"]
    path = tmp_path / "plan.json"
    path.write_text(json.dumps(asdict(plan), ensure_ascii=False), encoding="utf8")
    # Isolate CMake and component builds. Existing native Runtime static library
    # is the same public implementation used by the other runtime tests.
    native = ROOT / "build"
    def archive(directory, target):
        name = target + ".lib" if os.name == "nt" else "lib" + target + ".a"
        path = directory / name
        if not path.is_file() and os.name == "nt":
            path = directory / ("lib" + target + ".a")  # MinGW
        return path
    libraries = [archive(runtime_library_dir(native), "orpheus_runtime_lib"),
                 archive(native / "orpheus_abi", "orpheus_bridge_endpoint"),
                 archive(native / "orpheus_abi", "orpheus_olink")]
    assert all(p.is_file() for p in libraries), "build the public Runtime first"
    quote = lambda path: '"' + path.as_posix() + '"'
    cmake = ["cmake_minimum_required(VERSION 3.16)",
             "project(model_state_dynamic_check C CXX)",
             "set(CMAKE_CXX_STANDARD 11)",
             "find_package(Threads REQUIRED)",
             "add_library(orpheus_abi INTERFACE)",
             "target_include_directories(orpheus_abi INTERFACE " + quote(ROOT / "orpheus_abi/include") + ")"]
    for component in sorted({n["component"] for n in plan.node_configs.values()}):
        info = project.registry.get(component)
        target = component.replace(".", "_")
        cmake.append("add_subdirectory(" + quote(info.root_dir) + " " + target + ")")
        cmake.append("set_target_properties(" + target + ' PROPERTIES PREFIX "lib"'
                     ' RUNTIME_OUTPUT_DIRECTORY "${CMAKE_BINARY_DIR}/components$<0:>"'
                     ' LIBRARY_OUTPUT_DIRECTORY "${CMAKE_BINARY_DIR}/components$<0:>"'
                     ' ARCHIVE_OUTPUT_DIRECTORY "${CMAKE_BINARY_DIR}/components$<0:>")')
        cmake.extend(["if(UNIX)", "target_link_libraries(" + target + " PRIVATE m)", "endif()"])
    cmake += ["add_executable(model_state_runner " + quote(ROOT / "tests/model_state_runner.cpp") + ")",
              "target_include_directories(model_state_runner PRIVATE " +
              " ".join(quote(path) for path in [ROOT / "orpheus_runtime/include", ROOT / "orpheus_abi/include",
                                                ROOT / "third_party"]) + ")",
              "target_link_libraries(model_state_runner PRIVATE " + " ".join(map(quote, libraries)) + " Threads::Threads ${CMAKE_DL_LIBS})",
              "if(WIN32)", "target_link_libraries(model_state_runner PRIVATE ws2_32)", "elseif(UNIX)",
              "target_link_libraries(model_state_runner PRIVATE m)", "endif()",
              'set_target_properties(model_state_runner PROPERTIES RUNTIME_OUTPUT_DIRECTORY "${CMAKE_BINARY_DIR}$<0:>")',
              "if(MSVC)", "target_compile_options(model_state_runner PRIVATE /utf-8)", "endif()"]
    (tmp_path / "CMakeLists.txt").write_text("\n".join(cmake) + "\n", encoding="utf8")
    build = tmp_path / "dynamic-build"
    build_type = next((line.split("=", 1)[1] for line in
                       (ROOT / "build/CMakeCache.txt").read_text(encoding="utf8").splitlines()
                       if line.startswith("CMAKE_BUILD_TYPE:")), "Release")
    configure = ["cmake", "-S", str(tmp_path), "-B", str(build), "-G", "Ninja",
                 "-DCMAKE_BUILD_TYPE=" + build_type]
    for line in (native / "CMakeCache.txt").read_text(encoding="utf8").splitlines():
        if line.startswith(("CMAKE_C_COMPILER:", "CMAKE_CXX_COMPILER:")):
            configure.append("-D" + line.split(":", 1)[0] + "=" + line.split("=", 1)[1])
    for args in (configure, ["cmake", "--build", str(build)]):
        done = run_cmake_with_msvc_env(args, cwd=tmp_path, build_dir=ROOT / "build")
        assert done.returncode == 0, done.stdout + done.stderr
    checked = subprocess.run([build / ("model_state_runner" + EXE_SUFFIX), path, build / "components"],
                             cwd=tmp_path, capture_output=True, text=True, encoding="utf8")
    assert checked.returncode == 0, checked.stdout + checked.stderr
