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
)}


def test_project_components_are_absent_from_global_registry():
    registry = Registry([ROOT / "components"])
    installed = registry.scan()
    assert PRIVATE_IDS.isdisjoint(installed)
    assert {"orpheus.builtin.matrix_mul", "orpheus.builtin.gain_ramper",
            "orpheus.builtin.bulk_math", "orpheus.builtin.rfft"} <= installed.keys()
    for block in ("SleepingBeauty", "SlcMatrixMul", "InputMixer3D"):
        assert map_block(block) == PLACEHOLDER_COMPONENT


def test_headphone_example_carries_its_private_component(tmp_path):
    destination = tmp_path / "headphone"
    shutil.copytree(ROOT / "examples/headphone_music_player", destination)
    registry = Registry([ROOT / "components"])
    registry.scan()
    project = ProjectLoader(registry).load(destination)
    info = project.registry.get("orpheus.builtin.sleeping_beauty")
    assert info.root_dir.is_relative_to(destination)
    assert registry.get(info.id) is None
    plan = GraphCompiler(project.registry).compile(flatten_project(project))
    assert plan.node_configs["loudness"]["component"] == info.id
