"""数据 ID（32 位单 ID）与生成代码 ID map / 内存布局测试。

覆盖：
- plan.modules：模块树 DFS 分配稳定 id、模块内叶子槽连续、嵌套模块归属正确；
- 生成产物：orpheus_ids.h（宏唯一、单叶子模块=公司风格命名）、orpheus_id_map.c
  （offsetof 精确偏移）、memory_map.md、ABI 的 CUSTOM/Reserved kind；
- 嵌套子模块生成工程（模块嵌套 arena + id_map）可编译运行。
"""

from __future__ import annotations

import shutil
import uuid
import time
import json
import math
import struct
from dataclasses import replace
from pathlib import Path

import pytest
from editor_client import EditorClient as TestClient

from orpheus_core.compiler import GraphCompiler
from orpheus_core.generator import CodeGenerator
from orpheus_core.link.olink import OLINK_MSG_MAX
from orpheus_core.link import message
from orpheus_core.parameter_catalog import id_kind_of
from orpheus_core.project import Connection, Graph, Node, PortRef, Project, ProjectLoader
from orpheus_core.registry import Registry
from orpheus_core.server.app import create_app
from orpheus_core.server.bridge_process_session import ProcessBridgeSession
from orpheus_core.subgraph import flatten_project

ROOT = Path(__file__).resolve().parents[2]
_CREATED: list[str] = []


def _new_name() -> str:
    name = f"ids_{uuid.uuid4().hex[:8]}"
    _CREATED.append(name)
    return name


@pytest.fixture(autouse=True)
def _cleanup_projects():
    yield
    if _CREATED:
        with TestClient(create_app(ROOT)) as client:
            for name in _CREATED:
                try:
                    client.delete(f"/api/projects/{name}")
                except Exception:
                    pass
    _CREATED.clear()


@pytest.fixture(scope="module")
def registry() -> Registry:
    reg = Registry()
    reg.add_search_path(ROOT / "components")
    reg.scan()
    return reg


@pytest.fixture(scope="module")
def plan(registry: Registry):
    proj = ProjectLoader().load(ROOT / "examples" / "test_fixtures" / "dsp_model_reference.yaml")
    return GraphCompiler(registry).compile(flatten_project(proj))


def test_module_layout_stable_and_contiguous(plan) -> None:
    modules = {m["path"]: m for m in plan.modules}
    assert modules[""]["id"] == 0
    assert modules["front"]["id"] > 0
    # front 的直接叶子不含 front__eq_bank__bq（它在子模块里）
    front_leaves = {l["node"] for l in modules["front"]["leaves"]}
    assert "front__eq_bank__bq" not in front_leaves
    assert "front__trim" in front_leaves
    assert modules["front__eq_bank"]["leaves"][0]["node"] == "front__eq_bank__bq"
    # 模块内叶子槽连续（执行序）
    assert [l["slot"] for l in modules["front"]["leaves"]] == [0, 1, 2]


def test_module_layout_deterministic(registry: Registry, plan) -> None:
    proj = ProjectLoader().load(ROOT / "examples" / "test_fixtures" / "dsp_model_reference.yaml")
    plan2 = GraphCompiler(registry).compile(flatten_project(proj))
    assert [m["path"] for m in plan.modules] == [m["path"] for m in plan2.modules]
    assert [m["id"] for m in plan.modules] == [m["id"] for m in plan2.modules]


def test_waveform_probe_fits_one_bridge_message(registry: Registry) -> None:
    project = ProjectLoader().load(ROOT / "examples" / "test_fixtures" / "probe_waveform_scope.yaml")
    waveform_plan = GraphCompiler(registry).compile(flatten_project(project))
    waveform = next(
        entry for entry in waveform_plan.id_map
        if entry["node"] == "scope" and entry["key"] == "waveform"
    )

    assert waveform["kind"] == "PROBE"
    assert waveform["form"] == "BULK"
    assert waveform["type"] == "float"
    assert waveform["count"] == 1023
    assert 8 + waveform["count"] * 4 <= OLINK_MSG_MAX


