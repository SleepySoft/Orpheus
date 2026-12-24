"""参数控件名的校验边界：内置白名单放宽为标识符格式，可插拔 UI 控件名合法存在。

widget 是纯 UI 提示，编译 / plan / 代码生成均不消费；未知控件名由 UI 回退到
类型推断，因此后端只拒绝非法标识符，不再维护控件白名单。
"""

import shutil
import uuid
from pathlib import Path

import pytest
import yaml

from orpheus_core.component_definition import (
    ComponentDefinitionError,
    load_component_definition,
    normalize_component_definition,
)

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def package():
    # 测试产物保留在仓库内，避免依赖系统临时目录。
    root = ROOT / "build" / f"参数控件测试_{uuid.uuid4().hex}"
    root.mkdir(parents=True)
    yield root
    shutil.rmtree(root)


@pytest.fixture
def raw():
    return {
        "id": "test.pilot", "name": "测试组件", "version": "1.0.0", "abi_version": 7,
        "interfaces": {
            "in": {"direction": "input", "type": "audio", "sample_format": "f32",
                   "channels": 2, "process": True},
            "out": {"direction": "output", "type": "audio", "channels": 2,
                    "drive_port_no": 1, "drive_divide": 2},
            "mode": {"name": "方向", "type": "int", "default": 0, "range": [0, 1],
                     "update_policy": "restart_required"},
        },
    }


def _roundtrip(package, raw):
    path = package / "component.yaml"
    path.write_text(yaml.safe_dump(raw, allow_unicode=True, sort_keys=False), encoding="utf-8", newline="\n")
    return load_component_definition(path)


def test_builtin_widget_names_still_accepted(package, raw):
    raw["interfaces"]["mode"]["widget"] = "select"
    view = normalize_component_definition(_roundtrip(package, raw))
    assert view["parameters"][0]["widget"] == "select"


def test_pluggable_widget_name_accepted_without_backend_whitelist(package, raw):
    raw["interfaces"]["mode"]["widget"] = "segmented"
    raw["interfaces"]["mode"]["options"] = [{"value": 0, "label": "宿主输入"}, {"value": 1, "label": "宿主输出"}]
    view = normalize_component_definition(_roundtrip(package, raw))
    mode = view["parameters"][0]
    assert mode["widget"] == "segmented"
    assert mode["options"] == [{"value": 0, "label": "宿主输入"}, {"value": 1, "label": "宿主输出"}]


@pytest.mark.parametrize("bad", ["Segmented", "my-widget", "n select", "9patch", ""])
def test_widget_name_must_be_lowercase_identifier(package, raw, bad):
    raw["interfaces"]["mode"]["widget"] = bad
    with pytest.raises(ComponentDefinitionError, match="参数控件名"):
        normalize_component_definition(_roundtrip(package, raw))
