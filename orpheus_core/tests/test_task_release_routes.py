"""ADR-0012 logical routing: identity, cadence and fail-closed validation."""

import copy
import shutil
from pathlib import Path

from fastapi.testclient import TestClient
import pytest
import yaml

from orpheus_core.compiler import CompileError, GraphCompiler
from orpheus_core.interfaces import preview_interfaces
from orpheus_core.project import ProjectLoader, project_to_dict
from orpheus_core.registry import Registry
from orpheus_core.server.app import create_app
from orpheus_core.subgraph import flatten_project


ROOT = Path(__file__).resolve().parents[2]


def document():
    def node(name, component, **params):
        return {"id": name, "component": component, "params": params}

    return {
        "version": "0.1.0", "target": "win", "sample_rate": 48000, "block_size": 24,
        "flow_mode": "task_sequence",
        "graph": {
            "nodes": [
                node("main_tick", "orpheus.builtin.task_source", frequency_hz=2000),
                node("left", "sub:analysis"), node("right", "sub:analysis"),
            ],
            "connections": [],
        },
        "subcomponents": [{
            "id": "analysis", "graph": {
                "nodes": [
                    node("paced", "orpheus.builtin.task_source", frequency_hz=250),
                    node("work", "orpheus.builtin.scalar_math"),
                ],
                "connections": [],
                "drive_connections": [{"from": "paced:out", "to": "work:tick"}],
            },
            "task_entries": [{"id": "slow", "maps_to": "paced"}],
        }],
        "task_release_routes": [{
            "id": "first",
            "from": {"root_source_path": ["main_tick"], "branch_path": []},
            "cadence": {"every": 8, "phase": 7},
            "to": {"instance_path": ["left"], "entry": "slow"},
        }],
    }


@pytest.fixture(scope="module")
def registry():
    repo = Registry()
    repo.add_search_path(ROOT / "components")
    repo.scan()
    return repo


def compile_doc(raw, registry, tmp_path):
    project = ProjectLoader(registry).load_document(raw, tmp_path / "project.yaml")
    return GraphCompiler(registry).compile(flatten_project(project, registry), backend="dynamic"), project


def test_routes_preserve_exact_instance_hash_and_separate_task(registry, tmp_path):
    raw = document()
    plan, project = compile_doc(raw, registry, tmp_path)
    route, = plan.task_release_routes
    assert route == {
        "id": "first", "source_node": "main_tick", "source_path": ["main_tick"],
        "target_node": "left__paced", "target_path": ["left", "paced"],
        "target_instance_path": ["left"], "entry": "slow",
        "every": 8, "phase": 7, "capture": None,
        "source_task": "task_main_tick", "target_task": "task_left__paced",
        "sample_rate": 48000, "source_frames": 24, "target_frames": 192,
        "source_release_contract": {"kind": "host_task", "basis": "accepted_root_block"},
    }
    tasks = {row["id"]: row for row in plan.tasks}
    assert tasks["task_left__paced"]["activation"] == {"kind": "task_release", "route_id": "first"}
    assert tasks["task_right__paced"]["activation"] == {"kind": "manual_task_entry"}
    assert "activation" not in tasks["task_main_tick"]
    assert plan.call_graph["main_tick"] == []   # Routing is not a synchronous emit edge.
    assert plan.schedule["multi_clock"] is True  # The legacy global host must still refuse.
    saved = project_to_dict(project)
    assert saved["subcomponents"][0]["task_entries"] == raw["subcomponents"][0]["task_entries"]
    assert saved["task_release_routes"] == raw["task_release_routes"]
    assert "task_release_anchors" not in saved
    same, _ = compile_doc(saved, registry, tmp_path)
    assert same.bridge_identity == plan.bridge_identity
    saved["task_release_routes"][0]["cadence"]["phase"] = 6
    rephase, _ = compile_doc(saved, registry, tmp_path)
    assert rephase.bridge_identity["graph_hash"] != plan.bridge_identity["graph_hash"]
    assert rephase.bridge_identity["plan_hash"] != plan.bridge_identity["plan_hash"]
    assert rephase.bridge_identity["id_map_hash"] == plan.bridge_identity["id_map_hash"]
    saved["task_release_routes"][0]["to"]["instance_path"] = ["right"]
    reroute, _ = compile_doc(saved, registry, tmp_path)
    assert reroute.task_release_routes[0]["target_node"] == "right__paced"
    assert reroute.bridge_identity["graph_hash"] != rephase.bridge_identity["graph_hash"]


