"""端到端验证：真实调试宿主、FastAPI 和有历史的延迟线，不打开物理音频设备。"""

import importlib
import json
import os
import shutil
import sys
import time
from pathlib import Path

import pytest

from editor_client import EditorClient
from orpheus_core.builder import ComponentBuilder
from orpheus_core.server.app import create_app

ROOT = Path(__file__).resolve().parents[2]
NODES = ("device_in", "delay_line", "device_out")

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="首版设备调试支持 Windows")


def _fixture(tmp_path, components=NODES):
    given = os.environ.get("ORPHEUS_DEBUG_BUILD_DIR")
    build = Path(given) if given else ROOT / "build"
    host = build / "orpheus_debug_host.exe"
    if not given and not host.is_file():
        pytest.skip("先构建 orpheus_debug_host，或设置 ORPHEUS_DEBUG_BUILD_DIR")
    assert host.is_file(), host
    root = tmp_path / "or"
    libs = root / "build" / "components"
    libs.mkdir(parents=True)
    shutil.copy2(host, root / "build")
    for component in components:
        name = f"liborpheus_builtin_{component}.dll"
        assert (build / "components" / name).is_file(), name
        shutil.copy2(build / "components" / name, libs)
        library = Path("components", "orpheus", "builtin", component)
        shutil.copytree(ROOT / library, root / library)
    project = root / "workspace" / "debug_fixture" / "project.yaml"
    project.parent.mkdir(parents=True)
    # JSON 是 YAML 的子集。使用独立目录，既不覆盖开发者的 plan，也不读取其它项目。
    graph = {
        "version": "0.1.0",
        "flow_mode": "task_sequence",
        "sample_rate": 48000,
        "block_size": 32,
        "graph": {
            "nodes": [
                {"id": "source", "component": "orpheus.builtin.device_in",
                 "params": {"channels": 1, "sample_rate": 48000}},
                {"id": "delay", "component": "orpheus.builtin.delay_line",
                 "params": {"channels": 1, "max_delay_samples": 128, "delay_samples": 17}},
                {"id": "sink", "component": "orpheus.builtin.device_out",
                 "params": {"channels": 1, "sample_rate": 48000}},
            ],
            "connections": [
                {"from": "source:out", "to": "delay:in"},
                {"from": "delay:out", "to": "sink:in"},
            ],
        },
    }
    project.write_text(json.dumps(graph, ensure_ascii=False), encoding="utf-8")
    return root, project


def _body(resp):
    assert resp.is_success, f"{resp.status_code}: {resp.text}"
    data = resp.json()
    assert data.get("ok", True), data
    return data


def _until(client, url, predicate, timeout=6):
    deadline = time.monotonic() + timeout
    while True:
        state = _body(client.get(url, params={"limit": 64}))
        if predicate(state):
            return state
        assert time.monotonic() < deadline, f"调试状态未到达: {state}"
        time.sleep(0.02)


def _input_at(frame):
    return ((frame % 1024) - 512) / 1024


def test_output_recording_keeps_aligned_tracks_across_continuous_run(tmp_path, monkeypatch):
    root, project = _fixture(tmp_path, ("signal_gen", "delay_line", "null_sink"))
    graph = json.loads(project.read_text(encoding="utf-8"))
    source, _, sink = graph["graph"]["nodes"]
    source.update(component="orpheus.builtin.signal_gen",
                  params={"channels": 1, "frequency": 750, "duration_s": 0.05})
    sink.update(component="orpheus.builtin.null_sink", params={"channels": 1})
    project.write_text(json.dumps(graph), encoding="utf-8")
    app_module = importlib.import_module("orpheus_core.server.app")
    monkeypatch.setattr(ComponentBuilder, "build_runtime_target", lambda _self, _target, output, **_: output)
    monkeypatch.setattr(app_module, "component_status", lambda *_: {"build": {"current": True}})
    url = "/api/projects/debug_fixture/debug"
    with EditorClient(create_app(root), client=("127.0.0.1", 50042)) as client:
        ready = _body(client.post(url + "/open", json={"source": "graph", "waveforms_only": True}))
        assert ready["capabilities"]["recording"]

        def send(op, **fields):
            return _body(client.post(url + "/command", json={
                "op": op, "session_id": ready["session_id"], "run_id": ready["run_id"], **fields,
            }))

        send("record_add", node="source", port="out")
        send("record_add", node="delay", port="out")
        send("start")
        first = _until(client, url + "/status", lambda s: s["paused"] and s["current"]["kind"] == "TICK_BEGIN")
        send("continue", pause_id=first["pause_id"])
        last = _until(client, url + "/status", lambda s: s.get("terminal"))
        data = last["recording"]
        assert data["count"] == 150
        page1 = send("record_read", recording_id=data["id"], offset=0)["recording_page"]["blocks"]
        assert len(page1) == 128
        page2 = send("record_read", recording_id=data["id"], offset=len(page1))["recording_page"]["blocks"]
        tracks = [[b for b in page1 + page2 if b["track"] == track] for track in (0, 1)]
        for blocks in tracks:
            assert [b["frame"] for b in blocks] == list(range(0, 2400, 32))
            assert {(b["channels"], b["frames"], b["rate"]) for b in blocks} == {(1, 32, 48000)}
        pcm_in, pcm_out = [[sample for b in blocks for sample in b["samples"]] for blocks in tracks]
        assert pcm_out == [0] * 17 + pcm_in[:-17]
        assert send("record_finish")["recording"]["count"] == 150
        cleared = send("record_clear")["recording"]
        assert cleared["id"] != data["id"] and not cleared["tracks"] and not cleared["count"]
        _body(client.post(url + "/close", json={"session_id": ready["session_id"]}))