def test_spectrum_probe_fits_one_bridge_message(registry: Registry) -> None:
    project = ProjectLoader().load(ROOT / "examples" / "test_fixtures" / "sweep_spectrum.yaml")
    spectrum_plan = GraphCompiler(registry).compile(flatten_project(project))
    spectrum = next(
        entry for entry in spectrum_plan.id_map
        if entry["node"] == "spectrum" and entry["key"] == "spectrum"
    )

    assert spectrum["kind"] == "PROBE"
    assert spectrum["form"] == "BULK"
    assert spectrum["type"] == "float"
    assert spectrum["count"] == 1023
    assert 8 + spectrum["count"] * 4 <= OLINK_MSG_MAX


def test_archived_psd_probe_fits_one_bridge_message(registry: Registry) -> None:
    registry = registry.fork()
    manifest = ROOT / "recycled/component-library-2026-12/components/psd/component.yaml"
    if not manifest.is_file():
        pytest.skip("historical component archive is not part of this distribution")
    registry.add_manifest(manifest)
    project = Project()
    project.graph = Graph(
        nodes={
            "source": Node(
                id="source", component="orpheus.builtin.signal_gen",
                params={"channels": 1, "sample_rate": 48000},
            ),
            "psd": Node(
                id="psd", component="orpheus.builtin.psd",
                params={"channels": 1, "smoothing": 8},
            ),
            "sink": Node(
                id="sink", component="orpheus.builtin.null_sink",
                params={"channels": 1},
            ),
        },
        connections=[
            Connection(PortRef.parse("source:out"), PortRef.parse("psd:in")),
            Connection(PortRef.parse("psd:out"), PortRef.parse("sink:in")),
        ],
    )
    psd_plan = GraphCompiler(registry).compile(project)
    spectrum = next(
        entry for entry in psd_plan.id_map
        if entry["node"] == "psd" and entry["key"] == "spectrum"
    )

    assert spectrum["kind"] == "PROBE"
    assert spectrum["form"] == "BULK"
    assert spectrum["type"] == "float"
    assert spectrum["count"] == 1023
    assert 8 + spectrum["count"] * 4 <= OLINK_MSG_MAX


def test_sweep_record_probe_fits_one_bridge_message(registry: Registry) -> None:
    project = ProjectLoader().load(ROOT / "examples" / "test_fixtures" / "sweep_spectrum.yaml")
    sweep_plan = GraphCompiler(registry).compile(flatten_project(project))
    sweep = next(
        entry for entry in sweep_plan.id_map
        if entry["node"] == "rec" and entry["key"] == "sweep"
    )

    assert sweep["kind"] == "PROBE"
    assert sweep["form"] == "BULK"
    assert sweep["type"] == "float"
    assert sweep["count"] == 512
    assert 8 + sweep["count"] * 4 <= OLINK_MSG_MAX


def test_builtin_probes_fit_bridge_core_profile(registry: Registry) -> None:
    safe_string_probes = {
        ("orpheus.builtin.adaptive_fir", "detail"),       # <= 512 bytes
        ("orpheus.builtin.coherence_matrix", "coherence"),  # <= 100 values
        ("orpheus.builtin.coherence_matrix", "history"),   # 64 values
        ("orpheus.builtin.interp_lut", "history"),        # 64 values
        ("orpheus.builtin.noise_detector", "detail"),     # <= 1024 bytes
        ("orpheus.builtin.noise_detector_ab", "detail"),  # <= 1024 bytes
        ("orpheus.builtin.noise_detector_nlms", "detail"),  # <= 1024 bytes
    }
    actual_string_probes: set[tuple[str, str]] = set()

    for component in registry.list_components():
        for parameter in component.manifest.get("parameters", []):
            if id_kind_of(parameter) != "PROBE":
                continue
            count = int(parameter.get("count", 1) or 1)
            if (component.id, parameter["id"]) == ("orpheus.builtin.probe_bulk", "values"):
                # 该观测数组使用只读分片协议，下方容量审计同时检查其运行槽。
                assert count == 1024 and parameter.get("access") == "read"
                assert any(s["id"] == "values" and s["count"] == count
                           for s in component.manifest.get("bulk_slots", []))
                continue
            if parameter.get("type") == "string":
                actual_string_probes.add((component.id, parameter["id"]))
            else:
                assert 8 + count * 4 <= OLINK_MSG_MAX, (
                    f"{component.id}.{parameter['id']} 超过 Bridge Core Profile 单帧上限"
                )

    assert actual_string_probes == safe_string_probes


