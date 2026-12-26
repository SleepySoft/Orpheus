"""模型工程的环境文件。编辑器和运行时继续使用已展开的工程文档。"""
from __future__ import annotations

from copy import deepcopy
from pathlib import Path
import re
from uuid import uuid4

import yaml

from .layout import save_document, write_yaml_if_changed

# 只有环境能持有这些字段。工程资源、共享模型和组件导入始终在工程级维护。
FIELDS = (
    "graph", "sample_rate", "block_size", "buffer_size", "double_bank", "target", "tasks",
    "clock_domains", "trigger_groups", "sport_bindings", "drive_connections", "control_connections",
    "task_release_routes", "model_deliveries", "workbench", "flow_mode", "bridges", "graph_parameter_slots", "algorithm_projection",
    "active_compile_config", "debug_mode",
)


def _path(owner: Path, relative: str) -> Path:
    base = (owner.parent / "environments").resolve()
    path = (owner.parent / relative).resolve()
    if (base.parent != owner.parent.resolve() or path.parent != base or path.suffix != ".yaml"
            or relative != f"environments/{path.name}"):
        raise ValueError(f"环境文件须位于本工程 environments 目录：{relative}")
    return path


def read_environments(document, owner):
    if not isinstance(document, dict) or "environment_files" not in document:
        return document, {}, {}
    if "graph" in document or "environments" in document:
        raise ValueError("环境文件与内嵌环境不能同时声明")
    doc = dict(document)
    active = doc.get("active_environment")
    files = {}
    layout = {}
    doc["environments"] = []
    entries = doc.pop("environment_files")
    if not isinstance(entries, dict) or active not in entries:
        raise ValueError("活动环境必须在环境目录中声明")
    for name, relative in entries.items():
        if not isinstance(name, str) or not name.strip() or not isinstance(relative, str):
            raise ValueError("环境名称与文件路径必须为非空文本")
        path = _path(owner, relative)
        if path in files.values():
            raise ValueError("多个环境不能共用同一个环境文件")
        files[name] = path
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or not isinstance(data.get("graph"), dict):
            raise ValueError(f"环境 {name} 缺少图")
        settings = {k: data[k] for k in FIELDS if k in data}
        if name == active:
            doc.update(settings)
            layout = data.get("layout", {})
        else:
            doc["environments"].append({"name": name, "settings": settings, "layout": data.get("layout", {})})
    doc["environment_order"] = list(entries)
    return doc, files, layout


def save_project_document(document, owner, *, existing=None, extra_node_ui=None,
                          extra_edge_labels=None, **options):
    if "models" not in document or not options.get("separate_layout", True):
        return save_document(document, owner, extra_node_ui=extra_node_ui,
                             extra_edge_labels=extra_edge_labels, **options)
    doc = deepcopy(document)
    active = doc.get("active_environment") or "默认环境"
    doc["active_environment"] = active
    saved = doc.pop("environments", [])
    if len({active, *(env["name"] for env in saved)}) != len(saved) + 1:
        raise ValueError("环境名称不能重复")
    node_ui, labels = dict(extra_node_ui or {}), dict(extra_edge_labels or {})
    layout = {"node_ui": node_ui.pop("main", {}), "edge_labels": labels.pop("main", [])}
    main = {key: doc.pop(key) for key in FIELDS if key in doc}
    pages = {active: (main, layout)}
    for entry in saved:
        pages[entry["name"]] = entry["settings"], entry.get("layout", {})
    order = dict.fromkeys([*doc.pop("environment_order", []), *pages])
    paths = {}
    existing = existing or {}
    for name in order:
        if name not in pages:
            continue
        if not name.strip():
            raise ValueError("环境名不能为空")
        old = existing.get(name)
        if old and old.parent == (owner.parent / "environments").resolve():
            path = _path(owner, "environments/" + old.name)
        else:
            slug = re.sub(r"[^\w.-]", "_", name)[:64]
            path = _path(owner, f"environments/env-{slug}.yaml")
            if path.exists() or path in paths.values():
                path = _path(owner, f"environments/env-{slug}-{uuid4().hex[:10]}.yaml")
        paths[name] = path
    for name, path in paths.items():
        settings, page_layout = pages[name]
        content = {k: settings[k] for k in FIELDS if k in settings}
        # 节点和桥位置跟随各自的图保存，避免不同环境的同名节点互相覆盖。
        ui = {k: page_layout[k] for k in ("node_ui", "edge_labels") if page_layout.get(k)}
        if ui:
            content["layout"] = ui
        write_yaml_if_changed(path, content)
    doc["environment_files"] = {name: f"environments/{path.name}" for name, path in paths.items()}
    if "file" not in doc.get("layout", {}):
        doc.pop("layout", None)
    save_document(doc, owner, extra_node_ui=node_ui, extra_edge_labels=labels, **options)
