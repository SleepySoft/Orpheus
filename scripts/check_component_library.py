"""检查公共库完整性以及正式工作区、示例的全部组件引用。"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "orpheus_core"))

from orpheus_core.component_codegen import check_generated
from orpheus_core.project import ProjectLoader
from orpheus_core.registry import Registry


def inspect_project(path: Path, registry: Registry, package_root: Path) -> dict:
    result = {"project": str(path), "errors": []}
    try:
        project = ProjectLoader(registry, package_root=package_root).load(path)
        local_ids = {sub.id for sub in project.subcomponents}
        scopes = [("主图", project.graph), *((sub.id, sub.graph) for sub in project.subcomponents)]
        references = 0
        for scope, graph in scopes:
            for node in graph.nodes.values():
                references += 1
                component = node.component.removeprefix("sub:")
                if component not in local_ids and project.registry.get(component) is None:
                    result["errors"].append(f"{scope}/{node.id}：组件未导入 {node.component}")
        # 包括未实例化的共享定义，不以主图当前可达性掩盖悬空引用。
        for info in project.registry.list_components():
            if info.manifest_path not in project.component_manifests:
                continue
            if (info.root_dir / "generated/component_codegen.json").is_file():
                try:
                    check_generated(info.manifest_path)
                except Exception as error:
                    result["errors"].append(f"{info.id}：{error}")
            for relative in info.manifest.get("sources", []):
                if not (info.root_dir / relative).is_file():
                    result["errors"].append(f"{info.id}：缺少源码 {relative}")
        result.update({"references": references, "definitions": len(project.subcomponents)})
    except Exception as error:
        result["errors"].append(str(error))
    return result


def inspect_library(root: Path = ROOT) -> dict:
    registry = Registry([root / "components"])
    infos = registry.scan()
    errors = []
    manifests = set((root / "components").rglob("component.yaml"))
    loaded = {info.manifest_path for info in infos.values()}
    for skipped in sorted(manifests - loaded):
        errors.append(f"manifest未被成功载入：{skipped}")
    for info in infos.values():
        readme = info.root_dir / "README.md"
        if not readme.is_file():
            errors.append(f"{info.id}：缺少README")
            continue
        text = readme.read_text(encoding="utf-8")
        for parameter in info.manifest.get("parameters", []):
            if f'`{parameter["id"]}`' not in text:
                errors.append(f"{info.id}：README未说明参数 {parameter['id']}")
        if info.package_type == "source" and not info.manifest.get("execution", {}).get("none"):
            try:
                check_generated(info.manifest_path)
            except Exception as error:
                errors.append(f"{info.id}：{error}")
        if not info.manifest.get("ui_hidden") and (
            info.manifest.get("palette_level") not in {"common", "advanced"}
            or info.manifest.get("order", 0) <= 0
        ):
            errors.append(f"{info.id}：缺少组件库展示层级或顺序")
    projects = []
    workspace = root / "workspace"
    if workspace.exists():
        for entry in sorted(workspace.rglob("project.yaml")):
            if any(part in {"generated", "recycled", "analysis", "build", ".git"}
                   for part in entry.relative_to(workspace).parts):
                continue
            projects.append(inspect_project(entry, registry, workspace))
    examples = root / "examples"
    if examples.exists():
        entries = [*examples.glob("*.yaml"), *(p / "project.yaml" for p in examples.iterdir()
                   if p.is_dir() and (p / "project.yaml").is_file())]
        for entry in sorted(entries):
            projects.append(inspect_project(entry, registry, entry.parent))
    return {"components": len(infos), "library_errors": errors, "projects": projects,
            "passed": not errors and all(not p["errors"] for p in projects)}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="输出完整JSON报告")
    args = parser.parse_args()
    report = inspect_library()
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(f"公共manifest {report['components']}；正式工程/示例 {len(report['projects'])}")
        for error in report["library_errors"]:
            print("库错误：", error)
        for project in report["projects"]:
            print(("通过：" if not project["errors"] else "失败：") + project["project"])
            for error in project["errors"]:
                print("  " + error)
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
