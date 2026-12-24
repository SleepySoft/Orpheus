"""通用库与项目私有组件的边界，以及目录示例的可移植性。"""
from pathlib import Path
import shutil

from orpheus_core.compiler import GraphCompiler
from orpheus_core.distill_topology import PLACEHOLDER_COMPONENT, map_block
from orpheus_core.project import ProjectLoader
from orpheus_core.registry import Registry
from orpheus_core.subgraph import flatten_project

ROOT = Path(__file__).resolve().parents[2]







def test_public_catalog_metadata_and_readmes_cover_declared_parameters():
    import yaml
    from orpheus_core.server.app import _component_to_dict
    registry = Registry([ROOT / "components"])
    registry.scan()
    plan = yaml.safe_load((ROOT / "docs/HOW/reference/component-library-plan.yaml").read_text(encoding="utf-8"))
    for item in plan["components"]:
        info = registry.get(item["id"])
        if item["decision"] == "迁出":
            assert info is None
            continue
        assert info is not None
        if item["decision"] == "兼容":
            assert info.manifest["ui_hidden"] is True
            continue
        catalog = _component_to_dict(info)
        assert catalog["category"] == item["category"]
        assert catalog["order"] == item["order"]
        assert catalog["palette_level"] == ("advanced" if item["visibility"] == "高级" else "common")
        readme = (info.root_dir / "README.md").read_text(encoding="utf-8")
        assert readme.startswith("# ")
        assert "\ufffd" not in readme and "???" not in readme
        for parameter in info.manifest.get("parameters", []):
            assert f'`{parameter["id"]}`' in readme, (info.id, parameter["id"])


def test_unknown_component_name_is_not_guessed_as_a_builtin():
    registry = Registry([ROOT / "components"])
    installed = registry.scan()
    assert "orpheus.builtin.matrix_mul" in installed
    assert "orpheus.builtin.gain_ramper" in installed
    assert map_block("UnknownUniqueProcessor") == PLACEHOLDER_COMPONENT
