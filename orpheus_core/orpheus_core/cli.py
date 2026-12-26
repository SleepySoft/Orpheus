"""Command-line interface for Orpheus Core."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import click
import jsonschema
import yaml

from orpheus_core.builder import BuildError, ComponentBuilder
from orpheus_core.algorithm_index import (
    AlgorithmIndexError,
    emit_structural_project,
    load_algorithm_index,
    verify_source_fingerprints,
)
from orpheus_core.compiler import Backend, CompileError, GraphCompiler
from orpheus_core.generator import CodeGenerator
from orpheus_core.project import ProjectLoader
from orpheus_core.registry import Registry
from orpheus_core.subgraph import flatten_project
from orpheus_core.validation import discover_project_files, validate_project
from orpheus_core.todos import collect_todos


@click.group()
@click.option(
    "--project-root",
    type=click.Path(exists=True, file_okay=False, path_type=Path),
    default=Path.cwd(),
)
@click.option("--package-root", type=click.Path(exists=True, file_okay=False, path_type=Path),
              help="模块引用的共同根目录，默认使用 workspace")
@click.pass_context
def cli(ctx: click.Context, project_root: Path, package_root: Path | None) -> None:
    ctx.ensure_object(dict)
    ctx.obj["project_root"] = project_root
    ctx.obj["package_root"] = package_root if package_root is not None else project_root / "workspace"


@cli.command()
@click.argument("paths", nargs=-1, required=True, type=click.Path(exists=True, path_type=Path))
@click.option("--target", "target", default=None,
              help="目标平台覆盖（auto/win/dsp/adsp21593）；缺省读工程 target 字段")
@click.option("--json", "as_json", is_flag=True, help="输出机器可读 JSON 报告")
@click.option("--no-compile", is_flag=True, help="只做 YAML/Schema/引用检查，不编译执行图")
@click.pass_context
def validate(ctx: click.Context, paths: tuple[Path, ...], target: str | None,
             as_json: bool, no_compile: bool) -> None:
    """独立校验工程 YAML，不启动 Orpheus 主进程。"""
    root = ctx.obj["project_root"]
    registry = Registry()
    registry.add_search_path(root / "components")
    registry.scan()

    project_files = discover_project_files(list(paths))
    if not project_files:
        click.echo("no project YAML files found", err=True)
        sys.exit(2)

    reports = [
        validate_project(
            project_file,
            registry,
            target=target,
            compile_graph=not no_compile,
            display_root=root,
            package_root=ctx.obj["package_root"],
        )
        for project_file in project_files
    ]

    if as_json:
        valid_count = sum(report.valid for report in reports)
        payload = {
            "summary": {
                "checked": len(reports),
                "valid": valid_count,
                "invalid": len(reports) - valid_count,
                "errors": sum(report.summary["errors"] for report in reports),
                "warnings": sum(report.summary["warnings"] for report in reports),
            },
            "projects": [report.to_dict() for report in reports],
        }
        click.echo(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        for report in reports:
            status = "PASS" if report.valid else "FAIL"
            click.echo(f"{status} {report.path}")
            for issue in sorted(report.issues, key=lambda item: (
                0 if item.severity == "error" else 1, item.stage, item.json_path, item.message
            )):
                click.echo(
                    f"  {issue.severity.upper():7s} {issue.stage:14s} "
                    f"{issue.json_path}: {issue.message}"
                )
        valid_count = sum(report.valid for report in reports)
        click.echo(
            f"summary: {valid_count}/{len(reports)} valid, "
            f"{sum(report.summary['errors'] for report in reports)} errors, "
            f"{sum(report.summary['warnings'] for report in reports)} warnings"
        )

    if any(not report.valid for report in reports):
        sys.exit(1)


@cli.command("index-validate")
@click.argument("path", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option("--source-root", type=click.Path(exists=True, file_okay=False, path_type=Path))
def index_validate(path: Path, source_root: Path | None) -> None:
    """校验完整算法索引，不生成 Orpheus 图。"""
    try:
        document = load_algorithm_index(path)
        if source_root is not None:
            verify_source_fingerprints(document, source_root)
    except Exception as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(
        f"PASS {path} definitions={len(document['definitions'])} "
        f"tasks={len(document['tasks'])} buses={len(document['buses'])} "
        f"sources={'verified' if source_root is not None else 'not-checked'}"
    )


@cli.command("index-generate")
@click.argument("path", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.argument("output", type=click.Path(path_type=Path))
def index_generate(path: Path, output: Path) -> None:
    """从算法索引生成不可误执行的递归 Orpheus 研究图。"""
    try:
        document = load_algorithm_index(path)
        emit_structural_project(document, output)
    except Exception as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(f"algorithm projection written to {output}")


@cli.command()
@click.pass_context
def scan(ctx: click.Context) -> None:
    """Scan and list available components."""
    root = ctx.obj["project_root"]
    registry = Registry()
    registry.add_search_path(root / "components")
    registry.scan()
    for info in registry.list_components():
        click.echo(f"{info.id}\t{info.version}\t{info.package_type}\t{info.root_dir}")


@cli.command()
@click.argument("paths", nargs=-1, type=click.Path(exists=True, path_type=Path))
@click.option("--check", is_flag=True, help="只报告过期/缺失的生成区，不重新生成")
@click.pass_context
def regen(ctx: click.Context, paths: tuple[Path, ...], check: bool) -> None:
    """检查并批量刷新组件代码生成区。

    扫描给定路径（缺省为内置组件库 + workspace）下全部 component.yaml，
    对生成区过期/缺失的 interfaces 格式组件重新生成；旧格式组件列出为
    不支持。加 --check 只报告不写入。"""
    from orpheus_core.component_codegen import check_generated, generate_component

    root = ctx.obj["project_root"]
    scan_roots = [Path(p) for p in paths] or [root / "components", root / "workspace"]
    manifests = []
    for scan_root in scan_roots:
        candidates = [scan_root] if scan_root.is_file() else sorted(scan_root.rglob("component.yaml"))
        manifests.extend(p for p in candidates if p.is_file())
    if not manifests:
        raise click.ClickException("未找到任何 component.yaml")

    registry = Registry([root / "components"])
    registry.scan()
    stale, fresh, legacy, failed = [], 0, [], []
    for manifest_path in manifests:
        try:
            info = registry.add_manifest(manifest_path, replace=True)
        except (ValueError, OSError, yaml.YAMLError, jsonschema.ValidationError) as exc:
            failed.append((str(manifest_path), str(exc).splitlines()[0][:160]))
            continue
        if info.package_type != "source":
            continue
        if "interfaces" not in info.manifest:
            legacy.append(info.id)
            continue
        if info.manifest.get("execution", {}).get("none"):
            continue
        try:
            check_generated(manifest_path)
            fresh += 1
            continue
        except (ValueError, OSError, yaml.YAMLError, jsonschema.ValidationError) as exc:
            pass
        if check:
            stale.append(info.id)
            continue
        try:
            generate_component(manifest_path)
            stale.append(info.id)
        except (ValueError, OSError, yaml.YAMLError, jsonschema.ValidationError) as exc:
            failed.append((info.id, str(exc).splitlines()[0][:160]))

    action = "需生成" if check else "已重新生成"
    for cid in stale:
        click.echo(f"{action}: {cid}")
    if legacy:
        click.echo("旧格式不支持生成（需迁移 interfaces）：" + "、".join(legacy))
    for path, error in failed:
        click.echo(f"失败: {path}: {error}")
    click.echo(f"合计：最新 {fresh}，{action} {len(stale)}，旧格式 {len(legacy)}，失败 {len(failed)}")
    if failed:
        raise SystemExit(1)


@cli.command()
@click.argument("project_file", type=click.Path(exists=True, path_type=Path))
@click.option("--json", "as_json", is_flag=True, help="输出机器可读 TODO 清单")
@click.option("--all", "include_done", is_flag=True, help="包含已完成 TODO")
@click.option("--check", is_flag=True, help="存在未完成 TODO 时以状态码 1 退出")
@click.pass_context
def todos(ctx: click.Context, project_file: Path, as_json: bool,
          include_done: bool, check: bool) -> None:
    """枚举主图及全部子图定义中的结构化 TODO（无需编译）。"""
    registry = Registry([ctx.obj["project_root"] / "components"])
    registry.scan()
    try:
        project = ProjectLoader(registry, package_root=ctx.obj["package_root"]).load(project_file)
        report = collect_todos(project, include_done=include_done)
    except (OSError, ValueError) as exc:
        raise click.ClickException(str(exc)) from exc
    if as_json:
        click.echo(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        click.echo(report["scope"])
        for item in report["items"]:
            click.echo(f"{item['status']:12s} {item['location']}  {item['title']}")
            for key in ("source_ref", "next_step", "acceptance", "blocker"):
                if item.get(key):
                    click.echo(f"  {key}: {item[key]}")
        click.echo(f"未完成: {report['summary']['open']}，阻塞: {report['summary']['blocked']}")
    if check and report["summary"]["open"]:
        ctx.exit(1)


@cli.command()
@click.argument("project_file", type=click.Path(exists=True, path_type=Path))
@click.option("--target", "target", default=None,
              help="目标平台覆盖（auto/win/dsp）；缺省读工程 target 字段")
@click.option("--debug/--strict", "debug_mode", default=None,
              help="临时覆盖工程调试旁路设置；缺省读工程 debug_mode 字段")
@click.option("--backend", type=click.Choice(["dynamic", "generated"]), default=None,
              help="额外验证指定执行实现；缺省只检查图和目标平台声明")
@click.option("--compile-config", default=None, help="Select a named compile macro configuration for this build only.")
@click.pass_context
def compile(ctx: click.Context, project_file: Path, target: str | None,
            debug_mode: bool | None, backend: Backend | None, compile_config: str | None) -> None:
    """Compile a project YAML into an execution plan JSON."""
    root = ctx.obj["project_root"]
    registry = Registry()
    registry.add_search_path(root / "components")
    registry.scan()

    loader = ProjectLoader(registry, package_root=ctx.obj["package_root"])
    project = loader.load(project_file)
    if compile_config is not None:
        project.extra["active_compile_config"] = compile_config
    if debug_mode is not None:
        project.debug_mode = debug_mode

    project_registry = project.registry or registry
    compiler = GraphCompiler(project_registry)
    try:
        plan = compiler.compile(flatten_project(project), target=target, backend=backend)
    except CompileError as exc:
        click.echo(f"compile error: {exc}", err=True)
        sys.exit(1)

    output = (
        project_file / "project.plan.json"
        if project_file.is_dir()
        else project_file.with_suffix(".plan.json")
    )
    with open(output, "w", encoding="utf-8") as f:
        json.dump(plan.__dict__, f, indent=2, ensure_ascii=False)
    if plan.ignored_nodes:
        click.echo(f"debug bypass ignored nodes: {', '.join(plan.ignored_nodes)}")
    for warning in plan.warnings:
        click.echo(f"警告: {warning}", err=True)
    click.echo(f"execution plan written to {output}")


def _write_new_tuning_file(path: Path, data: bytes):
    """Publish a complete file atomically without replacing any existing path."""
    import os
    import tempfile
    temp = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as dest:
            temp = Path(dest.name)
            dest.write(data)
            dest.flush()
            os.fsync(dest.fileno())
        os.link(temp, path)
    finally:
        if temp:
            temp.unlink(missing_ok=True)


@cli.command("tuning-convert")
@click.argument("input_file", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.argument("output_file", type=click.Path(dir_okay=False, path_type=Path))
@click.option("--format", "file_format", type=click.Choice(["json", "binary"]), required=True)
def tuning_convert(input_file, output_file, file_format):
    """Convert a package without selecting, applying, or reordering groups."""
    from .tuning_package import decode_package, encode_json, encode_binary
    try:
        package = decode_package(input_file.read_bytes())
        _write_new_tuning_file(output_file, (encode_json if file_format == "json" else encode_binary)(package))
    except (ValueError, OSError) as exc:
        raise click.ClickException(str(exc)) from exc


@cli.command("tuning-select")
@click.argument("input_file", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.argument("output_file", type=click.Path(dir_okay=False, path_type=Path))
@click.option("--group", "groups", multiple=True, required=True, help="Repeat to select compatible active groups.")
@click.option("--format", "file_format", type=click.Choice(["json", "binary"]), required=True)
def tuning_select(input_file, output_file, groups, file_format):
    """Split/select groups by stable ID, rejecting overlap between selected groups."""
    from .tuning_package import decode_package, select_groups, encode_json, encode_binary
    try:
        package = select_groups(decode_package(input_file.read_bytes()), groups)
        _write_new_tuning_file(output_file, (encode_json if file_format == "json" else encode_binary)(package))
    except (ValueError, OSError) as exc:
        raise click.ClickException(str(exc)) from exc


@cli.command("tuning-compose")
@click.argument("input_files", nargs=-1, required=True, type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option("--output", "output_file", required=True, type=click.Path(dir_okay=False, path_type=Path))
@click.option("--format", "file_format", type=click.Choice(["json", "binary"]), required=True)
def tuning_compose(input_files, output_file, file_format):
    """Combine equal-model packages; preserve alternative groups as distinct identities."""
    from .tuning_package import decode_package, compose_packages, encode_json, encode_binary
    try:
        package = compose_packages(decode_package(path.read_bytes()) for path in input_files)
        _write_new_tuning_file(output_file, (encode_json if file_format == "json" else encode_binary)(package))
    except (ValueError, OSError) as exc:
        raise click.ClickException(str(exc)) from exc


@cli.command("tuning-dump-convert")
@click.argument("host_plan", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.argument("dump_file", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.argument("output_file", type=click.Path(dir_okay=False, path_type=Path))
@click.option("--format", "file_format", type=click.Choice(["json", "binary"]), required=True)
def tuning_dump_convert(host_plan, dump_file, output_file, file_format):
    """Decode a numeric dump via its matching trusted host plan into a portable package."""
    from .tuning_dump import decode_runtime_dump, CAP, HEADER
    from .tuning_package import encode_json, encode_binary
    try:
        if dump_file.stat().st_size > CAP + HEADER.size:
            raise ValueError("dump exceeds size limit")
        plan = json.loads(host_plan.read_text(encoding="utf-8"))
        package = decode_runtime_dump(dump_file.read_bytes(), plan)
        _write_new_tuning_file(output_file, (encode_json if file_format == "json" else encode_binary)(package))
    except (ValueError, OSError, KeyError, TypeError) as exc:
        raise click.ClickException(str(exc)) from exc


@cli.command("tuning-inspect")
@click.argument("project_file", type=click.Path(exists=True, path_type=Path))
@click.option("--target", default=None)
@click.option("--backend", type=click.Choice(["dynamic", "generated"]), default="dynamic")
@click.option('--host-plan-output', type=click.Path(dir_okay=False, path_type=Path),
              help='Write new unmodified plan with trusted tuning_binding catalog for native cold load/dump.')
@click.pass_context
def tuning_inspect(ctx, project_file, target, backend, host_plan_output):
    """Describe concrete tuning targets and compatibility hashes without writes."""
    from .tuning_import import inspect_model
    try:
        registry = Registry([ctx.obj["project_root"] / "components"])
        registry.scan()
        project = ProjectLoader(registry, package_root=ctx.obj["package_root"]).load(project_file)
        binding = inspect_model(project, registry, target=target, backend=backend)
        result = binding.describe()
        if host_plan_output:
            _write_new_tuning_file(host_plan_output, json.dumps(binding.host_plan(), ensure_ascii=False, indent=2, allow_nan=False).encode('utf-8'))
            result['host_plan_path'] = str(host_plan_output)
        click.echo(json.dumps(result, ensure_ascii=False, indent=2))
    except (ValueError, CompileError, OSError) as exc:
        raise click.ClickException(str(exc)) from exc


@cli.command("tuning-preflight")
@click.argument("project_file", type=click.Path(exists=True, path_type=Path))
@click.argument("package_file", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option("--group", "groups", multiple=True, help="Select group IDs; default selects all.")
@click.option("--target", default=None)
@click.option("--backend", type=click.Choice(["dynamic", "generated"]), default="dynamic")
@click.option("--plan-output", type=click.Path(dir_okay=False, path_type=Path),
              help="New offline startup plan only when the selected entries support existing scalar initialization.")
@click.pass_context
def tuning_preflight(ctx, project_file, package_file, groups, target, backend, plan_output):
    """Validate either package representation; produce the same transaction plan, never live apply."""
    import os
    import tempfile
    from .tuning_import import inspect_model, preflight, startup_plan
    try:
        registry = Registry([ctx.obj["project_root"] / "components"])
        registry.scan()
        project = ProjectLoader(registry, package_root=ctx.obj["package_root"]).load(project_file)
        binding = inspect_model(project, registry, target=target, backend=backend)
        report = preflight(binding, package_file.read_bytes(), groups or None,
                           allow_runtime_discovery=not plan_output, allow_empty=not plan_output)
        if plan_output:
            plan = startup_plan(binding, report)
            contents = json.dumps(plan.__dict__, ensure_ascii=False, indent=2, allow_nan=False).encode("utf-8")
            temp = None
            try:
                with tempfile.NamedTemporaryFile(dir=plan_output.parent, delete=False) as dest:
                    temp = Path(dest.name)
                    dest.write(contents)
                    dest.flush()
                    os.fsync(dest.fileno())
                os.link(temp, plan_output)  # fail if output exists; never overwrite source/model
            finally:
                if temp:
                    temp.unlink(missing_ok=True)
            report["startup_plan_path"] = str(plan_output)
        click.echo(json.dumps(report, ensure_ascii=False, indent=2))
    except (ValueError, CompileError, OSError) as exc:
        raise click.ClickException(str(exc)) from exc


@cli.command("module-check")
@click.argument("package_dir", type=click.Path(exists=True, file_okay=False, path_type=Path))
@click.argument("component_id")
@click.option("--sample-rate", type=click.IntRange(min=1), default=48000, show_default=True)
@click.option("--block-size", type=click.IntRange(min=1), default=128, show_default=True)
@click.option("--flow-mode", type=click.Choice(["dataflow", "task_sequence"]), default="dataflow")
@click.pass_context
def module_check(ctx: click.Context, package_dir: Path, component_id: str,
                 sample_rate: int, block_size: int, flow_mode: str) -> None:
    """独立检查复合模块的公开端口和内部数据连线，不生成运行计划。"""
    registry = Registry([ctx.obj["project_root"] / "components"])
    registry.scan()
    loader = ProjectLoader(registry, package_root=ctx.obj["package_root"])
    try:
        project = loader.load_document({
            "version": "1.0.0", "sample_rate": sample_rate, "block_size": block_size,
            "flow_mode": flow_mode, "imports": [{"package": ".", "component": component_id}],
            "graph": {"nodes": [{"id": "module", "component": component_id}], "connections": []},
        }, package_dir.resolve() / "project.yaml")
        if not any(sub.id == component_id for sub in project.subcomponents):
            raise ValueError(f"module-check 需要复合模块：{component_id}")
        module_registry = project.registry or registry
        flat = flatten_project(project, module_registry)
        connections: list[dict] = []
        signatures, _ = GraphCompiler(module_registry).resolve_port_signatures(flat, connection_diagnostics=connections)
        messages = [edge["message"] for edge in connections if edge["status"] == "mismatch"]
        if messages:
            raise CompileError("\n".join(messages))
    except (CompileError, OSError, ValueError, jsonschema.ValidationError, yaml.YAMLError) as exc:
        raise click.ClickException(str(exc)) from exc
    ports = {binding["origin"].split(":", 1)[1]: signatures[binding["endpoint"]]
             for binding in flat.interface_bindings if binding["origin"].startswith("module:")}
    click.echo(json.dumps({"component": component_id, "ports": ports}, ensure_ascii=False, indent=2))


@cli.command()
@click.argument("component_ids", nargs=-1)
@click.option("--build-dir", type=click.Path(path_type=Path), default=None)
@click.pass_context
def build(ctx: click.Context, component_ids: tuple[str, ...], build_dir: Path | None) -> None:
    """Build one or more components."""
    root = ctx.obj["project_root"]
    registry = Registry()
    registry.add_search_path(root / "components")
    registry.scan()

    if build_dir is None:
        build_dir = root / "build"

    builder = ComponentBuilder(root, build_dir, registry)
    try:
        builder.configure()
    except BuildError as exc:
        click.echo(f"configure error: {exc}", err=True)
        sys.exit(1)

    full_build = not component_ids
    if full_build:
        component_ids = tuple(info.id for info in registry.list_components())

    for cid in component_ids:
        info = registry.get(cid)
        if info and (info.package_type == "composite" or info.manifest.get("execution", {}).get("none")):
            continue  # 声明式平台节点（如 platform_hook）：无运行时代码，不构建
        try:
            lib_path = builder.build_component(cid)
            click.echo(f"{cid} -> {lib_path}")
        except BuildError as exc:
            click.echo(f"build error for {cid}: {exc}", err=True)
            sys.exit(1)

    if full_build:
        # 完整构建：组件 + runtime/宿主（README 承诺 cli build = 全部组件 + runtime）。
        # 曾因只建组件导致 runtime 停留在旧 ABI，新组件读 config->state_block 越界（balance 异常）。
        for target in (
            "orpheus_runtime", "orpheus_rt_host", "orpheus_debug_host",
            "abi_smoke", "loader_smoke",
            "olink_cli",
        ):
            result = builder._run_cmake(["cmake", "--build", str(build_dir), "--target", target])
            if result.returncode != 0:
                click.echo(f"build error for {target}:\n{result.stderr}", err=True)
                sys.exit(1)
            executable = target + (".exe" if sys.platform == "win32" else "")
            candidates = [build_dir / executable, build_dir / "tests" / executable]
            output = next((path for path in candidates if path.exists()), candidates[0])
            click.echo(f"{target} -> {output}")


@cli.command()
@click.argument("project_file", type=click.Path(exists=True, path_type=Path))
@click.argument("output_dir", type=click.Path(path_type=Path))
@click.option("--target", "target", default=None,
              help="目标平台覆盖（auto/win/dsp）；缺省读工程 target 字段")
@click.option("--debug/--strict", "debug_mode", default=None,
              help="临时覆盖工程调试旁路设置；缺省读工程 debug_mode 字段")
@click.option("--compile-config", default=None, help="Select a named compile macro configuration for this build only.")
@click.option("--model", default=None, help="仅导出指定模型定义和模型端口 C 接口")
@click.pass_context
def generate(ctx: click.Context, project_file: Path, output_dir: Path,
             target: str | None, debug_mode: bool | None, compile_config: str | None, model: str | None) -> None:
    """Generate a standalone C project from a project YAML."""
    root = ctx.obj["project_root"]
    registry = Registry()
    registry.add_search_path(root / "components")
    registry.scan()

    loader = ProjectLoader(registry, package_root=ctx.obj["package_root"])
    project = loader.load(project_file)
    if compile_config is not None:
        project.extra["active_compile_config"] = compile_config
    if debug_mode is not None:
        project.debug_mode = debug_mode

    project_registry = project.registry or registry
    compiler = GraphCompiler(project_registry)
    try:
        if model:
            from .model_export import export_model
            export_model(project, model, output_dir, root, target)
            click.echo(f"模型 {model} 已生成到 {output_dir}")
            return
        plan = compiler.compile(flatten_project(project), target=target, backend="generated")
    except CompileError as exc:
        click.echo(f"compile error: {exc}", err=True)
        sys.exit(1)

    generator = CodeGenerator(project_registry, root)
    generator.generate(plan, output_dir)
    for warning in plan.warnings:
        click.echo(f"警告: {warning}", err=True)
    if plan.ignored_nodes:
        click.echo(f"debug bypass ignored nodes: {', '.join(plan.ignored_nodes)}")
    click.echo(f"generated project written to {output_dir}")


@cli.command("app-templates")
@click.pass_context
def app_templates_list(ctx):
    """List product templates, target platforms and local build readiness."""
    from .app_templates import list_templates
    click.echo(json.dumps(list_templates(ctx.obj["project_root"]), ensure_ascii=False, indent=2))


@cli.command("app-export")
@click.argument("project_file", type=click.Path(exists=True, path_type=Path))
@click.argument("output_dir", type=click.Path(path_type=Path))
@click.option("--template", "template_id", required=True)
@click.option("--profile", "profiles", multiple=True, type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option("--product-name")
@click.pass_context
def app_export(ctx, project_file, output_dir, template_id, profiles, product_name):
    """Export a standalone application source tree for a selected template."""
    from .app_templates import export_application
    try:
        registry = Registry([ctx.obj["project_root"] / "components"])
        registry.scan()
        project = ProjectLoader(registry, package_root=ctx.obj["package_root"]).load(project_file)
        result = export_application(project, registry, ctx.obj["project_root"], output_dir, template_id, profiles, product_name)
        click.echo(json.dumps(result, ensure_ascii=False, indent=2))
    except (ValueError, OSError, CompileError) as exc:
        raise click.ClickException(str(exc)) from exc


@cli.command("app-build")
@click.argument("source_dir", type=click.Path(exists=True, file_okay=False, path_type=Path))
@click.option("--release", type=click.Path(path_type=Path))
@click.option("--qt-prefix", type=click.Path(exists=True, file_okay=False, path_type=Path))
@click.option("--embed-profiles", is_flag=True)
@click.pass_context
def app_build(ctx, source_dir, release, qt_prefix, embed_profiles):
    """Build and package a previously exported application."""
    from .app_templates import build_application
    try:
        click.echo(str(build_application(source_dir,ctx.obj["project_root"],release,qt_prefix,embed_profiles)))
    except (ValueError,OSError,CompileError) as exc:
        raise click.ClickException(str(exc)) from exc


@cli.command()
@click.argument("name")
@click.pass_context
def new(ctx: click.Context, name: str) -> None:
    """Create a minimal directory project under workspace/."""
    root = ctx.obj["project_root"]
    path = root / "workspace" / name / "project.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    loader = ProjectLoader()
    from orpheus_core.project import Graph, Project, Task

    project = Project(
        metadata={"name": name, "description": "Generated project"},
        sample_rate=48000,
        block_size=128,
    )
    project.tasks["default"] = Task(id="default", sample_rate=48000, block_size=128)
    project.graph = Graph()
    loader.save(project, path)
    click.echo(f"created directory project at {path.parent}")


@cli.command("new-component")
@click.argument("name")
@click.option("--category", default="自定义", help="组件分类")
@click.pass_context
def new_component(ctx: click.Context, name: str, category: str) -> None:
    """Scaffold a custom component: ABI 骨架 + user 文件（隔离，重生成不覆盖）。"""
    from orpheus_core.scaffold import scaffold_custom_component

    root = ctx.obj["project_root"]
    try:
        path = scaffold_custom_component(root, name, category)
    except (FileExistsError, ValueError) as exc:
        click.echo(str(exc), err=True)
        sys.exit(1)
    click.echo(f"created custom component at {path}")
    click.echo(f"编辑 user/{name}_user.c 实现算法与 CUSTOM 消息；然后 python -m orpheus_core.cli build")


@cli.command()
@click.option("--host", default="127.0.0.1")
@click.option("--port", type=int, default=8000)
@click.option("--open", "open_browser", is_flag=True, help="Open the UI in a browser.")
@click.pass_context
def serve(ctx: click.Context, host: str, port: int, open_browser: bool) -> None:
    """Start the Orpheus server: API + hosted UI (if ui/build exists)."""
    import uvicorn

    from orpheus_core.server.app import create_app

    root = ctx.obj["project_root"]
    app = create_app(root)
    url = f"http://{host}:{port}"
    if (root / "ui" / "build" / "index.html").exists():
        click.echo(f"Orpheus UI + API available at {url}")
    else:
        click.echo(f"Orpheus API listening on {url}/api (UI build not found; run `cd ui && npm run build`)")
    if open_browser:
        import webbrowser

        webbrowser.open(url)
    uvicorn.run(app, host=host, port=port)


def main() -> None:
    cli()


if __name__ == "__main__":
    main()
