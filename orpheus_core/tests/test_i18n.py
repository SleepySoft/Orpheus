"""组件元数据/文档本地化解析与接口行为。"""
from __future__ import annotations

import re
import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from fastapi.testclient import TestClient

from orpheus_core.i18n import (
    apply_component_locale, is_default_language, language_candidates, localize_component_dict,
    localized_component_sidecar, localized_readme_path, normalize_language, resolve_suffixed_file,
)
from orpheus_core.server.app import create_app, _component_to_dict
from orpheus_core.registry import Registry

ROOT = Path(__file__).resolve().parents[2]


def test_language_candidates_and_normalization():
    assert normalize_language("en_US") == "en-US"
    assert language_candidates("en-US") == ["en-US", "en"]
    assert language_candidates("zh-Hant-TW") == ["zh-Hant-TW", "zh-Hant", "zh"]
    assert language_candidates("") == []
    assert is_default_language(None) and is_default_language("zh-CN") and is_default_language("zh")
    assert not is_default_language("en")


def test_resolve_suffixed_file_falls_back_by_language(tmp_path: Path):
    (tmp_path / "README.md").write_text("默认", encoding="utf-8")
    (tmp_path / "README.en.md").write_text("English", encoding="utf-8")
    (tmp_path / "component.en.yaml").write_text("name: Gain\n", encoding="utf-8")
    assert resolve_suffixed_file(tmp_path, "README", ".md", "en-US").name == "README.en.md"
    assert resolve_suffixed_file(tmp_path, "README", ".md", "en").name == "README.en.md"
    assert resolve_suffixed_file(tmp_path, "README", ".md", "fr") is None
    assert localized_component_sidecar(tmp_path, "en-GB").name == "component.en.yaml"
    assert localized_component_sidecar(tmp_path, "fr") is None
    assert localized_readme_path(tmp_path, "en-US").name == "README.en.md"
    assert localized_readme_path(tmp_path, "fr").name == "README.md"
    assert localized_readme_path(tmp_path, "zh-CN").name == "README.md"


def test_apply_component_locale_overrides_display_fields():
    data = {
        "name": "增益", "category": "增益与动态", "description": "原始说明",
        "ports": [{"id": "in", "name": "输入"}],
        "parameters": [
            {"id": "gain_db", "name": "增益"},
            {"id": "type", "name": "类型", "options": [{"value": "lowpass", "label": "低通"}]},
        ],
        "bulk_slots": [{"id": "gain_db", "name": "增益"}],
    }
    overlay = {
        "name": "Gain", "category": "Gain & Dynamics", "description": "English description",
        "ports": {"in": {"name": "Input"}},
        "parameters": {
            "gain_db": {"name": "Gain", "description": "Gain in dB"},
            "type": {"name": "Type", "options": {"lowpass": "Low-pass"}},
        },
    }
    result = apply_component_locale(data, overlay)
    assert result["name"] == "Gain"
    assert result["category"] == "Gain & Dynamics"
    assert result["description"] == "English description"
    assert result["ports"][0]["name"] == "Input"
    assert result["parameters"][0] == {"id": "gain_db", "name": "Gain", "description": "Gain in dB"}
    assert result["parameters"][1]["options"][0]["label"] == "Low-pass"
    assert result["bulk_slots"][0]["name"] == "Gain"


def test_localize_component_dict_returns_base_for_default_or_missing(tmp_path: Path):
    (tmp_path / "component.en.yaml").write_text(
        yaml.safe_dump({"name": "Gain"}, allow_unicode=True), encoding="utf-8")
    info = SimpleNamespace(root_dir=tmp_path)
    base = {"name": "增益"}
    assert localize_component_dict(info, base, None) is base
    assert localize_component_dict(info, base, "zh-CN") is base
    assert localize_component_dict(info, base, "fr") is base
    localized = localize_component_dict(info, base, "en-US")
    assert localized == {"name": "Gain"}
    assert base == {"name": "增益"}