def test_oversized_bulk_slots_require_bridge_fragmentation(registry: Registry) -> None:
    oversized = {
        (component.id, slot["id"], int(slot["count"]))
        for component in registry.list_components()
        for slot in component.manifest.get("bulk_slots", [])
        if 8 + int(slot["count"]) * 4 > OLINK_MSG_MAX
    }

    assert oversized == {
        ("orpheus.builtin.host_audio", "samples", 8192),
        ("orpheus.builtin.host_tone", "samples", 8192),
        ("orpheus.builtin.probe_bulk", "values", 1024),
        ("orpheus.builtin.buffer_source", "samples", 8192),
        ("orpheus.builtin.embed_in", "samples", 65536),
        ("orpheus.builtin.embed_out", "samples", 65536),
        ("orpheus.builtin.sport_tdm_in", "samples", 65536),
        ("orpheus.builtin.sport_tdm_out", "samples", 65536),
        ("orpheus.builtin.bulk_relay", "values_storage", 2048),
        ("orpheus.builtin.window", "coefficients", 4096),
        ("orpheus.builtin.fir_bank", "coefs", 4096),
        ("orpheus.builtin.fir_bank", "coefs_banked", 32768),
        ("orpheus.builtin.fir_bank", "coefs_per_channel", 32768),
        ("orpheus.builtin.iir", "coefs_per_channel", 2112),
        ("orpheus.builtin.iir_bank", "coefs_per_channel", 5120),
        ("orpheus.builtin.matrix_mul", "matrix", 1024),
    }, "新增超限 BULK 槽须更新容量审计，并由 Bridge 分片事务传输"


@pytest.mark.skipif(
    not (ROOT / "build" / "orpheus_runtime.exe").exists()
    or not (ROOT / "build" / "components").exists(),
    reason="runtime and components not built",
)
def test_dynamic_bridge_polls_waveform_array(
    tmp_path: Path, registry: Registry,
) -> None:
    project = ProjectLoader().load(ROOT / "examples" / "test_fixtures" / "probe_waveform_scope.yaml")
    waveform_plan = GraphCompiler(registry).compile(flatten_project(project))
    plan_path = tmp_path / "waveform.plan.json"
    plan_path.write_text(
        json.dumps(waveform_plan.__dict__, ensure_ascii=False), encoding="utf-8"
    )
    (tmp_path / "outputs").mkdir()

    session = ProcessBridgeSession(
        [
            str(ROOT / "build" / "orpheus_runtime.exe"),
            str(plan_path),
            str(ROOT / "build" / "components"),
            "--bridge-stdio",
            "--pace",
        ],
        tmp_path,
        waveform_plan.id_map,
        expected_id_map_hash=waveform_plan.bridge_identity["id_map_hash"],
        expected_graph_hash=waveform_plan.bridge_identity["graph_hash"],
        log_path=tmp_path / "waveform-bridge.log",
        probe_interval=0.0,
    )
    try:
        waveform_id = next(e["id"] for e in waveform_plan.id_map
                           if e["node"] == "scope" and e["key"] == "waveform")
        calls = []
        original_call = session.call

        def traced(route, *args, **kwargs):
            if route == waveform_id:
                calls.append(kwargs.get("flags", 0))
            return original_call(route, *args, **kwargs)

        session.call = traced
        assert session.capabilities.bulk_fragment
        # Fill more than one history window before inspecting the real signal.
        time.sleep(0.1)
        assert session.poll_observations() == 1
        waveform = session.snapshot()["probes"]["scope"]["waveform"]
        assert len(waveform) == 1023
        assert all(isinstance(sample, float) for sample in waveform)
        assert calls and all(flag == message.FLAG_FRAGMENT for flag in calls)
        # Any displaced ring seam or torn snapshot breaks a sine recurrence.
        c = 2 * math.cos(2 * math.pi * 440 / 48000)
        assert max(abs(waveform[i+2] - c*waveform[i+1] + waveform[i])
                   for i in range(len(waveform)-2)) < 3e-5
        assert max(abs(v) for v in waveform) > 0.45

        # A peer without the fragment capability retains one-frame compatibility.
        negotiated = session.capabilities
        session.capabilities = replace(negotiated, bulk_fragment=False)
        calls.clear()
        assert session.poll_observations() == 1
        assert calls == [0]
        session.capabilities = negotiated

        # Quiesced/offline small probe reads must not request another task boundary.
        session.call(message.ROUTE_EXECUTION, struct.pack("<I", 1))
        deadline = time.monotonic() + 1
        while session.execution_state() != 3 and time.monotonic() < deadline:
            time.sleep(0.005)
        assert session.execution_state() == 3
        calls.clear()
        assert session.poll_observations() == 1
        final = session.snapshot()["probes"]["scope"]["waveform"]
        assert calls == [0]
        assert session.poll_observations(live_bulk=False) == 1
        assert session.snapshot()["probes"]["scope"]["waveform"] == final
    finally:
        session.stop()


