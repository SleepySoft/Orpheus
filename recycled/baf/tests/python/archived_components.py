"""历史测试显式装载自己的组件快照。"""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
COMPONENTS = ROOT / "recycled/baf/components"


def component_manifest(name):
    private = COMPONENTS / name / "component.yaml"
    if private.is_file():
        return private
    recent = ROOT / "recycled/component-library-2026-12/components" / name / "component.yaml"
    return recent if recent.is_file() else ROOT / "components/orpheus/builtin" / name / "component.yaml"


def load_snapshot(registry):
    roots = [COMPONENTS, ROOT / "recycled/component-library-2026-12/components"]
    for root in roots:
        for path in sorted(root.glob("*/component.yaml")):
            registry.add_manifest(path)