@pytest.mark.parametrize("with_slots", [True, False])
def test_basic_components_read_graph_slots_without_an_injection_node(tmp_path, monkeypatch, with_slots):
    from yaml import safe_load

    root, project = _fixture(tmp_path, ("signal_gen", "gain", "linear_gain", "mute", "null_sink"))
    doc = safe_load((Path(__file__).with_name("fixtures") / "15_parameter_slots_debug.yaml").read_text(encoding="utf-8"))
    if not with_slots:
        del doc["graph_parameter_slots"]
        doc["graph"]["nodes"][1]["params"].update(gain_mode=1, gain_linear=0.25)
        doc["graph"]["nodes"][2]["params"]["gain"] = 0.75
        doc["graph"]["nodes"][3]["params"]["mute"] = 1.0
    project.write_text(json.dumps(doc), encoding="utf-8")
    app_module = importlib.import_module("orpheus_core.server.app")
    monkeypatch.setattr(ComponentBuilder, "build_runtime_target", lambda _self, _target, output, **_: output)
    monkeypatch.setattr(app_module, "component_status", lambda *_: {"build": {"current": True}})
    url = "/api/projects/debug_fixture/debug"
    with EditorClient(create_app(root), client=("127.0.0.1", 50042)) as client:
        ready = _body(client.post(url + "/open", json={"source": "graph", "waveforms_only": True}))
        assert [node["id"] for node in ready["nodes"]] == ["sine", "gain", "linear", "mute", "sink"]

        def send(op, at=None, **extra):
            return _body(client.post(url + "/command", json={
                "op": op, "session_id": ready["session_id"],
                **({"run_id": at["run_id"], "pause_id": at["pause_id"]} if at else {}),
                **extra,
            }))

        def stop(node, kind):
            return _until(client, url + "/status", lambda s: s["paused"]
                          and (s["current"]["node"], s["current"]["kind"]) == (node, kind))

        send("start")
        previous = stop("", "TICK_BEGIN")
        measured = []
        for node in ("sine", "gain", "linear"):
            if node == "linear" and not with_slots:
                send("next_audio", previous, phases=["ENTER"])
                entered = stop(node, "ENTER")
                slot = next(slot for slot in entered["graph_parameters"] if slot["node"] == node)
                assert slot["initial"] == 0.75 and not slot["version"] and "bound_value" not in slot
                previous = send("set_graph_parameter", entered, node=node, port="gain_slot", value=0.5)
            send("next_audio", previous, phases=["PUBLISH"])
            previous = stop(node, "PUBLISH")
            measured.append(previous["current"]["samples"][16])
        assert measured[0] == pytest.approx(0.5)
        if with_slots:
            assert measured[1:] == pytest.approx([0.5 * 10 ** (-6 / 20), 0.25 * 10 ** (-6 / 20)])
            send("next_audio", previous, phases=["BEFORE_BIND"])
            before = stop("mute", "BEFORE_BIND")
            previous = send("set_graph_parameter", before, node="mute", port="mute_slot", value=True)
            assert previous["pause_id"] == before["pause_id"]
        else:
            assert measured[1:] == pytest.approx([0.125, 0.09375])
        send("next_audio", previous, phases=["PUBLISH"])
        silent = stop("mute", "PUBLISH")
        assert silent["current"]["samples"] == [0] * 32
        if not with_slots:
            send("breakpoint", node="linear", phases=["PUBLISH"])
            send("continue", silent)
            output = _until(client, url + "/status", lambda s: s["paused"]
                            and s["current"]["node"] == "linear" and s["current"]["tick"] == 1)
            assert output["current"]["samples"][16] == pytest.approx(-0.0625)
        _body(client.post(url + "/close", json={"session_id": ready["session_id"]}))