@pytest.mark.skipif(
    not (ROOT / "build" / "orpheus_runtime.exe").exists()
    or not (ROOT / "build" / "components").exists(),
    reason="runtime and components not built",
)
def test_completed_offline_waveform_poll_does_not_wait_for_another_block(tmp_path: Path, registry: Registry) -> None:
    project = ProjectLoader().load(ROOT / "examples" / "test_fixtures" / "probe_waveform_scope.yaml")
    plan = GraphCompiler(registry).compile(flatten_project(project))
    plan.duration_frames = 4096
    path = tmp_path / "offline.plan.json"
    path.write_text(json.dumps(plan.__dict__, ensure_ascii=False), encoding="utf-8")
    (tmp_path / "outputs").mkdir()
    session = ProcessBridgeSession(
        [str(ROOT / "build" / "orpheus_runtime.exe"), str(path),
         str(ROOT / "build" / "components"), "--bridge-stdio"],
        tmp_path, plan.id_map, expected_id_map_hash=plan.bridge_identity["id_map_hash"],
        expected_graph_hash=plan.bridge_identity["graph_hash"], log_path=tmp_path / "offline.log",
        probe_interval=0,
    )
    try:
        deadline = time.monotonic() + 3
        while session.execution_state() == 0 and time.monotonic() < deadline:
            time.sleep(.01)
        assert session.execution_state() == 1
        calls = []
        original_call = session.call
        waveform_id = next(e["id"] for e in plan.id_map
                           if e["node"] == "scope" and e["key"] == "waveform")
        def traced(route, *args, **kwargs):
            if route == waveform_id:
                calls.append(kwargs.get("flags", 0))
            return original_call(route, *args, **kwargs)
        session.call = traced
        assert session.poll_observations(live_bulk=False) == 1
        assert calls == [0]
        waveform = session.snapshot()["probes"]["scope"]["waveform"]
        c = 2 * math.cos(2 * math.pi * 440 / 48000)
        assert len(waveform) == 1023 and max(abs(v) for v in waveform) > .45
        assert max(abs(waveform[i+2] - c*waveform[i+1] + waveform[i])
                   for i in range(len(waveform)-2)) < 3e-5
    finally:
        session.stop()


