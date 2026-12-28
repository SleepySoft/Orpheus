"""产品资源接口与旧执行槽共存，实际构建独立模型验证访问。"""
import json
import shutil
from pathlib import Path
import subprocess
from types import SimpleNamespace

import pytest

from orpheus_core.builder import run_cmake_with_msvc_env
from orpheus_core.compiler import CompileError, GraphCompiler
from orpheus_core.subgraph import flatten_project
from orpheus_core.model_export import export_model
from orpheus_core.model_resources import build_resources
from orpheus_core.model_ports import isolated_model
from orpheus_core.project import ProjectLoader
from orpheus_core.registry import Registry
from test_generated_double_bank import _build

ROOT = Path(__file__).resolve().parents[2]


def test_resource_address_windows():
    manifest = dict(parameters=[], state_type="ExampleState")
    registry = {"example": SimpleNamespace(manifest=manifest)}
    plan = SimpleNamespace(modules=[dict(id=16, leaves=[dict(node="x")])],
                           node_configs={"x": dict(component="example")}, id_map=[])

    def layout(counts, **options):
        manifest["parameters"] = [dict(id=str(i), tune=True) for i in range(len(counts))]
        plan.id_map = [dict(node="x", key=str(i), name=str(i), type="float", count=n,
                            form="BULK", kind="TUNE") for i, n in enumerate(counts)]
        return build_resources(plan, registry, options)

    counts = [1, 225120 // 4, 1]
    result = layout(counts, resource_memory=False)
    assert [e["id"] for e in result["entries"]] == [0x10100000, 0x10100004, 0x10100164]
    assert [b["offset"] for b in result["bases"]] == [0, 225024]
    assert result["entries"] == layout(counts)["entries"][:-1]
    assert len(layout([64] * 256)["bases"]) == 256
    with pytest.raises(CompileError, match="超过 256"):
        layout([64] * 257)
    with pytest.raises(CompileError, match="分组"):
        layout(counts, resource_groups={"x": 256})
    with pytest.raises(CompileError, match="名称重复"):
        layout(counts, resource_probes=[dict(node="x", id="tap", key="0")] * 2)


@pytest.fixture(scope="module")
def loader():
    registry = Registry([ROOT / "components"])
    registry.scan()
    return ProjectLoader(registry)


@pytest.mark.parametrize("example,node,key", [
    ("01_music_player", "model__tone__bass", "gain_db"),
    ("02_system_equalizer", "model__equalizer__eq", "coefs"),
])
def test_generated_resources(loader, tmp_path, example, node, key):
    p = loader.load(ROOT / "examples" / example / "project.yaml")
    model = p.extra["models"][0]
    p.double_bank = "on"  # 兼容开关也不能为 TUNE 创建影子。
    opts = {"resource_groups": {node: 123}}
    p.extra["model_resources"] = {model: opts}
    original = isolated_model(p, model)[0].resources
    opts["resource_probes"] = [
        dict(id="samples", node=node, port="out", blocks=2),
        dict(id="first", node=node, offset=0, size=4),
        dict(id="channels", node=node, key="channels"),
        dict(id="live", node=node, key=key),
    ]
    dest = tmp_path / "gen"
    plan = export_model(p, model, dest, ROOT)
    layout = json.loads((dest / "model_resources.json").read_text("utf8"))
    assert layout == plan.resources
    assert original["entries"] == [e for e in layout["entries"] if e["kind"] != "PROBE"]
    assert len({e["id"] for e in layout["entries"]}) == len(layout["entries"])
    by_key = {(e["kind"], e["key"]): e for e in layout["entries"] if e["node"] == node}
    tune = by_key["TUNE", key]
    assert tune["group"] == 123
    assert not next(x for x in plan.id_map if x["node"] == node and x["key"] == key)["double_bank"]
    for e in layout["entries"]:
        if e["kind"] == "TUNE":
            base = next(b for b in layout["bases"] if b["group"] == e["group"]
                        and b["index"] == (e["id"] >> 8) & 255)
            assert base["node"] == e["node"] and base["offset"] + (e["id"] & 255) == e["offset"]
    defines = "\n".join(f'#define {name} {by_key[k, v]["symbol"]}' for name, k, v in [
        ("LIVE", "PROBE", "live"), ("PARAM", "TUNE", key), ("CHANNELS", "EXPORT", "channels"),
        ("AUDIO", "PROBE", "samples"), ("REGION", "MEMORY", ""),
        ("FIRST", "PROBE", "first"), ("NUM", "PROBE", "channels")])
    defines += f'\n#define NODE "{node}"\n#define KEY "{key}"'
    offset = tune["size"] - 4
    host = (ROOT / "orpheus_core/tests/fixtures/resource_host.c").read_text("utf8")
    (dest / "src/main.c").write_text(defines + f"\n#define OFFSET {offset}\n" + host, encoding="utf8")
    app = _build(dest, tmp_path).with_name("orpheus_generated_app.exe")
    subprocess.run([app], cwd=tmp_path, check=True)


def test_channel_gain_requires_active_mode(loader):
    from orpheus_core.parameter_catalog import component_data_points

    p = loader.load(ROOT / "examples/01_music_player/project.yaml")
    manifest = p.registry.get("orpheus.builtin.gain").manifest
    for mode in range(3):
        slots = component_data_points(manifest, {"gain_mode": mode})
        assert any(p["id"] == "gains" and p.get("tune") for p in slots) == (mode == 2)


def test_missing_markers_and_invalid_probes(loader, monkeypatch, tmp_path):
    p = loader.load(ROOT / "examples/01_music_player/project.yaml")
    model = p.extra["models"][0]
    bass = p.registry.get("orpheus.builtin.bass").manifest
    for item in bass["parameters"]:
        monkeypatch.delitem(item, "tune", raising=False)
        monkeypatch.delitem(item, "export", raising=False)
    plan = export_model(p, model, tmp_path / "model", ROOT)
    assert "model__tone__bass" in plan.node_configs
    assert not any(e["kind"] != "MEMORY" and e["node"] == "model__tone__bass"
                   for e in plan.resources["entries"])
    p.extra["model_resources"] = {model: {"resource_probes": [
        {"node": "model__tone__bass", "id": "x", "key": "gain_db"}]}}
    with pytest.raises(CompileError, match="可读导出"):
        isolated_model(p, model)


def test_dynamic_resources(loader, tmp_path):
    lib = ROOT / "build/orpheus_runtime/orpheus_runtime_lib.lib"
    if not lib.is_file():
        pytest.skip("需先构建 MSVC Runtime")
    project = loader.load(ROOT / "examples/01_music_player/project.yaml")
    project.extra["active_environment"] = "文件回归"
    plan = GraphCompiler(project.registry).compile(flatten_project(project, project.registry))
    node = next(n for n, cfg in plan.node_configs.items() if cfg["component"] == "orpheus.builtin.limiter")
    project.extra["resource_probes"] = [dict(id="audio", node=node, port="out")]
    plan = GraphCompiler(project.registry).compile(flatten_project(project, project.registry))
    (tmp_path / "outputs").mkdir()
    shutil.copytree(ROOT / "examples/01_music_player/assets", tmp_path / "assets")
    path = tmp_path / "runtime.json"
    path.write_text(json.dumps(vars(plan), ensure_ascii=False), encoding="utf8")
    check = run_cmake_with_msvc_env([
        "cl.exe", "/utf-8", "/MD", "/std:c++17", "/EHsc", "/nologo",
        "/I" + str(ROOT / "orpheus_runtime/include"), "/I" + str(ROOT / "orpheus_abi/include"),
        str(ROOT / "orpheus_core/tests/fixtures/resource_runtime.cpp"), "/link", str(lib),
        str(ROOT / "build/orpheus_abi/orpheus_bridge_endpoint.lib"), "ws2_32.lib"
    ], tmp_path, ROOT / "build")
    assert check.returncode == 0, check.stdout + check.stderr
    subprocess.run([tmp_path / "resource_runtime.exe", path, ROOT / "build/components"],
                   cwd=tmp_path, check=True)


@pytest.mark.skipif(not (ROOT / "build/orpheus_runtime.exe").exists(), reason="需构建 Runtime")
def test_resource_bridge_both_backends(loader, tmp_path):
    from orpheus_core.generator import CodeGenerator
    from orpheus_core.server.bridge_process_session import ProcessBridgeSession
    from orpheus_core.link import message
    import struct
    import time

    p = loader.load(ROOT / "examples/test_fixtures/probe_waveform_scope.yaml")
    p.extra["resource_probes"] = [dict(id="audio", node="scope", port="out")]
    plan = GraphCompiler(p.registry).compile(flatten_project(p, p.registry))
    plan.duration_frames = 48000
    layout = plan.resources
    fingerprint = layout["fingerprint"]
    sig = next(e["id"] for e in layout["entries"] if e["key"] == "amplitude")
    waveform = next(e for e in layout["entries"] if e["key"] == "waveform")
    memory = next(e["id"] for e in layout["entries"] if e["kind"] == "MEMORY")
    path = tmp_path / "plan.json"
    path.write_text(json.dumps(vars(plan)), encoding="utf8")
    (tmp_path / "outputs").mkdir()
    dest = tmp_path / "gen"
    CodeGenerator(p.registry, ROOT).generate(plan, dest)
    exe = _build(dest, tmp_path)
    for name, command in [
        ("dynamic", [str(ROOT / "build/orpheus_runtime.exe"), str(path),
                     str(ROOT / "build/components"), "--bridge-stdio", "--pace"]),
        ("generated", [str(exe), "0", "--bridge-stdio"]),
    ]:
        session = ProcessBridgeSession(
            command, tmp_path, plan.id_map,
            expected_graph_hash=plan.bridge_identity["graph_hash"],
            expected_id_map_hash=plan.bridge_identity["id_map_hash"],
            log_path=tmp_path / (name + ".log"), probe_interval=0)
        try:
            assert session.hello["capabilities"] & message.CAP_RESOURCES
            session.call(message.ROUTE_EXECUTION, struct.pack("<I", 1))
            deadline = time.monotonic() + 3
            while session.execution_state() not in (1, 3):
                assert time.monotonic() < deadline
                time.sleep(0.01)
            assert session.read_resource(fingerprint, sig, 0, 4) == struct.pack("<f", 0.5)
            with pytest.raises(RuntimeError):
                session.write_resource("0" * 64, sig, 0, struct.pack("<f", 0.4))
            with pytest.raises(ValueError):
                session.read_resource(fingerprint, memory, 0, 4)
            last = waveform["size"] - 4
            pair = session.read_resource(fingerprint, waveform["id"], last - 4, 8)
            assert session.read_resource(fingerprint, waveform["id"], last, 4) == pair[4:]
            with pytest.raises(RuntimeError):
                session.read_resource(fingerprint, waveform["id"], last + 1, 4)
            session.write_resource(fingerprint, sig, 0, struct.pack("<f", 0.25))
            assert session.read_resource(fingerprint, sig, 0, 4) == struct.pack("<f", 0.25)
        finally:
            session.stop()