def test_graph_parameter_is_bound_before_enter_and_not_rebound_on_continue(tmp_path, monkeypatch):
    root, project = _fixture(tmp_path, ("signal_gen", "slot_gain", "null_sink"))
    shutil.copyfile(Path(__file__).with_name("fixtures") / "graph_parameter_slots.yaml", project)
    original = project.read_bytes()
    app_module = importlib.import_module("orpheus_core.server.app")
    monkeypatch.setattr(ComponentBuilder, "build_runtime_target", lambda _self, _target, output, **_: output)
    monkeypatch.setattr(app_module, "component_status", lambda *_: {"build": {"current": True}})
    url = "/api/projects/debug_fixture/debug"
    with EditorClient(create_app(root), client=("127.0.0.1", 50042)) as client:
        ready = _body(client.post(url + "/open", json={"source": "graph", "waveforms_only": True}))

        def send(op, at=None, **extra):
            return client.post(url + "/command", json={
                "op": op, "session_id": ready["session_id"],
                **({"run_id": at["run_id"], "pause_id": at["pause_id"]} if at else {}),
                **extra,
            })

        def at(kind, node, tick):
            return _until(client, url + "/status", lambda s: s["paused"]
                          and (s["current"]["kind"], s["current"]["node"], s["current"]["tick"]) == (kind, node, tick))

        configured = _body(send("breakpoint", node="gain", phases=["ENTER", "BEFORE_BIND"]))
        assert configured["breakpoint"]["phases"] == ["ENTER", "BEFORE_BIND"]
        assert send("breakpoint", node="gain", phases=[]).status_code == 400
        _body(send("start"))
        before = at("BEFORE_BIND", "gain", 0)
        assert before["graph_parameters"][0].get("bound_version") is None
        edited_before = _body(send("set_graph_parameter", before, node="gain", port="gain", value=0.75))
        assert edited_before["current"]["seq"] == before["current"]["seq"]
        assert send("next_audio", edited_before, phases=[]).status_code == 400
        _body(send("next_audio", edited_before, phases=["ENTER", "RETURN"]))
        first = at("ENTER", "gain", 0)
        assert first["current"]["call_id"] == before["current"]["call_id"]
        assert [(p["value"], p["bound_value"]) for p in first["graph_parameters"]] == [(0.75, 0.75), (False, False)]
        assert send("set_graph_parameter", first, node="gain", port="invert", value=1).status_code == 400
        edited = _body(send("set_graph_parameter", first, node="gain", port="gain", value=0.25))
        edited = _body(send("set_graph_parameter", edited, node="gain", port="invert", value=True))
        assert edited["pause_id"] == first["pause_id"] and edited["current"]["seq"] == first["current"]["seq"]
        assert [(p["version"], p["bound_version"]) for p in edited["graph_parameters"]] == [(3, 2), (2, 1)]
        _body(send("next_audio", edited, phases=["PUBLISH"]))
        output = at("PUBLISH", "gain", 0)
        assert output["current"]["samples"][16] == pytest.approx(0.375, abs=1e-5)
        _body(send("continue", output))
        boundary = at("BEFORE_BIND", "gain", 1)
        _body(send("continue", boundary))
        second = at("ENTER", "gain", 1)
        assert [(p["value"], p["bound_value"]) for p in second["graph_parameters"]] == [(0.25, 0.25), (True, True)]
        assert send("set_graph_parameter", first, node="gain", port="gain", value=1).status_code == 409
        _body(send("next_audio", second))
        output = at("PUBLISH", "gain", 1)
        assert output["current"]["samples"][16] == pytest.approx(0.125, abs=1e-5)
        _body(client.post(url + "/close", json={"session_id": ready["session_id"]}))
    assert project.read_bytes() == original