def test_component_api_localizes_metadata_resources_and_readme(tmp_path: Path):
    package = tmp_path / "components/orpheus/builtin/gain"
    shutil.copytree(ROOT / "components/orpheus/builtin/gain", package)
    with TestClient(create_app(tmp_path)) as client:
        default = client.get("/api/components").json()[0]
        assert default["name"] == "增益"
        assert default["category_key"] == "增益与动态"
        english = client.get("/api/components", params={"lang": "en-US"}).json()[0]
        assert english["name"] == "Gain"
        assert english["category"] == "Gain & Dynamics"
        assert english["category_key"] == "增益与动态"
        assert english["description"].startswith("Audio gain processing")
        gain_db = next(item for item in english["parameters"] if item["id"] == "gain_db")
        assert gain_db["name"] == "Gain"

        resources = client.get("/api/components/orpheus.builtin.gain/resources",
                               params={"lang": "en"}).json()
        assert resources["name"] == "Gain"
        assert resources["description"].startswith("Audio gain processing")
        paths = {item["path"] for item in resources["files"]}
        assert {"README.md", "README.en.md", "component.en.yaml"} <= paths

        zh_readme = client.get("/api/components/orpheus.builtin.gain/readme")
        en_readme = client.get("/api/components/orpheus.builtin.gain/readme", params={"lang": "en-US"})
        assert zh_readme.status_code == en_readme.status_code == 200
        assert "组件 ID" in zh_readme.text
        assert "Component ID" in en_readme.text
        fallback = client.get("/api/components/orpheus.builtin.gain/readme", params={"lang": "fr"})
        assert fallback.text == zh_readme.text


def test_builtin_components_have_english_metadata_and_docs():
    registry = Registry([ROOT / "components"])
    registry.scan()
    builtins = [info for info in registry.list_components() if info.id.startswith("orpheus.builtin.")]
    assert len(builtins) >= 100
    for info in builtins:
        assert (info.root_dir / "component.en.yaml").is_file(), info.id
        assert (info.root_dir / "README.en.md").is_file(), info.id
        sidecar = yaml.safe_load((info.root_dir / "component.en.yaml").read_text(encoding="utf-8"))
        assert sidecar.get("name") and sidecar.get("description"), info.id
        assert localized_readme_path(info.root_dir, "en").name == "README.en.md"
        localized = _component_to_dict(info, lang="en")
        assert localized["name"] == sidecar["name"]
        assert localized["category_key"] == info.manifest.get("category")

def test_locale_sidecar_does_not_change_build_hash(tmp_path: Path):
    from orpheus_core import build_state
    package = tmp_path / "components/orpheus/builtin/gain"
    shutil.copytree(ROOT / "components/orpheus/builtin/gain", package)
    sidecar = package / "component.en.yaml"
    if sidecar.exists():
        sidecar.unlink()
    registry = Registry([tmp_path / "components"])
    registry.scan()
    info = registry.get("orpheus.builtin.gain")
    before = build_state.inputs(info, tmp_path, tmp_path / "build")["hash"]
    sidecar.write_text("name: Gain\n", encoding="utf-8")
    after = build_state.inputs(info, tmp_path, tmp_path / "build")["hash"]
    assert after == before

def test_apply_component_locale_supports_list_options_and_unit():
    data = {
        "name": "增益", "description": "",
        "parameters": [
            {"id": "mode", "name": "模式", "options": [{"value": "a", "label": "甲"}, {"value": "b", "label": "乙"}]},
            {"id": "remaining", "name": "剩余", "unit": "块"},
        ],
    }
    overlay = {
        "parameters": {
            "mode": {"name": "Mode", "options": [{"value": "a", "label": "Alpha"}, {"value": "b", "label": "Beta"}]},
            "remaining": {"unit": "blocks"},
        },
    }
    result = apply_component_locale(data, overlay)
    assert [item["label"] for item in result["parameters"][0]["options"]] == ["Alpha", "Beta"]
    assert result["parameters"][1]["unit"] == "blocks"
    # 原地字典被更新，调用方需先用 localize_component_dict 复制；这里验证返回同一对象
    assert result is data


def test_adding_language_needs_only_sidecar_files(tmp_path: Path):
    package = tmp_path / "components/orpheus/builtin/gain"
    shutil.copytree(ROOT / "components/orpheus/builtin/gain", package)
    (package / "component.fr.yaml").write_text(yaml.safe_dump({
        "name": "Gain (FR)",
        "category": "Gain & Dynamique",
        "description": "Description fran\u00e7aise",
        "parameters": {"gain_db": {"name": "Gain (FR)", "description": "Gain en dB"}},
    }, allow_unicode=True, sort_keys=False), encoding="utf-8")
    (package / "README.fr.md").write_text("# Gain (FR)\n\nDocument fran\u00e7ais.\n", encoding="utf-8")
    with TestClient(create_app(tmp_path)) as client:
        french = client.get("/api/components", params={"lang": "fr-CA"}).json()[0]
        assert french["name"] == "Gain (FR)"
        assert french["description"] == "Description fran\u00e7aise"
        assert french["category_key"] == "增益与动态"
        gain_db = next(item for item in french["parameters"] if item["id"] == "gain_db")
        assert gain_db["name"] == "Gain (FR)"
        readme = client.get("/api/components/orpheus.builtin.gain/readme", params={"lang": "fr-FR"})
        assert readme.status_code == 200 and "Document fran\u00e7ais" in readme.text
        resources = client.get("/api/components/orpheus.builtin.gain/resources", params={"lang": "fr"})
        assert resources.json()["name"] == "Gain (FR)"
        assert {"README.fr.md", "component.fr.yaml"} <= {item["path"] for item in resources.json()["files"]}
        # 默认语言始终使用原始清单，不被其他语言覆盖
        chinese = client.get("/api/components").json()[0]
        assert chinese["name"] == "增益"
        assert chinese["description"] != "Description fran\u00e7aise"


