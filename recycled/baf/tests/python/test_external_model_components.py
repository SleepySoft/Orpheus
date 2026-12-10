"""外部模型结构参考的组件覆盖。"""

from __future__ import annotations

from pathlib import Path

from orpheus_core.compiler import GraphCompiler
from orpheus_core.project import ProjectLoader
from orpheus_core.registry import Registry
from archived_components import load_snapshot
from orpheus_core.subgraph import flatten_project

ROOT = Path(__file__).resolve().parents[4]
EXAMPLE = ROOT / "recycled" / "baf" / "examples" / "external_model_structural_reference" / "project.yaml"


def test_external_components_compile() -> None:
    """完整工程所需的专用组件均进入编译执行计划。"""
    registry = Registry()
    registry.add_search_path(ROOT / "components")
    registry.scan(); load_snapshot(registry)
    project = flatten_project(ProjectLoader(registry, package_root=ROOT / "recycled/baf").load(EXAMPLE))
    plan = GraphCompiler(registry).compile(project)
    comps = {cfg["component"] for cfg in plan.node_configs.values()}
    for cid in (
        "orpheus.builtin.gain_ramper",
        "orpheus.builtin.iir_bank",
        "orpheus.builtin.sleeping_beauty",
        "orpheus.builtin.input_mixer_3d",
        "orpheus.builtin.piecewise_soft_clipper",
        "orpheus.builtin.fir",
    ):
        assert cid in comps, f"missing {cid}"