def test_interface_preview_of_routed_project_keeps_valid_ports_and_whole_graph_routes(registry, tmp_path):
    raw = document()
    plan, project = compile_doc(raw, registry, tmp_path)

    main = preview_interfaces(project, registry)
    assert main["diagnostics"] == []
    assert all(row["status"] == "resolved" for row in main["nodes"].values())

    sub = preview_interfaces(project, registry, "sub:analysis")
    assert sub["diagnostics"] == []
    assert sub["nodes"]["work"]["status"] == "resolved"
    tick = next(port for port in sub["nodes"]["work"]["ports"] if port["id"] == "tick")
    assert (tick["direction"], tick["type"]) == ("input", "trigger")

    assert project_to_dict(project)["task_release_routes"] == raw["task_release_routes"]
    assert GraphCompiler(registry).compile(flatten_project(project, registry)).task_release_routes == plan.task_release_routes

def test_routed_task_uses_exact_frame_period_even_when_hz_is_fractional(registry, tmp_path):
    raw = document()
    raw["graph"]["nodes"][0]["params"]["frequency_hz"] = 1500
    raw["subcomponents"][0]["graph"]["nodes"][0]["params"] = {"period_frames": 2048}
    raw["task_release_routes"][0]["cadence"] = {"every": 64, "phase": 63}
    plan, _ = compile_doc(raw, registry, tmp_path)
    route, = plan.task_release_routes
    task = next(task for task in plan.tasks if task["id"] == route["target_task"])
    assert (route["source_frames"], route["target_frames"]) == (32, 2048)
    assert (route["every"], route["phase"]) == (64, 63)
    assert task["sample_rate"] == 48000
    assert task["schedule"]["tick"] == task["block_size"] == 2048

    raw["subcomponents"][0]["graph"]["nodes"][0]["params"]["period_frames"] = 2047
    with pytest.raises(CompileError, match="节拍不匹配"):
        compile_doc(raw, registry, tmp_path)


@pytest.mark.parametrize(("mutate", "error"), [
    (lambda d: d["task_release_routes"][0]["to"].update(instance_path=["analysis"]), "实例入口未公开"),
    (lambda d: d["task_release_routes"][0]["to"].update(entry="private"), "实例入口未公开"),
    (lambda d: d["task_release_routes"][0]["cadence"].update(phase=8), "cadence"),
    (lambda d: d["task_release_routes"][0]["cadence"].update(every=16), "节拍不匹配"),
    (lambda d: d["task_release_routes"][0]["from"].update(root_source_path=["left", "paced"]), "外部驱动根"),
    (lambda d: d["task_release_routes"][0]["from"].update(branch_path=["select"]), "不支持已有派生枝"),
    (lambda d: d["task_release_routes"][0].update(capture="not_available"), "不支持工程声明 capture"),
    (lambda d: d["task_release_routes"].append({**d["task_release_routes"][0], "id": "same_target"}), "重复驱动"),
    (lambda d: d["graph"]["nodes"].append({"id": "extra", "component": "orpheus.builtin.task_source"}),
     "仅允许一个外部驱动根"),
    (lambda d: d["subcomponents"][0]["task_entries"][0].update(maps_to="work"), "映射该定义内的 task_source"),
])
def test_routes_reject_instead_of_guessing(registry, tmp_path, mutate, error):
    raw = document()
    mutate(raw)
    with pytest.raises(CompileError, match=error):
        compile_doc(raw, registry, tmp_path)