@pytest.mark.parametrize("producer_first", [True, False])
def test_linked_graph_parameter_only_reads_published_value(tmp_path, monkeypatch, producer_first):
    root, project = _fixture(tmp_path, ("signal_gen", "slot_gain", "null_sink", "audio_sample"))
    from yaml import safe_load
    data = safe_load((Path(__file__).with_name("fixtures") / "graph_parameter_slots.yaml").read_text(encoding="utf-8"))
    data["graph"]["nodes"].append({"id": "sample", "component": "orpheus.builtin.audio_sample",
                                   "params": {"channels": 1, "frame": 16}})
    data["graph"]["connections"].append({"from": "sample:out0", "to": "gain:gain"})
    branch = {"from": "sine:out", "to": "sample:in"}
    data["graph"]["connections"].insert(0 if producer_first else 1, branch)
    data["graph_parameter_slots"]["gain:gain"] = 0.125
    project.write_text(json.dumps(data), encoding="utf-8")
    app_module = importlib.import_module("orpheus_core.server.app")
    monkeypatch.setattr(ComponentBuilder, "build_runtime_target", lambda _self, _target, output, **_: output)
    monkeypatch.setattr(app_module, "component_status", lambda *_: {"build": {"current": True}})
    url = "/api/projects/debug_fixture/debug"
    with EditorClient(create_app(root), client=("127.0.0.1", 50042)) as client:
        ready = _body(client.post(url + "/open", json={"source": "graph", "waveforms_only": True}))
        def send(op, at=None, **extra):
            return client.post(url + "/command", json={
                "op": op, "session_id": ready["session_id"],
                **({"run_id": at["run_id"], "pause_id": at["pause_id"]} if at else {}),
                **extra,
            })
        if producer_first:
            _body(send("breakpoint", node="gain", kind="ENTER"))
        _body(send("start"))
        if not producer_first:
            start = _until(client, url + "/status", lambda s: s["paused"] and s["current"]["kind"] == "TICK_BEGIN")
            sine = _body(send("next_audio", start))
            sine = _until(client, url + "/status", lambda s: s["paused"] and s["current"]["node"] == "sine")
            _body(send("next_audio", sine))
        paused = _until(client, url + "/status", lambda s: s["paused"] and s["current"]["node"] == "gain")
        slot = paused["graph_parameters"][0]
        assert slot["source"] == "sample:out0"
        assert send("set_graph_parameter", paused, node="gain", port="gain", value=0.25).status_code == 400
        if producer_first:
            assert paused["current"]["kind"] == "ENTER"
            assert slot["value"] == pytest.approx(0.5)
            assert slot["bound_value"] == pytest.approx(0.5)
            assert slot["version"] == slot["bound_version"] == 1
            _body(send("next_audio", paused))
            output = _until(client, url + "/status", lambda s: s["paused"] and s["current"]["kind"] == "PUBLISH")
            assert output["current"]["samples"][16] == pytest.approx(0.25)
        else:
            assert paused["current"]["kind"] == "ENTRY_REJECTED"
            assert slot["version"] == 0 and "value" not in slot and "bound_value" not in slot
        _body(client.post(url + "/close", json={"session_id": ready["session_id"]}))


