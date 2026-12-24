"""验证任务释放绑定不会被旧宿主静默忽略。"""

import copy
import json
from pathlib import Path
import shutil
from types import SimpleNamespace

import yaml

import pytest
from editor_client import EditorClient
from orpheus_core.compiler import GraphCompiler
from orpheus_core.generator import CodeGenerator
from orpheus_core.server.app import create_app


@pytest.mark.parametrize("bound", [False, True], ids=["exposed", "bound"])
def test_task_release_plan_export_is_allowed_but_stock_run_is_rejected(tmp_path, monkeypatch, bound):
    # 这里只隔离 HTTP 启动门禁；实际绑定解析与原生生成各有独立测试。
    plan = SimpleNamespace(
        task_release_routes=[{"id": "slow"}] if bound else [],
        task_release_targets=[{"entry": "slow"}],
        flow_mode="task_sequence",
        tasks=[{"id": "main"}, {"id": "slow"}],
        schedule={"tick": 24},
        duration_frames=0,
        block_size=24,
        ignored_nodes=[],
        warnings=[],
    )
    monkeypatch.setattr(GraphCompiler, "compile", lambda *_a, **_kw: plan)
    generated = []

    def emit(_self, plan_arg, output):
        assert plan_arg is plan
        output.mkdir()
        generated.append(output)

    monkeypatch.setattr(CodeGenerator, "generate", emit)

    with EditorClient(create_app(tmp_path)) as client:
        assert client.post("/api/projects", json={"name": "routed"}).status_code == 201
        base = "/api/projects/routed"
        for endpoint in ("run", "run_generated", "rt/start"):
            response = client.post(f"{base}/{endpoint}")
            assert response.status_code == 400, response.text
            assert "默认宿主不能代替释放适配器" in response.json()["detail"]
        assert not generated
        exported = client.post(f"{base}/generate")
        assert exported.status_code == 200, exported.text
        assert len(generated) == 1


def test_release_example_attach_preview_save_compile_and_undo(tmp_path):
    root = Path(__file__).resolve().parents[2]
    source = root / "examples/11_host_multitask/task_release/project.yaml"
    authored = yaml.safe_load(source.read_text(encoding="utf-8"))
    routes = authored.pop("task_release_routes")
    directory = tmp_path / "workspace" / "example_release"
    directory.mkdir(parents=True)
    project = directory / "project.yaml"
    project.write_text(yaml.safe_dump(authored, sort_keys=False), encoding="utf-8")
    for component in ("task_source", "host_audio", "gain"):
        shutil.copytree(root / "components/orpheus/builtin" / component, tmp_path / "components" / component)

    base = "/api/projects/example_release"
    with EditorClient(create_app(tmp_path)) as client:
        doc = client.get(base).json()
        audio_connections = copy.deepcopy(doc["graph"]["connections"])
        before = client.post(f"{base}/timing", json={})
        assert before.status_code == 200, before.text
        assert [root["source_path"] for root in before.json()["task_release_roots"]] == [["clock"]]
        target, = before.json()["task_release_targets"]
        assert target["instance_path"] == ["analysis"] and target["entry"] == "block"
        assert before.json()["task_release_routes"] == []

        draft = {**doc, "task_release_routes": routes}
        unbound_bytes = project.read_bytes()
        invalid = copy.deepcopy(draft)
        invalid["task_release_routes"][0]["cadence"]["phase"] = 8
        assert client.post(f"{base}/timing", json={"document": invalid}).status_code == 422
        preview = client.post(f"{base}/timing", json={"document": draft})
        assert preview.status_code == 200, preview.text
        assert preview.json()["project_revision"] is None
        assert project.read_bytes() == unbound_bytes

        saved = client.put(base, json=draft)
        assert saved.status_code == 200, saved.text
        persisted = client.get(base).json()
        assert persisted["graph"]["connections"] == audio_connections
        assert persisted["task_release_routes"] == routes
        built = client.post(f"{base}/compile")
        assert built.status_code == 200, built.text
        summary = json.loads(project.with_suffix(".plan.json").read_text(encoding="utf-8"))
        bound, = summary["task_release_routes"]
        assert (bound["source_frames"], bound["target_frames"], bound["every"], bound["phase"]) == (24, 192, 8, 7)
        blocked = client.post(f"{base}/run")
        assert blocked.status_code == 400 and "释放适配器" in blocked.json()["detail"]

        persisted.pop("task_release_routes")
        reverted = client.put(base, json=persisted)
        assert reverted.status_code == 200, reverted.text
        after = client.post(f"{base}/timing", json={})
        assert after.status_code == 200, after.text
        assert after.json()["task_release_routes"] == []
        assert client.get(base).json()["graph"]["connections"] == audio_connections


def test_clock_tree_exercise_is_available_from_example_menu(tmp_path):
    root = Path(__file__).resolve().parents[2]
    example = "clock_tree_task_release"
    shutil.copytree(root / "examples" / example, tmp_path / "examples" / example)
    for component in ("task_source", "scalar_math"):
        shutil.copytree(root / "components/orpheus/builtin" / component, tmp_path / "components" / component)
    with EditorClient(create_app(tmp_path)) as client:
        assert example in client.get("/api/examples").json()
        installed = client.post("/api/projects", json={"name": "exercise", "from_example": example})
        assert installed.status_code == 201, installed.text
        response = client.post("/api/projects/exercise/timing", json={})
        assert response.status_code == 200, response.text
        plan = response.json()
        assert [item["source_path"] for item in plan["task_release_roots"]] == [["main_tick"]]
        assert [item["instance_path"] for item in plan["task_release_targets"]] == [
            ["analysis_left"], ["analysis_right"],
        ]
        assert plan["task_release_routes"] == []
        tree, = plan["clock_trees"]
        assert tree["root"]["source_path"] == ["main_tick"]
        displayed, = tree["nodes"]
        assert displayed["role"] == "root" and displayed["incoming"] == []
        assert [item["instance_path"] for item in plan["unattached_sources"]] == [
            ["analysis_left"], ["analysis_right"],
        ]
        assert all(item["reason"] == "manual_task_entry" for item in plan["unattached_sources"])