def test_two_instance_routes_appear_as_derived_branches_in_one_tree(tmp_path):
    repo = tmp_path / "repo"
    directory = repo / "workspace" / "routes"
    directory.mkdir(parents=True)
    for name in ["task_source", "scalar_math"]:
        source = ROOT / "components" / "orpheus" / "builtin" / name
        shutil.copytree(source, repo / "components" / name)
    raw = document()
    project = directory / "project.yaml"
    original = yaml.safe_dump(raw, sort_keys=False)
    project.write_text(original, encoding="utf-8")
    draft = copy.deepcopy(raw)
    second = copy.deepcopy(draft["task_release_routes"][0])
    second["id"] = "second"
    second["to"]["instance_path"] = ["right"]
    draft["task_release_routes"].append(second)
    with TestClient(create_app(repo)) as client:
        rsp = client.post("/api/projects/routes/timing", json={"document": draft})
        assert rsp.status_code == 200, rsp.text
        body = rsp.json()
        assert body["clock_tree_capabilities"]["instance_task_release"]
        tree, = body["clock_trees"]
        assert tree["root"]["node"] == "main_tick" and not body["multi_clock"]
        derived = [node for node in tree["nodes"] if node["role"] == "derived_task"]
        assert [node["source_path"] for node in derived] == [["left", "paced"], ["right", "paced"]]
        assert all(node["incoming"][0]["kind"] == "task_release" for node in derived)
        assert all(node["incoming"][0]["every"] == 8 and node["incoming"][0]["phase"] == 7 for node in derived)
        assert body["unattached_sources"] == []
        saved_only = client.post("/api/projects/routes/timing", json={}).json()
        assert len(saved_only["task_release_routes"]) == 1
        manual, = saved_only["unattached_sources"]
        assert manual["reason"] == "manual_task_entry" and manual["instance_path"] == ["right"]
    assert project.read_text(encoding="utf-8") == original


def test_release_route_rejects_unmatched_declared_target_clock(registry, tmp_path):
    raw = document()
    raw["graph"]["nodes"].pop()  # One task instance uses the explicit template.
    raw["subcomponents"][0]["graph"]["nodes"][0]["task"] = "slow_task"
    raw["clock_domains"] = [{"id": "analysis_clock", "sample_rate": 48000}]
    raw["tasks"] = [
        {"id": "default", "sample_rate": 48000, "block_size": 24},
        {"id": "slow_task", "sample_rate": 48000, "block_size": 192, "clock_domain": "analysis_clock"},
    ]
    with pytest.raises(CompileError, match="时基不同"):
        compile_doc(raw, registry, tmp_path)


def test_public_entry_metadata_survives_import(registry, tmp_path):
    folder = tmp_path / "definitions"
    folder.mkdir()
    raw = document()
    source = raw.pop("subcomponents")[0]
    source.update(id="fixture.analysis", name="Analysis", version="0.1.0", package_type="composite", abi_version=7)
    definition = folder / "analysis.component.yaml"
    definition.write_text(yaml.safe_dump(source, sort_keys=False), encoding="utf-8")
    raw["imports"] = ["definitions/analysis.component.yaml"]
    raw["graph"]["nodes"][1]["component"] = "fixture.analysis"
    raw["graph"]["nodes"][2]["component"] = "fixture.analysis"
    plan, project = compile_doc(raw, registry, tmp_path)
    assert plan.task_release_routes[0]["target_instance_path"] == ["left"]
    assert project_to_dict(project)["imports"] == raw["imports"]
    assert project_to_dict(project, materialize_imports=True)["subcomponents"][0]["task_entries"] == source["task_entries"]


def input_root_document(kind):
    result = document()
    root = result["graph"]["nodes"][0]
    root["component"] = f"orpheus.builtin.{kind}"
    root["params"] = {"channels": 2}
    result["graph"]["nodes"].append({
        "id": "audio_sink", "component": "orpheus.builtin.gain", "params": {"channels": 2},
    })
    result["graph"]["connections"] = [{"from": "main_tick:out", "to": "audio_sink:in"}]
    if kind in {"wav_in", "mp3_in"}:
        # Metadata endpoint validates the graph, not the native file decoder.
        root["params"]["file_path"] = "capture.wav" if kind == "wav_in" else "capture.mp3"
    if kind == "embed_in":
        result["target"] = "dsp"
    if kind == "sport_tdm_in":
        result["target"] = "adsp21593"
        result["clock_domains"] = [{"id": "audio48", "sample_rate": 48000, "assurance": "user_guaranteed"}]
        result["trigger_groups"] = [{"id": "dma", "clock_domain": "audio48", "dispatch": "master",
                                     "master": "rx", "members": ["rx"]}]
        result["tasks"] = [{"id": "audio", "sample_rate": 48000, "block_size": 24,
                            "clock_domain": "audio48", "trigger_group": "dma"}]
        root["task"] = "audio"
        root["params"].update(clock_domain="audio48", sample_rate=48000)
        result["sport_bindings"] = [{"node": "main_tick", "streams": [
            {"resource": "rx", "slots": [0, 1], "channels": [0, 1], "slot_count": 2, "format": "q1_31"},
        ]}]
    return result


