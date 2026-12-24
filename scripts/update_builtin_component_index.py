
"""同步内置组件 README 目录：以 manifest、编辑器分组与调试准入代码为准。"""
from __future__ import annotations

import argparse
from collections import defaultdict
from html import escape
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "orpheus_core"))

from orpheus_core.registry import Registry
from orpheus_core.source_taxonomy import source_family
from orpheus_core.task_release import _HOST_TASKS, _PCM_RELEASE_KINDS
from orpheus_core.server.debug_session import _GRAPH_COMPONENTS, _REPLAY_COMPONENTS, _SAFE_COMPONENTS
from orpheus_core.server.debug_workspace import _BUILTINS

BUILTINS = ROOT / "components/orpheus/builtin"
INDEX = BUILTINS / "README.md"
BEGIN = "<!-- BEGIN GENERATED BUILTIN CATALOG -->"
END = "<!-- END GENERATED BUILTIN CATALOG -->"
FAMILIES = {
    "beat_trigger": "节拍与触发", "test_signal": "测试信号", "file_replay": "文件回放",
    "host_data": "宿主数据入口", "hardware_audio": "硬件音频入口",
}
GROUP_ORDER = (
    *FAMILIES.values(), "输入与输出", "路由与混音", "增益与动态", "滤波与均衡",
    "延迟与重采样", "频域处理", "测量与观测", "数学与数组", "控制与平滑",
    "驱动与缓冲", "自适应与降噪", "工程与平台",
)


def md_cell(text: str) -> str:
    return escape(" ".join(text.split()), quote=False).replace("|", r"\|")


def purpose(info) -> str:
    text = " ".join(str(info.manifest.get("description") or "").split())
    first = re.split(r"[。！？]", text, maxsplit=1)[0]
    return md_cell((first[:105] + "…") if len(first) > 105 else first) or "见组件说明"


def debug_modes(info) -> str:
    if info.manifest.get("execution", {}).get("none"):
        return "声明项"
    if info.package_type == "composite":
        return "展开后检查"
    tags = []
    if info.id in _BUILTINS or info.id in _GRAPH_COMPONENTS:
        tags.append("原图")
    if info.id in _REPLAY_COMPONENTS:
        tags.append("宿主")
    if info.id in _SAFE_COMPONENTS:
        tags.append("设备/合成")
    if info.id in {"orpheus.builtin.embed_in", "orpheus.builtin.sport_tdm_in"}:
        tags.append("生成回放")
    return "、".join(tags) or "未列入"


def describe_clock(info) -> str:
    if not info.manifest.get("clock_source"):
        return "—"
    role = "根/释放根" if (info.id in _HOST_TASKS or info.id in _PCM_RELEASE_KINDS) else "根"
    return role + "；可公开 Task" if info.id == "orpheus.builtin.task_source" else role


def render_inventory(builtins: Path = BUILTINS) -> str:
    manifests = sorted(set(builtins.rglob("component.yaml")) | set(builtins.rglob("*.component.yaml")))
    if not manifests:
        raise ValueError("找不到内置组件 manifest")
    registry = Registry()
    groups = defaultdict(list)
    for file in manifests:
        info = registry.add_manifest(file)
        if not info.id.startswith("orpheus.builtin."):
            raise ValueError(f"内置目录中发现非内置 ID：{info.id}")
        readme = info.root_dir / "README.md"
        if not readme.is_file():
            raise ValueError(f"{info.id} 缺少组件 README：{readme}")
        group = FAMILIES.get(source_family(info)) or str(info.manifest.get("category") or "未分类")
        groups[group].append(info)
    infos = [info for group in groups.values() for info in group]
    hidden = sum(bool(i.manifest.get("ui_hidden")) for i in infos)
    common = sum(not i.manifest.get("ui_hidden") and i.manifest.get("palette_level", "common") == "common" for i in infos)
    advanced = sum(not i.manifest.get("ui_hidden") and i.manifest.get("palette_level") == "advanced" for i in infos)
    lines = [
        f"当前 **{len(infos)} 个内置组件**：{common} 个常用、{advanced} 个高级、{hidden} 个隐藏兼容项。",
        "可见与可新建还取决于目标平台；此页不包含项目定制组件与归档实现。",
    ]
    for category in sorted(groups, key=lambda key: (GROUP_ORDER.index(key) if key in GROUP_ORDER else len(GROUP_ORDER), key)):
        items = groups[category]
        lines.extend(("", f"### {category}（{len(items)}）", "",
                      "| 组件 README | 短 ID | 用途 | 时钟 | 调试候选 | 展示 / 平台 |",
                      "| --- | --- | --- | --- | --- | --- |"))
        for info in sorted(items, key=lambda item: (item.manifest.get("order") or 999, item.id)):
            m = info.manifest
            rel = (info.root_dir / "README.md").relative_to(builtins).as_posix()
            name = md_cell(str(m.get("name") or info.id)).replace("[", r"\[").replace("]", r"\]")
            level = ("隐藏兼容" if m.get("ui_hidden") else
                     {"common": "常用", "advanced": "高级"}.get(m.get("palette_level", "common"), "未分层"))
            platforms = "、".join(info.platforms) if info.platforms else "无平台限制"
            row = (f"[{name}]({rel})", "`" + info.id.removeprefix("orpheus.builtin.") + "`",
                   purpose(info), describe_clock(info), debug_modes(info), level + " / " + platforms)
            lines.append("| " + " | ".join(row) + " |")
    return "\n".join(lines)


def rendered_document(current: str, builtins: Path = BUILTINS) -> str:
    if current.count(BEGIN) != 1 or current.count(END) != 1:
        raise ValueError("内置组件总览缺少唯一的自动生成区域")
    intro, rest = current.split(BEGIN)
    _, ending = rest.split(END)
    return intro + BEGIN + "\n\n" + render_inventory(builtins) + "\n\n" + END + ending


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="刷新内置组件总览的自动生成表格")
    args = parser.parse_args()
    old = INDEX.read_text(encoding="utf-8")
    new = rendered_document(old)
    if old != new and not args.write:
        print("内置组件总览未同步；请运行 python scripts/update_builtin_component_index.py --write", file=sys.stderr)
        return 1
    if old != new:
        INDEX.write_text(new, encoding="utf-8", newline="\n")
    print("内置组件索引与 manifest、README 和调试候选清单一致")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