def test_project_component_api_localizes_local_definition(tmp_path: Path):
    project_dir = tmp_path / "workspace" / "demo"
    component_dir = project_dir / "components" / "local"
    component_dir.mkdir(parents=True)
    manifest = {
        "id": "test.local", "name": "\u672c\u5730\u7ec4\u4ef6", "category": "\u9ad8\u7ea7/\u6d4b\u8bd5",
        "version": "1.0.0", "abi_version": 1, "package_type": "source",
        "description": "\u672c\u5730\u8bf4\u660e",
        "ports": [
            {"id": "in", "direction": "input", "type": "audio", "channels": 1, "name": "\u8f93\u5165"},
            {"id": "out", "direction": "output", "type": "audio", "channels": 1, "name": "\u8f93\u51fa"},
        ],
        "parameters": [{"id": "gain", "name": "\u589e\u76ca", "type": "float", "default": 0.0}],
        "execution": {"sample_rate_independent": True, "realtime_safe": True},
    }
    (component_dir / "component.yaml").write_text(yaml.safe_dump(manifest, allow_unicode=True, sort_keys=False), encoding="utf-8")
    (component_dir / "README.md").write_text("# \u672c\u5730\u7ec4\u4ef6\n", encoding="utf-8")
    (component_dir / "component.en.yaml").write_text(yaml.safe_dump({
        "name": "Local Component", "category": "Advanced/Test",
        "description": "Localized local component",
        "ports": {"in": {"name": "Input", "description": "Audio input"}},
        "parameters": {"gain": {"name": "Gain", "description": "Gain value"}},
    }, allow_unicode=True, sort_keys=False), encoding="utf-8")
    (component_dir / "README.en.md").write_text("# Local Component\n\nEnglish local doc.\n", encoding="utf-8")
    (project_dir / "project.yaml").write_text(yaml.safe_dump({
        "version": "1.0.0",
        "imports": ["components/local/component.yaml"],
        "graph": {
            "nodes": [{"id": "local", "component": "test.local", "params": {}}],
            "connections": [],
        },
    }, allow_unicode=True, sort_keys=False), encoding="utf-8")
    with TestClient(create_app(tmp_path)) as client:
        english = client.get("/api/projects/demo/components", params={"lang": "en-US"})
        assert english.status_code == 200
        item = next(component for component in english.json() if component["id"] == "test.local")
        assert item["name"] == "Local Component"
        assert item["description"] == "Localized local component"
        assert item["category_key"] == "\u9ad8\u7ea7/\u6d4b\u8bd5"
        readme = client.get("/api/projects/demo/components/test.local/readme", params={"lang": "en"})
        assert readme.status_code == 200 and "English local doc" in readme.text
        resources = client.get("/api/projects/demo/components/test.local/resources", params={"lang": "en"})
        assert resources.status_code == 200
        assert resources.json()["name"] == "Local Component"
        paths = {entry["path"] for entry in resources.json()["files"]}
        assert {"README.md", "README.en.md", "component.en.yaml"} <= paths
        english_file = client.get("/api/projects/demo/components/test.local/resources",
                                  params={"lang": "en", "file": "README.en.md"})
        assert english_file.status_code == 200 and "English local doc" in english_file.json()["content"]
        chinese = client.get("/api/projects/demo/components")
        item_zh = next(component for component in chinese.json() if component["id"] == "test.local")
        assert item_zh["name"] == "\u672c\u5730\u7ec4\u4ef6"


def test_builtin_english_docs_and_sidecars_are_fully_english():
    han = re.compile(r"[\u4e00-\u9fff]")
    registry = Registry([ROOT / "components"])
    registry.scan()
    builtins = [info for info in registry.list_components() if info.id.startswith("orpheus.builtin.")]
    index_text = (ROOT / "components/orpheus/builtin/README.en.md").read_text(encoding="utf-8")
    for info in builtins:
        sidecar_text = (info.root_dir / "component.en.yaml").read_text(encoding="utf-8")
        readme_text = (info.root_dir / "README.en.md").read_text(encoding="utf-8")
        assert not han.search(sidecar_text), info.id
        assert not han.search(readme_text), info.id
        assert f"{info.root_dir.name}/README.en.md" in index_text, info.id
        sidecar = yaml.safe_load(sidecar_text)
        assert isinstance(sidecar, dict) and isinstance(sidecar.get("name"), str), info.id
