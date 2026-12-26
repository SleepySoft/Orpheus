"""环境目录、独立图与模型定义的保存边界。"""
from pathlib import Path

import pytest
import yaml

from orpheus_core.environment_store import read_environments
from orpheus_core.project import ProjectLoader
from orpheus_core.server.manager import ProjectManager

EXAMPLE = Path(__file__).resolve().parents[2] / "examples/model_ports/project.yaml"


def read(path):
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def test_model_project_files_and_revision(tmp_path):
    manager = ProjectManager(tmp_path)
    manager.create("test", model_project=True)
    entry = manager.project_dir("test") / "project.yaml"
    assert list(read(entry)["environment_files"]) == ["默认环境"]
    draft = read(EXAMPLE)
    manager.put("test", draft)
    root = read(entry)
    assert "graph" not in root and "environments" not in root
    assert root["imports"] == ["models/demo.amp.component.yaml"]
    assert list(root["environment_files"]) == ["默认环境", "音频回调"]
    paths = [entry.parent / f for f in root["environment_files"].values()]
    initial = [path.read_bytes() for path in paths]
    draft["subcomponents"][0]["name"] = "更新模型"
    manager.put("test", draft)
    assert [path.read_bytes() for path in paths] == initial
    doc, rev = manager.get_snapshot("test")
    assert doc["subcomponents"][0]["name"] == "更新模型"
    assert doc["graph"]["nodes"][1]["position"] == {"x": 200, "y": 0}
    paths[1].write_text(paths[1].read_text(encoding="utf-8") + "\n# 外部更新\n", encoding="utf-8")
    assert manager.get_snapshot("test")[1] != rev


def test_switch_only_changes_selected_graph(tmp_path):
    manager = ProjectManager(tmp_path)
    manager.create("test")
    draft = read(EXAMPLE)
    other = draft["environments"][0]["settings"]["graph"]
    other["nodes"][1]["position"] = {"x": -80, "y": 250}
    other["connections"][0]["to"] = "amp:old"
    manager.put("test", draft)
    entry = manager.project_dir("test") / "project.yaml"
    root = read(entry)
    root["active_environment"] = "音频回调"
    entry.write_text(yaml.safe_dump(root, allow_unicode=True), encoding="utf-8")
    project = ProjectLoader().load(entry)
    assert "source" in project.graph.nodes
    doc = manager.get_document("test")
    assert doc["graph"]["nodes"][1]["position"]["x"] == -80
    assert doc["environments"][0]["settings"]["graph"]["nodes"][2]["position"]["x"] == 665
    assert doc["graph"]["connections"][0]["to"] == "amp:old"
    model = entry.parent / root["imports"][0]
    baseline = model.read_bytes()
    doc["graph"]["nodes"][1]["position"]["x"] = 123
    manager.put("test", doc)
    assert model.read_bytes() == baseline
    assert manager.get_document("test")["graph"]["nodes"][1]["position"]["x"] == 123


def test_invalid_catalog(tmp_path):
    root = {"active_environment": "一", "environment_files": {"一": "../other.yaml"}}
    with pytest.raises(ValueError, match="本工程"):
        read_environments(root, tmp_path / "project.yaml")
    with pytest.raises(ValueError, match="不能同时"):
        read_environments(dict(root, graph={}), tmp_path / "project.yaml")
    with pytest.raises(ValueError, match="活动环境"):
        read_environments(dict(root, active_environment="无"), tmp_path / "project.yaml")