def test_parameter_source_still_drives_gain_in_graph_debugging(tmp_path, monkeypatch):
    root, project = _fixture(tmp_path, ("signal_gen", "parameter_source", "gain", "null_sink"))
    graph = json.loads(project.read_text(encoding="utf-8"))
    graph["graph"] = {
        "nodes": [{"id": name, "component": "orpheus.builtin." + component, "params": params}
                  for name, component, params in [
                      ("sine", "signal_gen", {"frequency": 750, "channels": 1}),
                      ("values", "parameter_source", {"channels": 1, "float_value": -6.0}),
                      ("gain", "gain", {"channels": 1, "smoothing_ms": 0}),
                      ("sink", "null_sink", {"channels": 1}),
                  ]],
        "connections": [{"from": "sine:out", "to": "values:audio_tick"},
                        {"from": "sine:out", "to": "gain:in"}, {"from": "gain:out", "to": "sink:in"}],
    }
    graph["drive_connections"] = [{"from": "sine:out", "to": "values:audio_tick"}, {"from": "sine:out", "to": "gain:in"}]
    graph["control_connections"] = [{"from": "values:float_value", "to": "gain:gain_db"}]
    project.write_text(json.dumps(graph), encoding="utf-8")
    app_module = importlib.import_module("orpheus_core.server.app")
    monkeypatch.setattr(ComponentBuilder, "build_runtime_target", lambda _self, _target, output, **_: output)
    monkeypatch.setattr(app_module, "component_status", lambda *_: {"build": {"current": True}})
    url = "/api/projects/debug_fixture/debug"
    with EditorClient(create_app(root), client=("127.0.0.1", 50042)) as client:
        ready = _body(client.post(url + "/open", json={"source": "graph", "waveforms_only": True}))
        def send(op, at=None, **extra):
            return client.post(url + "/command", json={
                "op": op, "session_id": ready["session_id"],
                **({"run_id": at["run_id"], "pause_id": at["pause_id"]} if at else {}),
                **extra,
            })
        _body(send("start"))
        start = _until(client, url + "/status", lambda s: s["paused"] and s["current"]["kind"] == "TICK_BEGIN")
        _body(send("next_audio", start))
        sine = _until(client, url + "/status", lambda s: s["paused"] and s["current"]["node"] == "sine")
        _body(send("next_audio", sine))
        values = _until(client, url + "/status", lambda s: s["paused"] and s["current"]["node"] == "values")
        _body(send("next_audio", values))
        gain = _until(client, url + "/status", lambda s: s["paused"] and s["current"]["node"] == "gain")
        assert gain["current"]["inspection"]["outputs"][0]["samples"][8] == pytest.approx(
            sine["current"]["inspection"]["outputs"][0]["samples"][8] * 10 ** (-6 / 20), abs=1e-5,
        )
        _body(client.post(url + "/close", json={"session_id": ready["session_id"]}))


def test_debug_workbench_keeps_contiguous_input_and_delay_history(tmp_path, monkeypatch):
    root, project = _fixture(tmp_path)
    app_module = importlib.import_module("orpheus_core.server.app")

    def prebuilt_target(self, target, output, before_build=None):
        assert target == "orpheus_debug_host"
        assert output.resolve() == (root / "build" / "orpheus_debug_host.exe").resolve()
        assert output.is_file()
        return output

    def prebuilt_component(info, builder):
        assert info.id in {f"orpheus.builtin.{name}" for name in NODES}
        assert builder.find_library(info.id).is_file()
        return {"build": {"current": True}}

    # Reuse the exact DLLs and host already built by CI, not by a new temporary checkout.
    # All project compilation, validation, authorization and native IPC stay real.
    monkeypatch.setattr(ComponentBuilder, "build_runtime_target", prebuilt_target)
    monkeypatch.setattr(app_module, "component_status", prebuilt_component)
    original = project.read_bytes()
    url = "/api/projects/debug_fixture/debug"
    # loopback 测试会话与实际 UI 走同一套编辑租约，底层宿主明确选 synthetic。
    with EditorClient(create_app(root), client=("127.0.0.1", 50040)) as client:
        state = _body(client.post(f"{url}/open", json={"source": "synthetic", "capture_seconds": 1}))
        sid = state["session_id"]
        assert state["state"] == "READY_PAUSED", state
        assert state["source"] == "synthetic"
        assert {"source", "delay", "sink"} == {n["id"] for n in state["nodes"]}
        try:
            command_id = 0

            def command(op, reference=None, **params):
                nonlocal command_id
                command_id += 1
                ref = state if reference is None else reference
                request = {"op": op, "session_id": sid, "command_id": command_id, **params}
                for key in ("run_id", "pause_id"):
                    if ref.get(key) is not None:
                        request[key] = ref[key]
                return _body(client.post(f"{url}/command", json=request))

            command("watch", node="delay", port="out")
            command("breakpoint", node="delay", kind="ENTER")
            command("start")
            paused = _until(client, f"{url}/status",
                            lambda s: s["state"] == "PAUSED" and s.get("current", {}).get("kind") == "ENTER")
            assert paused["current"]["node"] == "delay"
            first = int(paused["current"]["frame_index"])
            assert first == 0, paused  # 首个可执行块就在断点内，不是从下一回调追赶。
            run_id = paused["run_id"]
            command("breakpoint", reference=paused, node="", kind="")
            _until(client, f"{url}/status", lambda s: s["capture"]["end_frame"] >= first + 96)
            frames = []
            last = paused
            for _ in range(3):
                command("step_tick", reference=last)
                old_pause = last["pause_id"]
                last = _until(client, f"{url}/status",
                              lambda s: s["state"] == "PAUSED" and s["pause_id"] != old_pause)
                assert last["run_id"] == run_id and last["muted"], last
                assert last["current"]["kind"] == "TICK_END", last
                frames.append(last["next_source_frame"])
            assert frames == [first + 32, first + 64, first + 96]

            wave = [p for p in last["events"] if
                    (p.get("kind"), p.get("node"), p.get("port")) == ("PUBLISH", "delay", "out")]
            assert [item["frame_index"] for item in wave] == [0, 32, 64], wave
            # 延迟导致第二拍的开头仍来自第一拍；若续拍前 reset 或读了最新输入，此处立即失败。
            for item in wave:
                start = item["frame_index"]
                samples = item["samples"]
                assert len(samples) >= 4, item
                expected = [0.0 if i < 17 else _input_at(i - 17)
                            for i in range(start, start + len(samples))]
                assert samples == pytest.approx(expected, abs=1e-7), item

            command("return_live", reference=last)
            new_run = _until(client, f"{url}/status",
                             lambda s: s["run_id"] != run_id and s["state"] == "RUNNING")
            assert new_run["feed"] == "live"
            assert new_run["previous_capture"]["run_id"] == run_id
            old = command("history", reference=new_run, capture_run_id=run_id, start_frame=0, count=96)
            assert old["run_id"] == new_run["run_id"]
            assert old["history"]["start_frame"] == 0
            assert old["history"]["samples"] == pytest.approx([_input_at(i) for i in range(96)], abs=1e-7)
        finally:
            _body(client.post(f"{url}/close", json={"session_id": sid}))
        assert _body(client.get(f"{url}/status"))["session_id"] is None
    assert project.read_bytes() == original
    assert list(project.parent.glob("*.plan.json")) == []