@pytest.mark.skipif(
    not (ROOT / "build" / "orpheus_runtime.exe").exists()
    or not (ROOT / "build" / "components").exists(),
    reason="runtime and components not built",
)
def test_dynamic_bridge_reads_spectrum_array(
    tmp_path: Path, registry: Registry,
) -> None:
    project = ProjectLoader().load(ROOT / "examples" / "test_fixtures" / "sweep_spectrum.yaml")
    spectrum_plan = GraphCompiler(registry).compile(flatten_project(project))
    plan_path = tmp_path / "spectrum.plan.json"
    plan_path.write_text(
        json.dumps(spectrum_plan.__dict__, ensure_ascii=False), encoding="utf-8"
    )
    (tmp_path / "outputs").mkdir()
    spectrum_id = next(
        entry["id"] for entry in spectrum_plan.id_map
        if entry["node"] == "spectrum" and entry["key"] == "spectrum"
    )

    session = ProcessBridgeSession(
        [
            str(ROOT / "build" / "orpheus_runtime.exe"),
            str(plan_path),
            str(ROOT / "build" / "components"),
            "--bridge-stdio",
            "--pace",
        ],
        tmp_path,
        spectrum_plan.id_map,
        expected_id_map_hash=spectrum_plan.bridge_identity["id_map_hash"],
        expected_graph_hash=spectrum_plan.bridge_identity["graph_hash"],
        log_path=tmp_path / "spectrum-bridge.log",
        probe_interval=0.0,
    )
    try:
        spectrum = session.read_bulk(data_id=spectrum_id)
        assert len(spectrum) == 1023
        assert all(isinstance(magnitude, float) for magnitude in spectrum)
        calls = []
        original_call = session.call
        def traced(route, *args, **kwargs):
            if route == spectrum_id:
                calls.append(kwargs.get("flags", 0))
            return original_call(route, *args, **kwargs)
        session.call = traced
        time.sleep(0.1)
        assert session.poll_observations() >= 1
        observed = session.snapshot()["probes"]["spectrum"]["spectrum"]
        assert len(observed) == 1023 and all(math.isfinite(v) and v >= 0 for v in observed)
        assert calls and all(flag == message.FLAG_FRAGMENT for flag in calls)
    finally:
        session.stop()


def test_generated_ids_macros_and_map(tmp_path: Path, registry: Registry, plan) -> None:
    out = tmp_path / "gen"
    CodeGenerator(registry, ROOT).generate(plan, out)

    ids = (out / "include" / "orpheus_ids.h").read_text(encoding="utf-8")
    assert "ORPHEUS_MODULE_Front" in ids
    assert "ORPHEUS_TUNE_FrontEqBankFc0" in ids  # 单叶子模块 = 公司风格 模块+参数
    assert "ORPHEUS_CHAR_COUNT_FrontEqBankFc0" in ids
    # bulk 数据是「用途=TUNE + 形式=bulk」（ORPHEUS_BULK_* 不再是用途宏）
    assert "ORPHEUS_TUNE_FrontEqBankBq0Coefs" in ids
    assert "ORPHEUS_BULK_FrontEqBankBq0Coefs" not in ids
    # RTC = 实时可调参数（smoothed）；TUNE = restart/配置参数
    assert "ORPHEUS_RTC_FrontTrimGainDb" in ids   # gain_db smoothed → RTC
    assert "ORPHEUS_RTC_FrontMuteMute" in ids     # mute smoothed → RTC
    assert "ORPHEUS_TUNE_FrontTrimChannels" in ids  # channels restart → TUNE
    # 多叶子模块带叶子名，避免顶层同名参数冲突
    assert "ORPHEUS_TUNE_WavInChannels" in ids
    assert "ORPHEUS_TUNE_OutMonChannels" in ids
    names = [
        l.split()[1]
        for l in ids.splitlines()
        if l.startswith("#define ORPHEUS_") and "CHAR_COUNT" not in l
    ]
    assert len(names) == len(set(names)), "宏名重复"

    abi = (ROOT / "orpheus_abi" / "include" / "orpheus_abi.h").read_text(encoding="utf-8")
    assert "ORPHEUS_ID_RTC" in abi
    assert "ORPHEUS_ID_CUSTOM" in abi
    assert "ORPHEUS_ID_RESERVED_7" in abi
    assert "ORPHEUS_ID_MAKE" in abi
    assert "ORPHEUS_FORM_BULK" in abi and "ORPHEUS_FORM_MODULE" in abi

    idc = (out / "src" / "orpheus_id_map.c").read_text(encoding="utf-8")
    assert "offsetof(OrpheusArena, front.eq_bank.bq)" in idc
    assert "ORPHEUS_MODULE_Front" in idc
    assert "sizeof(OrpheusMod_Front)" in idc
    assert "ORPHEUS_FORM_MODULE" in idc
    assert "ORPHEUS_FORM_BULK" in idc

    md = (out / "memory_map.md").read_text(encoding="utf-8")
    assert "ORPHEUS_TUNE_FrontEqBankFc0" in md
    assert "sizeof(OrpheusMod_Front)" in md
    assert "0x1004FFFF" in md  # 模块包 = TUNE(0x1)<<28 | 4<<16 | 槽 0xFFFF
    assert "形式=模块包" in md


