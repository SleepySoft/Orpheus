"""从界面导入各编号示例后，模型、环境与调试入口仍可独立使用。"""
import shutil
from pathlib import Path

import pytest
import yaml

from orpheus_core.compiler import GraphCompiler
from orpheus_core.model_ports import isolated_model
from orpheus_core.project import ProjectLoader
from orpheus_core.registry import Registry
from orpheus_core.server.debug_session import _compile
from orpheus_core.server.manager import ProjectManager
from orpheus_core.subgraph import flatten_project

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def registry():
    catalog = Registry([ROOT / "components"])
    catalog.scan()
    return catalog


@pytest.mark.parametrize("number", range(1, 19))
def test_import_model_and_switch_environments(number, registry, tmp_path):
    folder, = (ROOT / "examples").glob(f"{number:02d}_*")
    shutil.copytree(folder, tmp_path / "examples" / folder.name)
    manager = ProjectManager(tmp_path, registry)
    record = manager.create("test", from_example=folder.name)
    doc = manager.get_document("test")
    model, = doc["models"]
    assert len(record.project.environment_files) == (2 if number in (1, 2, 11, 12, 16, 17, 18) else 1)
    manager.put("test", doc)
    entry = record.path
    root = yaml.safe_load(entry.read_text(encoding="utf-8"))
    assert "graph" not in root
    for name in root["environment_files"]:
        project = ProjectLoader(registry).load_document(dict(root, active_environment=name), entry)
        assert sum(n.component == model for n in project.graph.nodes.values()) == 1
        plan = GraphCompiler(project.registry).compile(flatten_project(project, project.registry), backend="generated")
        if number == 12:
            assert plan.target == ("dsp" if name == "DSP 嵌入式" else "win")
            assert "model__gain" in plan.node_configs
        if number in (13, 14, 15):
            kind = "graph" if number == 15 else "host_replay"
            debug, feeds, paths = _compile(ROOT, project, project.registry, 1, kind)
            if number == 15:
                assert {s["node"] for s in debug.graph_parameter_slots} == {"model__gain", "model__linear", "model__mute"}
            else:
                assert [item["node"] for item in feeds] == ["vehicle", "audio_in"]
                assert "model__select_ch0" in paths
                if number == 14:
                    assert debug.call_graph["program_clock"][-1]["node"] == "model__fifo_program"
    _, ports = isolated_model(project, model)
    if number == 18:
        assert ports["B"]["drive"]["mode"] == "triggered"
    else:
        assert ports["tick"]["requires"] == ["in"]
