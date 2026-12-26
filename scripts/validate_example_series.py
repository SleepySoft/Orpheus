"""在独立临时工作区验证正式示例及配方，不访问用户 workspace。"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import shutil
import tempfile

import yaml

from orpheus_core.compiler import GraphCompiler
from orpheus_core.generator import CodeGenerator
from orpheus_core.project import ProjectLoader
from orpheus_core.registry import Registry
from orpheus_core.server.manager import ProjectManager
from orpheus_core.subgraph import flatten_project

ROOT = Path(__file__).resolve().parents[1]


def validate(*, generate=False, only=None):
    catalog = json.loads((ROOT / "examples/catalog.json").read_text(encoding="utf-8"))
    registry = Registry([ROOT / "components"])
    registry.scan()
    failures, records = [], []
    with tempfile.TemporaryDirectory(prefix="orpheus-examples-") as temporary:
        sandbox = Path(temporary)
        # 复制推荐目录，随后只从 workspace 中加载；避免依赖原 examples 中的相对路径。
        for series in catalog["series"]:
            shutil.copytree(ROOT / "examples" / series["id"], sandbox / "examples" / series["id"])
        manager = ProjectManager(sandbox, registry)
        assert manager.list_examples() == [s["id"] for s in catalog["series"]]
        for series in catalog["series"]:
            if only and not series["id"].startswith(only):
                continue
            try:
                manager.create(series["id"], from_example=series["id"])
            except Exception as error:
                failures.append((series["id"], "import", str(error)))
                continue
            directory = sandbox / "workspace" / series["id"]
            used_manifests=set()
            for case in series["cases"]:
                key = series["id"] + "/" + case["file"]
                try:
                    project = ProjectLoader(registry).load(directory / case["file"])
                    local = project.registry or registry
                    used_manifests.update(info.manifest_path.resolve() for info in local.list_components()
                                          if info.manifest_path.resolve().is_relative_to(directory.resolve()))
                    flat = flatten_project(project, local)
                    components = {node.component for g in [project.graph, *[sub.graph for sub in project.subcomponents]] for node in g.nodes.values()}
                    for node in flat.graph.nodes.values():
                        manifest = local.get(node.component).manifest
                        components.add(node.component)
                        interfaces = manifest.get("interfaces", {})
                        declared = set(interfaces) | {p.get("key", p.get("id", p.get("name"))) for p in manifest.get("parameters", [])}
                        unknown = set(node.params) - declared
                        assert not unknown, f"{node.id} 未声明参数：{sorted(unknown)}"
                        # 检查源素材，输出文件不需要预先存在。
                        if node.component.rsplit(".", 1)[-1] in ("wav_in", "mp3_in"):
                            asset = (directory / node.params["file_path"]).resolve()
                            assert asset.is_relative_to(directory.resolve()) and asset.is_file(), f"素材不完整：{asset}"
                    # 显式调用线不承担载荷类型转换；BULK 到纯 trigger 不能因编译通过就当成可运行。
                    for connection in flat.drive_connections:
                        source=flat.graph.nodes[connection.from_ref.node_id]
                        destination=flat.graph.nodes[connection.to_ref.node_id]
                        output=local.get(source.component).manifest["interfaces"].get(connection.from_ref.port_id,{})
                        input=local.get(destination.component).manifest["interfaces"].get(connection.to_ref.port_id,{})
                        assert not (output.get("type") != "trigger" and input.get("type")=="trigger"), \
                            f"载荷出口不能伪装为纯触发：{connection.from_ref} → {connection.to_ref}"
                    # 目录入口逐个选择环境，保留旧配方的多平台验证。
                    jobs = [(flat, local, target, target or "auto")
                            for target in (["win", "dsp"] if case["mode"] == "platform" else [None])]
                    if project.environment_files:
                        entry = directory / case["file"]
                        root = yaml.safe_load(entry.read_text(encoding="utf-8"))
                        jobs = []
                        for name, path in project.environment_files.items():
                            env = ProjectLoader(registry).load_document(dict(root, active_environment=name), entry)
                            jobs.append((flatten_project(env, env.registry), env.registry, None, path.stem))
                    compiled = []
                    for flat, local, target, folder in jobs:
                        for backend in ("dynamic", "generated"):
                            plan = GraphCompiler(local).compile(flat, target=target, backend=backend)
                            if generate and backend == "generated":
                                CodeGenerator(local, ROOT).generate(plan, sandbox / "generated" / series["id"] / Path(case["file"]).stem / folder)
                            compiled.append(f"{target or plan.target}/{backend}")
                    records.append(dict(case=key, components=sorted(components), compile=compiled))
                    print("OK", key, flush=True)
                except Exception as error:
                    failures.append((key, "compile", str(error)))
                    print("FAIL", key, str(error), flush=True)
            declared={p.resolve() for p in (directory/"components").rglob("component.yaml")}
            unused=sorted(str(p.relative_to(directory.resolve())) for p in declared-used_manifests)
            if unused:
                failures.append((series["id"],"unused_components",unused))
                print("FAIL",series["id"],"未引用的本地组件",unused,flush=True)
    report = dict(cases=records, failures=failures,
                  builtin_components=sorted({c for r in records for c in r["components"] if c.startswith("orpheus.builtin.")}))
    output = ROOT / "build/example-series-validation.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"通过 {len(records)}，失败 {len(failures)}；引用内置组件 {len(report['builtin_components'])}；报告 {output}")
    for failure in failures:
        print(failure)
    return report


def write_coverage(report):
    """把实际可加载/编译的配方关联到矩阵，不把引用数称为行为验证率。"""
    path=ROOT/"docs/HOW/reference/example-series-coverage.md"
    original=path.read_text(encoding="utf-8")
    preferred={"trigger_divider":"09_control_envelope/recipe_relay.yaml",
               "fir_bank":"02_system_equalizer/recipe_fir_banks.yaml",
               "iir_bank":"02_system_equalizer/recipe_iir_channels.yaml"}
    output=[]
    for line in original.splitlines():
        if line.startswith("| 组件 |"):
            line="| 组件 | 中文功能名 | 系列 | 层次 | 教学特点或保留理由 | 实际配方 |"
        elif line=="|---|---|---|---|---|":
            line="|---|---|---|---|---|---|"
        match=re.match(r"\| \[([a-z0-9_]+)\]\(",line)
        if match:
            name=match[1]
            cells=[s.strip() for s in line.strip("| ").split(" | ")][:5]
            candidates=[r["case"] for r in report["cases"] if "orpheus.builtin."+name in r["components"]]
            candidates.sort(key=lambda case:(not case.startswith(cells[2]), "project.yaml" not in case, case))
            if preferred.get(name) in candidates:
                candidates.remove(preferred[name]);candidates.insert(0,preferred[name])
            link=(f"[配方](../../../examples/{candidates[0]})" if candidates else "兼容回归，不增加推荐入口")
            line="| "+" | ".join(cells+[link])+" |"
        output.append(line)
    content="\n".join(output)+"\n"
    content=content.replace("# 示例系列：逐组件覆盖规划", "# 示例系列：逐组件覆盖与验证")
    start=content.index("> 配套")
    end=content.index("\n\n",start)
    content=content[:start]+"> 配套[场景设计与迁移清单](example-series-plan.md)。实际配方列由 `python scripts/validate_example_series.py --generate --write-coverage` 依据导入/展开/编译结果生成；引用覆盖与数值行为验证分开计量。"+content[end:]
    content=content.replace("新示例内容拟涉及", "新示例内容涉及")
    content=content.replace("覆盖“特点”的依据在最后一列；完成后还应追加对应配方和验证证据，不能仅凭出现在 YAML 中就标完成。",
        "教学目标和实际配方分别列出；软件执行与独立数值断言见 `orpheus_core/tests/test_example_series.py`。声卡试听、真实 Bridge 和 SPORT 上板不计入软件通过结果。")
    path.write_text(content,encoding="utf-8",newline="\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--generate", action="store_true", help="同时验证 C 工程生成")
    parser.add_argument("--only", help="仅验证指定系列编号")
    parser.add_argument("--write-coverage",action="store_true",help="全部通过后刷新逐组件矩阵的配方链接")
    args = parser.parse_args()
    report=validate(generate=args.generate, only=args.only)
    if args.write_coverage:
        if args.only or report["failures"]:
            parser.error("刷新矩阵要求完整验证通过，不可使用 --only")
        write_coverage(report)
    raise SystemExit(bool(report["failures"]))