@pytest.mark.skipif(
    not (ROOT / "build" / "orpheus_runtime.exe").exists()
    or not (ROOT / "build" / "components").exists(),
    reason="runtime and components not built",
)
def test_generated_nested_arena_runs() -> None:
    """嵌套子模块生成工程：模块嵌套 arena + id_map 编译运行，输出 wav。"""
    name = _new_name()
    with TestClient(create_app(ROOT)) as client:
        resp = client.post(
            "/api/projects", json={"name": name, "from_example": "test_fixtures/dsp_model_reference"}
        )
        assert resp.status_code == 201, resp.text
        shutil.copy2(ROOT / "examples" / "test_input.wav", ROOT / "workspace" / name / "test_input.wav")
        run = client.post(f"/api/projects/{name}/run_generated")
        assert run.status_code == 200, run.text
        result = run.json()
        assert result["status"] == "ok", result["stderr"]
        assert result["outputs"] == ["outputs/model_out.wav"]
        gen = ROOT / "workspace" / name / "generated"
        assert (gen / "include" / "orpheus_ids.h").exists()
        assert (gen / "src" / "orpheus_id_map.c").exists()
        assert (gen / "memory_map.md").exists()


@pytest.mark.skipif(not (ROOT / "build/orpheus_runtime.exe").exists(), reason="需构建动态宿主")
def test_fragmented_probe_bulk(tmp_path, registry):
    graph = Graph(nodes={
        "root": Node("root", "orpheus.builtin.task_source", params={"period_frames": 128}),
        "array": Node("array", "orpheus.builtin.bulk_constant",
                      params={"elements": 1024, "values": ",".join(map(str, range(1024)))}),
        "probe": Node("probe", "orpheus.builtin.probe_bulk", params={"elements": 1024}),
    }, connections=[
        Connection(PortRef("root", "out"), PortRef("array", "tick")),
        Connection(PortRef("array", "out"), PortRef("probe", "in")),
    ])
    plan = GraphCompiler(registry).compile(Project(graph=graph, flow_mode="task_sequence"))
    path = tmp_path / "probe.json"
    path.write_text(json.dumps(vars(plan)), encoding="utf8")
    session = ProcessBridgeSession(
        [str(ROOT / "build/orpheus_runtime.exe"), str(path), str(ROOT / "build/components"),
         "--bridge-stdio", "--pace"], tmp_path, plan.id_map,
        expected_id_map_hash=plan.bridge_identity["id_map_hash"],
        expected_graph_hash=plan.bridge_identity["graph_hash"],
        log_path=tmp_path / "fragment.log", probe_interval=0.0)
    try:
        assert session.capabilities.bulk_fragment
        deadline = time.monotonic() + 3
        while True:
            values = session.read_bulk("probe", "values")
            if values[-1] or time.monotonic() >= deadline:
                break
            time.sleep(0.01)
        assert values == list(range(1024))
    finally:
        session.stop()