@pytest.mark.parametrize("example,stop", [
    ("13_host_replay_debug", "select_ch0"),
    ("14_fifo_step_debug", "fifo_program"),
])
def test_follow_block_keeps_prior_payload_and_fifo_state(tmp_path, monkeypatch, example, stop):
    build = Path(os.environ.get("ORPHEUS_DEBUG_BUILD_DIR", ROOT / "build"))
    host = build / "orpheus_debug_host.exe"
    if not host.is_file() and "ORPHEUS_DEBUG_BUILD_DIR" not in os.environ:
        pytest.skip("先构建新版 orpheus_debug_host 和示例组件")
    root = tmp_path / "or"
    libs = root / "build" / "components"
    libs.mkdir(parents=True)
    shutil.copy2(host, root / "build")
    components = ("task_source", "host_audio", "channel_selector",
                  "delay_line" if example.startswith("13") else "audio_reblock_fifo")
    for component in components:
        name = f"liborpheus_builtin_{component}.dll"
        shutil.copy2(build / "components" / name, libs)
        subdir = Path("components", "orpheus", "builtin", component)
        shutil.copytree(ROOT / subdir, root / subdir)
    project = root / "workspace" / "follow_fixture" / "project.yaml"
    project.parent.mkdir(parents=True)
    shutil.copy2(Path(__file__).with_name("fixtures") / f"{example}.yaml", project)
    original = project.read_bytes()

    app_module = importlib.import_module("orpheus_core.server.app")

    def prebuilt_target(self, target, output, before_build=None):
        assert target == "orpheus_debug_host" and output.is_file()
        return output

    def prebuilt_component(info, builder):
        assert info.id.split(".")[-1] in components and builder.find_library(info.id).is_file()
        return {"build": {"current": True}}

    # 只替换构建步骤。项目加载、计划、边界验证、编辑租约、HTTP 与原生 IPC 用实际实现。
    monkeypatch.setattr(ComponentBuilder, "build_runtime_target", prebuilt_target)
    monkeypatch.setattr(app_module, "component_status", prebuilt_component)
    url = "/api/projects/follow_fixture/debug"
    with EditorClient(create_app(root), client=("127.0.0.1", 50042)) as client:
        state = _body(client.post(f"{url}/open", json={"source": "host_replay", "capture_seconds": 1}))
        sid = state["session_id"]
        assert state["capabilities"]["next_call"] and state["capabilities"]["snapshot"]
        ticket = 0

        def command(op, at=None, **kwargs):
            nonlocal ticket
            ticket += 1
            req = {"op": op, "session_id": sid, "command_id": ticket, **kwargs}
            if at is not None:
                req.update(run_id=at["run_id"], pause_id=at["pause_id"])
            return _body(client.post(f"{url}/command", json=req))

        def step(at, to):
            command("next_call", at)
            checked = _until(client, f"{url}/status",
                             lambda s: s["state"] == "PAUSED" and s["pause_id"] != at["pause_id"])
            assert checked["current"]["kind"] == "ENTER" and checked["current"]["node"] == to, checked
            assert checked["run_id"] == at["run_id"] and checked["next_source_frame"] == at["next_source_frame"]
            return checked

        def snapshot_request(at, event, direction, port):
            ports = event["inspection"][direction + "s"]
            point = next(item for item in ports if item["port"] == port)
            assert point["snapshot_id"] > 0 and point["snapshot_status"] == "saved", point
            return {
                "op": "snapshot", "session_id": sid, "run_id": at["run_id"],
                "snapshot_id": point["snapshot_id"], "seq": event["seq"], "node": event["node"],
                "port": port, "direction": direction,
            }

        try:
            command("watch", node="", port="")
            command("breakpoint", node=stop, kind="ENTER")
            command("start")
            first = _until(client, f"{url}/status", lambda s: s["state"] == "PAUSED")
            assert first["current"]["node"] == stop and first["current"]["kind"] == "ENTER"
            event = first["current"]
            assert first["next_source_frame"] == 32
            port = "a" if example.startswith("13") else "in"
            request = snapshot_request(first, event, "input", port)
            got = _body(client.post(f"{url}/command", json=request))["snapshot"]
            assert got["status"] == "ok"
            command("breakpoint", first, node="", kind="")

            if example.startswith("13"):
                assert got["channels"] == 30 and got["valid_frames"] == 32
                expected = [((frame + 17 * (channel + 2)) % 1024 - 512) / 1024
                            for frame in range(32) for channel in range(30)]
                assert len(event["inspection"]["inputs"][0]["samples"]) < len(expected)
                assert got["samples"] == expected
                previous = next(e for e in first["events"] if e["seq"] == event["parent_publish_seq"])
                assert previous["node"] == "audio_in" and previous["emit_id"] == event["parent_emit_id"]
                producer = snapshot_request(first, previous, "output", "out")
                assert _body(client.post(f"{url}/command", json=producer))["snapshot"]["samples"] == expected
                later = step(first, "delay_program")
            else:
                assert got["channels"] == 1 and got["valid_frames"] == 32
                assert event["inspection"]["state"]["level"] == 0
                tick = step(first, "fifo_program")
                assert tick["current"]["port"] == "tick" and tick["current"]["inspection"]["state"]["level"] == 32
                assert tick["current"]["inspection"]["inputs"][0]["status"] == "no_payload"
                write_return = next(e for e in tick["events"]
                                    if e["call_id"] == event["call_id"] and e["kind"] == "RETURN")
                assert write_return["inspection"]["published_count"] == 0
                assert write_return["inspection"]["state"]["level"] == 32
                later = step(tick, "audio_out")
                pub = next(e for e in later["events"] if e["seq"] == later["current"]["parent_publish_seq"])
                assert pub["node"] == "fifo_program" and pub["inspection"]["state"]["level"] == 0
                assert pub["inspection"]["state"]["head"] == 32
                emitted = snapshot_request(later, pub, "output", "out")
                assert _body(client.post(f"{url}/command", json=emitted))["snapshot"]["samples"] == got["samples"]

            # 上次停点的私有副本仍可读，但不能拿错事件或改变当前 DSP。
            assert _body(client.post(f"{url}/command", json=request))["snapshot"] == got
            wrong = client.post(f"{url}/command", json={**request, "seq": request["seq"] + 1})
            assert wrong.status_code == 409
            still = _body(client.get(f"{url}/status"))
            assert (still["pause_id"], still["current"]["seq"], still["next_source_frame"]) == (
                later["pause_id"], later["current"]["seq"], later["next_source_frame"])
        finally:
            _body(client.post(f"{url}/close", json={"session_id": sid}))
    assert project.read_bytes() == original