@pytest.mark.parametrize(("kind", "contract"), [
    ("wav_in", "wav_delivery"), ("device_in", "device_capture"),
    ("embed_in", "embed_callback"), ("sport_tdm_in", "sport_tdm_event"),
    ("mp3_in", "mp3_delivery"), ("sweep_gen", "sweep_delivery"),
    ("constant_source", "constant_delivery"),
])
def test_input_clock_roots_expose_accepted_block_contract_via_timing(tmp_path, kind, contract):
    import wave
    directory = tmp_path / "workspace" / "source"
    directory.mkdir(parents=True)
    fixture = directory / "project.yaml"
    doc = input_root_document(kind)
    fixture.write_text(yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")
    if kind == "wav_in":
        with wave.open(str(directory / "capture.wav"), "wb") as output:
            output.setparams((2, 2, 48000, 0, "NONE", "not compressed"))
            output.writeframes(bytes(2 * 2 * 120))
    for name in ["task_source", "scalar_math", "gain", kind]:
        shutil.copytree(ROOT / "components/orpheus/builtin" / name, tmp_path / "components" / name)
    with TestClient(create_app(tmp_path)) as client:
        response = client.post("/api/projects/source/timing", json={})
        assert response.status_code == 200, response.text
        data = response.json()
        release, = data["task_release_routes"]
        root, = data["task_release_roots"]
        tree, = data["clock_trees"]
        detached = copy.deepcopy(doc)
        detached["graph"]["nodes"].pop()
        detached["graph"]["connections"].clear()
        no_pcm = client.post("/api/projects/source/timing", json={"document": detached})
        if kind not in {"embed_in", "sport_tdm_in"}:
            assert no_pcm.status_code == 422, no_pcm.text
            detached["task_release_routes"].clear()
            picker = client.post("/api/projects/source/timing", json={"document": detached})
            assert picker.status_code == 200, picker.text
            assert not picker.json()["task_release_roots"]
        else:
            assert no_pcm.status_code == 200, no_pcm.text
        if kind in {"embed_in", "device_in"}:
            rejected = copy.deepcopy(doc)
            rejected["graph"]["nodes"][0]["params"]["sample_rate"] = 44100
            assert client.post("/api/projects/source/timing", json={"document": rejected}).status_code == 422
        elif kind == "sport_tdm_in":
            rejected = copy.deepcopy(doc)
            rejected["trigger_groups"][0].update(dispatch="caller")
            assert client.post("/api/projects/source/timing", json={"document": rejected}).status_code == 422
        elif kind in {"wav_in", "mp3_in"}:
            rejected = copy.deepcopy(doc)
            rejected["graph"]["nodes"][0]["params"]["file_path"] = ""
            assert client.post("/api/projects/source/timing", json={"document": rejected}).status_code == 422
        elif kind == "sweep_gen":
            rejected = copy.deepcopy(doc)
            # The first cannot fit even at source precision; the second is
            # just below one complete block after native float conversion.
            for frames, duration in [(8192, 0.1), (4896, 0.102)]:
                rejected["block_size"] = frames
                rejected["graph"]["nodes"][0]["params"]["duration_s"] = duration
                rejected["subcomponents"][0]["graph"]["nodes"][0]["params"] = {"period_frames": frames}
                rejected["task_release_routes"][0]["cadence"] = {"every": 1, "phase": 0}
                refusal = client.post("/api/projects/source/timing", json={"document": rejected})
                assert refusal.status_code == 422 and "完整块释放契约" in refusal.text
    assert release["source_release_contract"] == root["source_release_contract"] == {
        "kind": contract, "basis": "accepted_root_block",
    }
    assert (release["sample_rate"], release["source_frames"], release["target_frames"], release["phase"]) == (
        48000, 24, 192, 7,
    )
    assert tree["root"]["node"] == "main_tick"
    roles = {node["id"]: node.get("source_role") for node in data["nodes"]}
    assert roles["main_tick"] == "drive_root"
    assert roles[release["target_node"]] == "task_entry"
    assert roles["audio_sink"] is None
    if kind == "sport_tdm_in":
        by_task = {task["id"]: task for task in data["tasks"]}
        assert by_task["audio"]["trigger_group"] == "dma"
        assert by_task[release["target_task"]]["clock_domain"] == "audio48"
        assert by_task[release["target_task"]]["trigger_group"] == ""
    assert data["clock_tree_capabilities"]["physical_alignment_verified"] is False
