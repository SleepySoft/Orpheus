"""通用库与项目私有组件的边界，以及目录示例的可移植性。"""
from pathlib import Path
import shutil

from orpheus_core.compiler import GraphCompiler
from orpheus_core.distill_topology import PLACEHOLDER_COMPONENT, map_block
from orpheus_core.project import ProjectLoader
from orpheus_core.registry import Registry
from orpheus_core.subgraph import flatten_project

ROOT = Path(__file__).resolve().parents[2]
PRIVATE_IDS = {f"orpheus.builtin.{name}" for name in (
    "indexed_tone", "level_tracker", "slc_matrix_mul", "sequence_envelope_state",
    "piecewise_soft_clipper", "sleeping_beauty", "input_mixer_3d", "rnc_mimo_nlms",
    "indexed_gain", "fade", "psd", "spectral_reduce", "anc_fxlms",
)}


def test_project_components_are_absent_from_global_registry():
    registry = Registry([ROOT / "components"])
    installed = registry.scan()
    assert PRIVATE_IDS.isdisjoint(installed)
    assert {"orpheus.builtin.matrix_mul", "orpheus.builtin.gain_ramper",
            "orpheus.builtin.bulk_math", "orpheus.builtin.rfft"} <= installed.keys()
    for block in ("SleepingBeauty", "SlcMatrixMul", "InputMixer3D", "SpatialFader", "Fade", "PSD"):
        assert map_block(block) == PLACEHOLDER_COMPONENT


def test_headphone_example_carries_its_private_component(tmp_path):
    destination = tmp_path / "headphone"
    shutil.copytree(ROOT / "examples/recycled/legacy-2026-12/headphone_music_player", destination)
    registry = Registry([ROOT / "components"])
    registry.scan()
    project = ProjectLoader(registry).load(destination)
    info = project.registry.get("orpheus.builtin.sleeping_beauty")
    assert info.root_dir.is_relative_to(destination)
    assert registry.get(info.id) is None
    plan = GraphCompiler(project.registry).compile(flatten_project(project))
    assert plan.node_configs["loudness"]["component"] == info.id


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
