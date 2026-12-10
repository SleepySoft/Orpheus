"""历史测试显式装载自己的组件快照。"""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
COMPONENTS = ROOT / "recycled/baf/components"


def component_manifest(name):
    private = COMPONENTS / name / "component.yaml"
    return private if private.is_file() else ROOT / "components/orpheus/builtin" / name / "component.yaml"


def load_snapshot(registry):
    for path in sorted(COMPONENTS.glob("*/component.yaml")):
        registry.add_manifest(path)
