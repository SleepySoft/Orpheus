"""Directory project and uniform component import tests."""

from __future__ import annotations

from pathlib import Path
import hashlib
import os
import shutil
import struct
import subprocess
import sys
from dataclasses import asdict
import json

import pytest
import yaml
from click.testing import CliRunner
from editor_client import EditorClient as TestClient

from orpheus_core.compiler import CompileError, GraphCompiler
from orpheus_core.builder import ComponentBuilder, run_cmake_with_msvc_env
from orpheus_core.cli import cli
from orpheus_core.generator import CodeGenerator
from orpheus_core.project import ProjectLoader, project_to_dict
from orpheus_core.registry import Registry
from orpheus_core.server.manager import ProjectManager, ProjectValidationError
from orpheus_core.server.app import create_app
from orpheus_core.subgraph import flatten_project
from orpheus_core.validation import discover_project_files, validate_project

ROOT = Path(__file__).resolve().parents[2]


def write_yaml(path: Path, document: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        yaml.safe_dump(document, sort_keys=False, allow_unicode=True),
        encoding="utf-8",
    )


def atomic_manifest(component_id: str) -> dict:
    return {
        "id": component_id,
        "name": component_id,
        "category": "高级/测试",
        "version": "1.0.0",
        "abi_version": 1,
        "package_type": "source",
        "ports": [
            {"id": "in", "direction": "input", "type": "audio", "channels": 1},
            {"id": "out", "direction": "output", "type": "audio", "channels": 1},
        ],
        "parameters": [],
        "execution": {"sample_rate_independent": True, "realtime_safe": True},
    }


def composite_manifest(
    component_id: str,
    child_component: str,
    child_id: str,
    *,
    imports: list | None = None,
) -> dict:
    document = {
        "id": component_id,
        "name": component_id,
        "category": "高级/测试",
        "version": "1.0.0",
        "abi_version": 1,
        "package_type": "composite",
        "ports": [
            {
                "id": "in",
                "direction": "input",
                "type": "audio",
                "channels": 1,
                "maps_to": f"{child_id}:in",
            },
            {
                "id": "out",
                "direction": "output",
                "type": "audio",
                "channels": 1,
                "maps_to": f"{child_id}:out",
            },
        ],
        "parameters": [],
        "graph": {
            "nodes": [
                {
                    "id": child_id,
                    "component": child_component,
                    "params": {"channels": 1},
                }
            ],
            "connections": [],
        },
    }
    if imports:
        document["imports"] = imports
    return document


def project_document(imports: list, component_id: str) -> dict:
    return {
        "version": "1.0.0",
        "metadata": {"name": "imports"},
        "sample_rate": 48000,
        "block_size": 32,
        "imports": imports,
        "graph": {
            "nodes": [
                {
                    "id": "source",
                    "component": "orpheus.builtin.signal_gen",
                    "params": {"channels": 1, "duration_s": 0.01},
                },
                {"id": "chain", "component": component_id, "params": {}},
                {
                    "id": "sink",
                    "component": "orpheus.builtin.null_sink",
                    "params": {"channels": 1},
                },
            ],
            "connections": [
                {"from": "source:out", "to": "chain:in"},
                {"from": "chain:out", "to": "sink:in"},
            ],
        },
    }


def builtin_registry() -> Registry:
    registry = Registry([ROOT / "components"])
    registry.scan()
    return registry


def test_directory_project_recursively_imports_and_flattens_bare_component_ids(
    tmp_path: Path,
) -> None:
    project_dir = tmp_path / "project"
    components = project_dir / "definitions"
    write_yaml(
        components / "inner.component.yaml",
        composite_manifest("test.inner", "orpheus.builtin.gain", "gain"),
    )
    write_yaml(
        components / "outer.component.yaml",
        composite_manifest(
            "test.outer",
            "test.inner",
            "inner",
            imports=["inner.component.yaml"],
        ),
    )
    write_yaml(
        project_dir / "project.yaml",
        project_document(["definitions/outer.component.yaml"], "test.outer"),
    )

    project = ProjectLoader(builtin_registry()).load(project_dir)
    assert project.root_dir == project_dir.resolve()
    assert {sub.id for sub in project.subcomponents} == {"test.inner", "test.outer"}
    assert project.registry is not None
    assert project.registry.get("test.outer").package_type == "composite"

    flat = flatten_project(project)
    assert "chain__inner__gain" in flat.graph.nodes
    assert flat.graph.nodes["chain__inner__gain"].component == "orpheus.builtin.gain"
    assert any(
        str(connection.to_ref) == "chain__inner__gain:in"
        for connection in flat.graph.connections
    )
    plan = GraphCompiler(project.registry).compile(flat)
    assert "chain__inner__gain" in plan.node_configs


def test_mapped_interfaces_keep_native_signatures_and_drives(tmp_path: Path) -> None:
    outer = composite_manifest("test.outer", "test.inner", "body", imports=["inner.component.yaml"])
    inner = composite_manifest("test.inner", "orpheus.builtin.gain", "gain")
    for package, child in ((inner, "gain"), (outer, "body")):
        package.pop("ports")
        package.pop("parameters")
        package["interfaces"] = {
            "in": {"type": "audio", "direction": "input", "process": True, "maps_to": f"{child}:in"},
            "out": {"type": "audio", "direction": "output", "drive_port_no": 1, "maps_to": f"{child}:out"},
            "gain_db": {"type": "float", "default": -6.0, "maps_to": f"{child}:gain_db"},
        }
    doc = project_document(["outer.component.yaml"], "test.outer")
    doc["flow_mode"] = "task_sequence"
    write_yaml(tmp_path / "inner.component.yaml", inner)
    write_yaml(tmp_path / "outer.component.yaml", outer)
    write_yaml(tmp_path / "project.yaml", doc)
    registry = builtin_registry()
    project = ProjectLoader(registry).load(tmp_path)
    plan = GraphCompiler(project.registry).compile(flatten_project(project))
    assert plan.call_graph["source"][0]["node"] == "chain__body__gain"
    assert plan.call_graph["chain__body__gain"][0]["node"] == "sink"
    assert plan.node_configs["chain__body__gain"]["params"]["gain_db"] == -6.0
    assert plan.node_configs["chain__body__gain"]["port_signatures"]["out"]["channels"] == 1

    outer["interfaces"]["gain_db"]["type"] = "int"
    write_yaml(tmp_path / "outer.component.yaml", outer)
    project = ProjectLoader(registry).load(tmp_path)
    with pytest.raises(CompileError, match=r"chain:gain_db.*type.*chain__body__gain:gain_db"):
        GraphCompiler(project.registry).compile(flatten_project(project))
    outer["interfaces"]["gain_db"]["type"] = "float"
    outer["interfaces"]["out"]["drive_port_no"] = 2
    write_yaml(tmp_path / "outer.component.yaml", outer)
    project = ProjectLoader(registry).load(tmp_path)
    with pytest.raises(CompileError, match=r"chain:out.*drive_port_no.*chain__body__gain:out"):
        GraphCompiler(project.registry).compile(flatten_project(project))


def binary_gain_manifest(registry: Registry, path: Path, binaries: list[dict], **extra) -> None:
    manifest = yaml.safe_load(registry.get("orpheus.builtin.gain").manifest_path.read_text(encoding="utf-8"))
    manifest.pop("algorithm")
    manifest.update(package_type="binary", binaries=binaries, **extra)
    write_yaml(path, manifest)
    registry.add_manifest(path, replace=True)


def test_binary_implementation_is_selected_by_backend_and_target(tmp_path: Path) -> None:
    registry = builtin_registry()
    suffix = {"win32": ".dll", "darwin": ".dylib"}.get(sys.platform, ".so")
    shared = tmp_path / f"gain{suffix}"
    shared.touch()
    alternate = tmp_path / f"dsp{suffix}"
    alternate.touch()
    binary_gain_manifest(registry, tmp_path / "gain.component.yaml", [
        {"platform": "dsp", "compiler": "test", "artifact": alternate.name},
        {"platform": "win", "compiler": "test", "artifact": shared.name},
    ])
    doc = project_document([], "orpheus.builtin.gain")
    doc["graph"]["nodes"][1]["params"]["channels"] = 1
    write_yaml(tmp_path / "project.yaml", doc)
    project = ProjectLoader(registry).load(tmp_path)
    compiler = GraphCompiler(project.registry)
    plan = compiler.compile(project, target="win", backend="dynamic")
    assert plan.implementations["orpheus.builtin.gain"]["artifact"] == str(shared)
    with pytest.raises(CompileError, match=r"节点 chain：.*win/generated.*static"):
        compiler.compile(project, target="win", backend="generated")
    shared.unlink()
    plan = compiler.compile(project, backend="dynamic")
    assert plan.target != "win"
    assert plan.implementations["orpheus.builtin.gain"]["artifact"] == str(alternate)

    replacement = yaml.safe_load((tmp_path / "gain.component.yaml").read_text(encoding="utf-8"))
    replacement.update(id="test.replacement", binaries=[
        {"platform": "win", "compiler": "test", "artifact": alternate.name},
    ])
    write_yaml(tmp_path / "replacement.component.yaml", replacement)
    registry.add_manifest(tmp_path / "replacement.component.yaml")
    doc["graph"]["nodes"][1]["alters"] = ["replacement"]
    doc["graph"]["nodes"].append(
        {"id": "replacement", "component": "test.replacement", "params": {"channels": 1}})
    write_yaml(tmp_path / "project.yaml", doc)
    project = ProjectLoader(registry).load(tmp_path)
    plan = GraphCompiler(project.registry).compile(project, target="win", backend="dynamic")
    assert "chain" not in plan.nodes
    assert plan.node_configs["replacement"]["component"] == "test.replacement"


@pytest.mark.skipif(not (ROOT / "build" / "orpheus_runtime.exe").is_file(), reason="需要已构建的 Windows Runtime")
def test_selected_binary_is_loaded_and_linked_by_each_backend(tmp_path: Path) -> None:
    registry = builtin_registry()
    doc = project_document([], "orpheus.builtin.gain")
    doc["graph"]["nodes"][1]["params"]["channels"] = 1
    write_yaml(tmp_path / "project.yaml", doc)
    project = ProjectLoader(registry).load(tmp_path)
    compiler = GraphCompiler(project.registry)
    source_output = tmp_path / "source"
    CodeGenerator(project.registry, ROOT).generate(compiler.compile(project, backend="generated"), source_output)

    def build(output: Path, *target: str) -> Path:
        build_dir = output / "build"
        for args in (["cmake", "-S", str(output), "-B", str(build_dir), "-G", "Ninja"],
                     ["cmake", "--build", str(build_dir), *target]):
            result = run_cmake_with_msvc_env(args, output, build_dir)
            assert result.returncode == 0, result.stdout + result.stderr
        return build_dir

    source_build = build(source_output, "--target", "orpheus_builtin_gain")
    archive = next(path for path in source_build.iterdir()
                   if path.stem in ("liborpheus_builtin_gain", "orpheus_builtin_gain"))
    static = tmp_path / f"chosen{archive.suffix}"
    shutil.copyfile(archive, static)
    dynamic = tmp_path / "chosen.dll"
    shutil.copyfile(ROOT / "build" / "components" / "liborpheus_builtin_gain.dll", dynamic)
    source_info = registry.get("orpheus.builtin.gain")
    for header in source_info.manifest["headers"]:
        path = tmp_path / header
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source_info.root_dir / header, path)
    binary_gain_manifest(registry, tmp_path / "gain.component.yaml", [
        {"platform": "win", "compiler": "test", "artifact": dynamic.name},
        {"platform": "win", "compiler": "test", "artifact": static.name, "kind": "static"},
    ], headers=source_info.manifest["headers"], state_type=source_info.manifest["state_type"])
    project = ProjectLoader(registry).load(tmp_path)
    compiler = GraphCompiler(project.registry)

    plan_path = tmp_path / "plan.json"
    plan_path.write_text(json.dumps(asdict(compiler.compile(project, backend="dynamic"))), encoding="utf-8")
    dll_dir = tmp_path / "dlls"
    dll_dir.mkdir()
    for name in ("signal_gen", "null_sink"):
        dll = f"liborpheus_builtin_{name}.dll"
        shutil.copyfile(ROOT / "build" / "components" / dll, dll_dir / dll)
    result = subprocess.run(
        [str(ROOT / "build" / "orpheus_runtime.exe"), str(plan_path), str(dll_dir), "--run", "2"],
        cwd=tmp_path, capture_output=True, encoding="utf-8",
    )
    assert result.returncode == 0, result.stderr

    binary_output = tmp_path / "binary"
    CodeGenerator(project.registry, ROOT).generate(compiler.compile(project, backend="generated"), binary_output)
    binary_build = build(binary_output)
    result = subprocess.run([str(binary_build / "orpheus_generated_cli.exe"), "--run", "2"],
                            cwd=tmp_path, capture_output=True, encoding="utf-8")
    assert result.returncode == 0, result.stderr


def test_public_parameter_can_map_through_direct_child_composite(tmp_path: Path) -> None:
    project_dir = tmp_path / "project"
    inner = composite_manifest("test.inner", "orpheus.builtin.gain", "gain")
    inner["parameters"] = [
        {
            "id": "gain_db",
            "name": "增益",
            "type": "float",
            "direction": "input",
            "maps_to": "gain:gain_db",
            "default": 0.0,
            "update_policy": "smoothed",
        }
    ]
    outer = composite_manifest(
        "test.outer", "test.inner", "inner", imports=["inner.component.yaml"]
    )
    outer["parameters"] = [
        {
            "id": "gain_db",
            "name": "增益",
            "type": "float",
            "direction": "input",
            "maps_to": "inner:gain_db",
            "default": -3.0,
            "update_policy": "smoothed",
        }
    ]
    write_yaml(project_dir / "definitions" / "inner.component.yaml", inner)
    write_yaml(project_dir / "definitions" / "outer.component.yaml", outer)
    document = project_document(["definitions/outer.component.yaml"], "test.outer")
    document["graph"]["nodes"][1]["params"] = {"gain_db": -12.0}
    write_yaml(project_dir / "project.yaml", document)
    project = ProjectLoader(builtin_registry()).load(project_dir)
    flat = flatten_project(project)
    assert flat.graph.nodes["chain__inner__gain"].params["gain_db"] == -12.0


def test_local_source_component_uses_same_graph_reference_syntax(tmp_path: Path) -> None:
    project_dir = tmp_path / "project"
    write_yaml(project_dir / "components" / "local.component.yaml", atomic_manifest("test.local"))
    write_yaml(
        project_dir / "project.yaml",
        project_document(["components/local.component.yaml"], "test.local"),
    )
    project = ProjectLoader(builtin_registry()).load(project_dir)
    assert project.registry is not None
    assert project.registry.get("test.local").package_type == "source"
    plan = GraphCompiler(project.registry).compile(flatten_project(project))
    assert plan.node_configs["chain"]["component"] == "test.local"


def test_global_composite_can_be_imported_by_component_id(tmp_path: Path) -> None:
    global_manifest = tmp_path / "global" / "global.component.yaml"
    write_yaml(
        global_manifest,
        composite_manifest("test.global", "orpheus.builtin.gain", "gain"),
    )
    registry = builtin_registry()
    registry.add_manifest(global_manifest)
    project_dir = tmp_path / "project"
    write_yaml(
        project_dir / "project.yaml",
        project_document([{"component": "test.global"}], "test.global"),
    )
    project = ProjectLoader(registry).load(project_dir)
    assert {sub.id for sub in project.subcomponents} == {"test.global"}
    assert "chain__gain" in flatten_project(project).graph.nodes


def test_global_component_version_pin_is_enforced(tmp_path: Path) -> None:
    global_manifest = tmp_path / "global" / "global.component.yaml"
    write_yaml(
        global_manifest,
        composite_manifest("test.global", "orpheus.builtin.gain", "gain"),
    )
    registry = builtin_registry()
    registry.add_manifest(global_manifest)
    project_dir = tmp_path / "project"
    write_yaml(
        project_dir / "project.yaml",
        project_document(
            [{"component": "test.global", "version": "9.9.9"}], "test.global"
        ),
    )
    with pytest.raises(ValueError, match="version mismatch"):
        ProjectLoader(registry).load(project_dir)


def test_global_composite_recursively_imports_global_child(tmp_path: Path) -> None:
    package_dir = tmp_path / "global"
    inner_path = package_dir / "inner.component.yaml"
    outer_path = package_dir / "outer.component.yaml"
    write_yaml(
        inner_path,
        composite_manifest("test.global_inner", "orpheus.builtin.gain", "gain"),
    )
    outer = composite_manifest("test.global_outer", "test.global_inner", "inner")
    outer["imports"] = [{"component": "test.global_inner"}]
    write_yaml(outer_path, outer)
    registry = builtin_registry()
    registry.add_manifest(inner_path)
    registry.add_manifest(outer_path)
    project_dir = tmp_path / "project"
    write_yaml(
        project_dir / "project.yaml",
        project_document([{"component": "test.global_outer"}], "test.global_outer"),
    )
    project = ProjectLoader(registry).load(project_dir)
    assert {sub.id for sub in project.subcomponents} == {
        "test.global_inner",
        "test.global_outer",
    }
    assert "chain__inner__gain" in flatten_project(project).graph.nodes


def test_global_component_import_cycle_is_rejected(tmp_path: Path) -> None:
    package_dir = tmp_path / "global"
    first = composite_manifest("test.first", "orpheus.builtin.gain", "gain")
    second = composite_manifest("test.second", "orpheus.builtin.gain", "gain")
    first["imports"] = [{"component": "test.second"}]
    second["imports"] = [{"component": "test.first"}]
    first_path = package_dir / "first.component.yaml"
    second_path = package_dir / "second.component.yaml"
    write_yaml(first_path, first)
    write_yaml(second_path, second)
    registry = builtin_registry()
    registry.add_manifest(first_path)
    registry.add_manifest(second_path)
    project_dir = tmp_path / "project"
    write_yaml(
        project_dir / "project.yaml",
        project_document([{"component": "test.first"}], "test.first"),
    )
    with pytest.raises(ValueError, match="component import cycle"):
        ProjectLoader(registry).load(project_dir)


def test_component_import_cannot_escape_project_directory(tmp_path: Path) -> None:
    write_yaml(tmp_path / "outside.component.yaml", atomic_manifest("test.outside"))
    project_dir = tmp_path / "project"
    write_yaml(
        project_dir / "project.yaml",
        project_document(["../outside.component.yaml"], "test.outside"),
    )
    with pytest.raises(ValueError, match="escapes project directory"):
        ProjectLoader(builtin_registry()).load(project_dir)


def test_peer_module_delivery_alone_nested_and_side_by_side(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    inner = workspace / "delivery_inner"
    outer = workspace / "delivery_outer"
    write_yaml(inner / "shared-components.yaml", {"test.inner": "filter.component.yaml"})
    write_yaml(inner / "filter.component.yaml", composite_manifest(
        "test.inner", "orpheus.builtin.gain", "gain",
    ))
    write_yaml(outer / "shared-components.yaml", {"test.outer": "components/chain.component.yaml"})
    outer_manifest = outer / "components" / "chain.component.yaml"
    write_yaml(outer_manifest, composite_manifest(
        "test.outer", "test.inner", "filter",
        imports=[{"package": "../../delivery_inner", "component": "test.inner"}],
    ))
    # 模块验收是消费者，交付目录不需要有 project.yaml。
    write_yaml(outer / "acceptance" / "project.yaml", project_document(
        [{"package": "..", "component": "test.outer"}], "test.outer",
    ))
    runner = CliRunner()
    result = runner.invoke(cli, ["--project-root", str(ROOT), "--package-root", str(workspace),
                                 "module-check", str(outer), "test.outer", "--block-size", "32"])
    assert result.exit_code == 0, result.output or repr(result.exception)
    assert set(json.loads(result.output)["ports"]) == {"in", "out"}
    result = runner.invoke(cli, ["--project-root", str(ROOT), "--package-root", str(workspace),
                                 "compile", str(outer / "acceptance")])
    assert result.exit_code == 0, result.output or repr(result.exception)
    acceptance_plan = json.loads((outer / "acceptance" / "project.plan.json").read_text(encoding="utf-8"))
    assert "chain__filter__gain" in acceptance_plan["node_configs"]

    integration = project_document([
        "local.component.yaml",
        {"package": "../delivery_outer", "component": "test.outer"},
        {"package": "../delivery_inner", "component": "test.inner"},
    ], "test.outer")
    integration["graph"]["nodes"].append({"id": "second", "component": "test.inner"})
    integration["graph"]["connections"][1:] = [
        {"from": "chain:out", "to": "second:in"},
        {"from": "second:out", "to": "sink:in"},
    ]
    integration_path = workspace / "integration" / "project.yaml"
    write_yaml(integration_path.with_name("local.component.yaml"), composite_manifest(
        "test.local", "orpheus.builtin.gain", "gain",
    ))
    write_yaml(integration_path, {**integration, "imports": ["local.component.yaml"]})
    manager = ProjectManager(tmp_path, builtin_registry())
    project = manager.put("integration", {
        **manager.get_document("integration"), "imports": integration["imports"],
    }).project
    assert {sub.id for sub in project.subcomponents if sub.read_only} == {"test.inner", "test.outer"}
    plan = GraphCompiler(project.registry).compile(flatten_project(project))
    assert {"chain__filter__gain", "second__gain"} <= plan.node_configs.keys()
    document = manager.get_document("integration")
    before = outer_manifest.read_bytes()
    sub = next(sub for sub in document["subcomponents"] if sub["id"] == "test.outer")
    sub["read_only"] = False
    sub["name"] = "不应写回"
    manager.put("integration", document)
    assert outer_manifest.read_bytes() == before
    assert not (workspace / "integration" / "components").exists()
    integration_before = integration_path.read_bytes()
    invalid = {**integration, "imports": [{"package": "../../outside", "component": "test.outer"}]}
    with pytest.raises(ProjectValidationError, match="escapes project directory"):
        manager.put("integration", invalid)
    assert integration_path.read_bytes() == integration_before
    for component in ("gain", "signal_gen", "null_sink"):
        relative = Path("components") / "orpheus" / "builtin" / component / "component.yaml"
        destination = tmp_path / relative
        destination.parent.mkdir(parents=True)
        shutil.copyfile(ROOT / relative, destination)
    with TestClient(create_app(tmp_path)) as client:
        response = client.post("/api/projects/integration/interfaces", json={
            "document": manager.get_document("integration"), "view_key": "main",
        })
        assert response.status_code == 200, response.text
        assert response.json()["nodes"]["chain"]["status"] == "resolved"
    write_yaml(outer / "shared-components.yaml", {})
    with pytest.raises(ProjectValidationError, match="未公开共享组件"):
        manager.get("integration")


@pytest.mark.parametrize(("package", "error"), [
    ("../../outside", "escapes project directory"),
    ("../delivery", "缺少组件导入"),
])
def test_package_boundary_rejects_escape_and_undeclared_peer(
    tmp_path: Path, package: str, error: str,
) -> None:
    workspace = tmp_path / "workspace"
    delivery = workspace / "delivery"
    write_yaml(delivery / "shared-components.yaml", {"test.package": "module.component.yaml"})
    write_yaml(delivery / "module.component.yaml", composite_manifest(
        "test.package", "test.peer", "gain",
    ))
    integration = workspace / "integration"
    write_yaml(integration / "peer.component.yaml", composite_manifest(
        "test.peer", "orpheus.builtin.gain", "gain",
    ))
    write_yaml(integration / "project.yaml", project_document(
        ["peer.component.yaml", {"package": package, "component": "test.package"}], "test.package",
    ))
    with pytest.raises(ValueError, match=error):
        ProjectLoader(builtin_registry(), package_root=workspace).load(integration)


@pytest.mark.parametrize(
    ("exports", "error"),
    [
        ({}, "未公开共享组件"),
        ({"test.shared": "../outside.component.yaml"}, "escapes project directory"),
        ({"test.shared": "wrong.component.yaml"}, "共享组件 ID 与定义不符"),
    ],
)
def test_parent_shared_import_requires_a_matching_export(tmp_path: Path, exports: dict, error: str) -> None:
    parent = tmp_path / "demo"
    write_yaml(parent / "project.yaml", project_document([], "orpheus.builtin.gain"))
    write_yaml(parent / "wrong.component.yaml", atomic_manifest("test.wrong"))
    write_yaml(parent / "shared-components.yaml", exports)
    write_yaml(parent / "nested" / "project.yaml",
               project_document([{"shared": "test.shared"}], "test.shared"))
    with pytest.raises(ValueError, match=error):
        ProjectLoader(builtin_registry()).load(parent / "nested")


def test_parent_shared_import_is_read_only_and_follows_parent_edits(tmp_path: Path) -> None:
    parent = tmp_path / "workspace" / "demo"
    definition = parent / "components" / "chain.component.yaml"
    write_yaml(definition, composite_manifest("test.shared", "orpheus.builtin.gain", "gain"))
    write_yaml(parent / "shared-components.yaml", {"test.shared": "components/chain.component.yaml"})
    write_yaml(parent / "project.yaml",
               project_document(["components/chain.component.yaml"], "test.shared"))
    write_yaml(parent / "nested" / "project.yaml",
               project_document([{"shared": "test.shared"}], "test.shared"))
    manager = ProjectManager(tmp_path, builtin_registry())
    parent_document = manager.get_document("demo")
    child_document = manager.get_document("demo/nested")
    assert manager.get("demo/nested").project.component_manifests == [definition]
    assert child_document["subcomponents"][0]["read_only"] is True

    parent_document["subcomponents"][0]["name"] = "Edited from parent"
    manager.put("demo", parent_document)
    child_document = manager.get_document("demo/nested")
    assert child_document["subcomponents"][0]["name"] == "Edited from parent"
    child_document["subcomponents"][0]["name"] = "Must not write back"
    manager.put("demo/nested", child_document)
    assert manager.get_document("demo/nested")["subcomponents"][0]["name"] == "Edited from parent"
    assert yaml.safe_load(definition.read_text(encoding="utf-8"))["name"] == "Edited from parent"


def test_duplicate_imported_component_ids_are_rejected(tmp_path: Path) -> None:
    project_dir = tmp_path / "project"
    write_yaml(project_dir / "a.component.yaml", atomic_manifest("test.duplicate"))
    write_yaml(project_dir / "b.component.yaml", atomic_manifest("test.duplicate"))
    write_yaml(
        project_dir / "project.yaml",
        project_document(["a.component.yaml", "b.component.yaml"], "test.duplicate"),
    )
    with pytest.raises(ValueError, match="duplicate component id"):
        ProjectLoader(builtin_registry()).load(project_dir)


def test_materialized_composite_edits_write_back_to_definition_file(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    project_dir = root / "workspace" / "demo"
    definition = project_dir / "components" / "chain.component.yaml"
    write_yaml(
        definition,
        composite_manifest("test.chain", "orpheus.builtin.gain", "gain"),
    )
    write_yaml(
        project_dir / "project.yaml",
        project_document(["components/chain.component.yaml"], "test.chain"),
    )
    registry = Registry([ROOT / "components"])
    registry.scan()
    manager = ProjectManager(root, registry)
    document = manager.get_document("demo")
    assert document["subcomponents"][0]["id"] == "test.chain"
    document["subcomponents"][0]["name"] = "Edited Chain"
    document["subcomponents"][0]["graph"]["nodes"][0]["params"]["gain_db"] = -9.0
    manager.put("demo", document)

    persisted_root = yaml.safe_load((project_dir / "project.yaml").read_text(encoding="utf-8"))
    persisted_component = yaml.safe_load(definition.read_text(encoding="utf-8"))
    assert "subcomponents" not in persisted_root
    assert persisted_component["name"] == "Edited Chain"
    assert persisted_component["graph"]["nodes"][0]["params"]["gain_db"] == -9.0
    assert manager.get_document("demo")["subcomponents"][0]["name"] == "Edited Chain"


def test_saving_shared_composite_refreshes_cached_parent_and_nested_project(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    parent = root / "workspace" / "demo"
    child = parent / "nested"
    write_yaml(
        child / "components" / "chain.component.yaml",
        composite_manifest("test.shared", "orpheus.builtin.gain", "gain"),
    )
    write_yaml(parent / "project.yaml",
               project_document(["nested/components/chain.component.yaml"], "test.shared"))
    write_yaml(child / "project.yaml",
               project_document(["components/chain.component.yaml"], "test.shared"))
    write_yaml(root / "workspace" / "unrelated" / "project.yaml",
               project_document([], "orpheus.builtin.gain"))
    manager = ProjectManager(root, builtin_registry())
    parent_document = manager.get_document("demo")
    manager.get_document("demo/nested")
    unrelated = manager.get("unrelated")

    parent_document["subcomponents"][0]["name"] = "Edited from parent"
    manager.put("demo", parent_document)
    assert b"\r" not in (parent / "project.yaml").read_bytes()
    assert b"\r" not in (child / "components" / "chain.component.yaml").read_bytes()
    child_document = manager.get_document("demo/nested")
    assert child_document["subcomponents"][0]["name"] == "Edited from parent"

    child_document["subcomponents"][0]["graph"]["nodes"][0]["params"]["gain_db"] = -6.0
    manager.put("demo/nested", child_document)
    parent_document = manager.get_document("demo")
    assert parent_document["subcomponents"][0]["graph"]["nodes"][0]["params"]["gain_db"] == -6.0
    assert manager.get("unrelated") is unrelated


def test_project_save_does_not_modify_global_composite(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    global_path = root / "global" / "chain.component.yaml"
    write_yaml(
        global_path,
        composite_manifest("test.global_chain", "orpheus.builtin.gain", "gain"),
    )
    registry = Registry([ROOT / "components"])
    registry.scan()
    registry.add_manifest(global_path)
    project_dir = root / "workspace" / "demo"
    write_yaml(
        project_dir / "project.yaml",
        project_document([{"component": "test.global_chain"}], "test.global_chain"),
    )
    manager = ProjectManager(root, registry)
    document = manager.get_document("demo")
    assert document["subcomponents"][0]["read_only"] is True
    document["subcomponents"][0]["name"] = "Must Not Persist"
    manager.put("demo", document)
    persisted = yaml.safe_load(global_path.read_text(encoding="utf-8"))
    assert persisted["name"] == "test.global_chain"


def test_new_dotted_composite_is_externalized_on_save(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    project_dir = root / "workspace" / "demo"
    write_yaml(project_dir / "project.yaml", project_document([], "orpheus.builtin.gain"))
    registry = Registry([ROOT / "components"])
    registry.scan()
    manager = ProjectManager(root, registry)
    document = manager.get_document("demo")
    document["subcomponents"] = [
        {
            "id": "demo.chain",
            "name": "Demo Chain",
            "ports": [],
            "graph": {"nodes": [], "connections": []},
        }
    ]
    manager.put("demo", document)
    root_document = yaml.safe_load((project_dir / "project.yaml").read_text(encoding="utf-8"))
    assert root_document["imports"] == ["components/demo.chain.component.yaml"]
    assert "subcomponents" not in root_document
    assert (project_dir / "components" / "demo.chain.component.yaml").is_file()


def test_f32_resource_is_materialized_for_compile_and_serialized_as_reference(
    tmp_path: Path,
) -> None:
    project_dir = tmp_path / "project"
    raw = struct.pack("<3f", 0.25, -0.5, 1.0)
    resource_path = project_dir / "assets" / "fir.f32"
    resource_path.parent.mkdir(parents=True)
    resource_path.write_bytes(raw)
    document = {
        "version": "1.0.0",
        "resources": {
            "demo.fir": {
                "file": "assets/fir.f32",
                "format": "f32le",
                "shape": [3],
                "sha256": hashlib.sha256(raw).hexdigest(),
            }
        },
        "graph": {
            "nodes": [
                {
                    "id": "source",
                    "component": "orpheus.builtin.signal_gen",
                    "params": {"channels": 1},
                },
                {
                    "id": "fir",
                    "component": "orpheus.builtin.fir",
                    "params": {
                        "channels": 1,
                        "coefficients": {"$resource": "demo.fir", "offset": 1, "count": 2},
                    },
                },
                {
                    "id": "sink",
                    "component": "orpheus.builtin.null_sink",
                    "params": {"channels": 1},
                },
            ],
            "connections": [
                {"from": "source:out", "to": "fir:in"},
                {"from": "fir:out", "to": "sink:in"},
            ],
        },
    }
    write_yaml(project_dir / "project.yaml", document)
    registry = builtin_registry()
    project = ProjectLoader(registry).load(project_dir)
    assert project.graph.nodes["fir"].params["coefficients"] == "-0.5,1"
    serialized = project_to_dict(project)
    fir_node = next(node for node in serialized["graph"]["nodes"] if node["id"] == "fir")
    assert fir_node["params"]["coefficients"] == {
        "$resource": "demo.fir",
        "offset": 1,
        "count": 2,
    }
    plan = GraphCompiler(project.registry or registry).compile(flatten_project(project))
    assert plan.node_configs["fir"]["params"]["coefficients"] == "-0.5,1"


@pytest.mark.parametrize(
    ("resource_patch", "message"),
    [
        ({"shape": [4]}, "requires 4 values"),
        ({"sha256": "0" * 64}, "sha256 mismatch"),
    ],
)
def test_resource_shape_and_hash_are_verified(
    tmp_path: Path, resource_patch: dict, message: str
) -> None:
    project_dir = tmp_path / "project"
    raw = struct.pack("<3f", 1.0, 2.0, 3.0)
    (project_dir / "assets").mkdir(parents=True)
    (project_dir / "assets" / "values.f32").write_bytes(raw)
    definition = {
        "file": "assets/values.f32",
        "format": "f32le",
        "shape": [3],
        "sha256": hashlib.sha256(raw).hexdigest(),
        **resource_patch,
    }
    write_yaml(
        project_dir / "project.yaml",
        {
            "version": "1.0.0",
            "resources": {"demo.values": definition},
            "graph": {
                "nodes": [
                    {
                        "id": "fir",
                        "component": "orpheus.builtin.fir",
                        "params": {"channels": 1, "coefficients": {"$resource": "demo.values"}},
                    }
                ],
                "connections": [],
            },
        },
    )
    with pytest.raises(ValueError, match=message):
        ProjectLoader(builtin_registry()).load(project_dir)


def test_standalone_validation_accepts_directory_project_with_imports(tmp_path: Path) -> None:
    project_dir = tmp_path / "project"
    write_yaml(
        project_dir / "components" / "chain.component.yaml",
        composite_manifest("test.chain", "orpheus.builtin.gain", "gain"),
    )
    write_yaml(
        project_dir / "project.yaml",
        project_document(["components/chain.component.yaml"], "test.chain"),
    )
    assert discover_project_files([project_dir]) == [(project_dir / "project.yaml").resolve()]
    report = validate_project(project_dir / "project.yaml", builtin_registry())
    assert report.valid, [issue.message for issue in report.issues]


def test_project_manager_reloads_clean_project_after_external_generation(tmp_path: Path) -> None:
    manager = ProjectManager(tmp_path, builtin_registry())
    record = manager.create("generated")
    assert manager.get_document("generated")["metadata"]["description"] == ""
    document = yaml.safe_load(record.path.read_text(encoding="utf-8"))
    document["metadata"]["description"] = "externally regenerated"
    previous_mtime = record.loaded_mtime_ns
    write_yaml(record.path, document)
    current_mtime = record.path.stat().st_mtime_ns
    if current_mtime == previous_mtime:
        os.utime(record.path, ns=(current_mtime + 1, current_mtime + 1))
    assert manager.get_document("generated")["metadata"]["description"] == "externally regenerated"


def test_placeholder_component_is_visible_but_never_compilable(tmp_path: Path) -> None:
    project_dir = tmp_path / "project"
    write_yaml(
        project_dir / "components" / "pending.component.yaml",
        {
            "id": "test.pending_algorithm",
            "name": "待蒸馏算法",
            "version": "1.0.0",
            "abi_version": 1,
            "package_type": "placeholder",
            "ports": [
                {"id": "in", "direction": "input", "type": "audio", "sample_format": "f32", "channels": 1},
                {"id": "out", "direction": "output", "type": "audio", "sample_format": "f32", "channels": 1},
            ],
            "blockers": [
                {"id": "golden", "gate": "golden", "reason": "参考输出尚未采集"}
            ],
        },
    )
    write_yaml(
        project_dir / "project.yaml",
        project_document(["components/pending.component.yaml"], "test.pending_algorithm"),
    )
    registry = builtin_registry()
    project = ProjectLoader(registry).load(project_dir)
    assert project.registry is not None
    assert project.registry.get("test.pending_algorithm").package_type == "placeholder"
    with pytest.raises(CompileError, match="未实现算法组件.*参考输出尚未采集"):
        GraphCompiler(project.registry).compile(project)
    project.debug_mode = True
    project.graph.connections = []
    with pytest.raises(CompileError, match="未实现算法组件.*参考输出尚未采集"):
        GraphCompiler(project.registry).compile(project)


def test_discovery_keeps_flat_projects_beside_directory_projects(tmp_path: Path) -> None:
    root = tmp_path / "examples"
    write_yaml(root / "flat.yaml", project_document([], "orpheus.builtin.gain"))
    write_yaml(
        root / "directory" / "project.yaml",
        project_document([], "orpheus.builtin.gain"),
    )
    write_yaml(root / "directory" / "distillation-index.yaml", {"version": 1})
    write_yaml(
        root / "recycled" / "old.yaml",
        project_document([], "orpheus.builtin.gain"),
    )
    assert discover_project_files([root]) == sorted(
        [
            (root / "flat.yaml").resolve(),
            (root / "directory" / "project.yaml").resolve(),
            (root / "recycled" / "old.yaml").resolve(),
        ]
    )


def test_imported_source_directory_is_forwarded_to_cmake(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project_dir = tmp_path / "project"
    component_dir = project_dir / "native" / "local"
    write_yaml(component_dir / "component.yaml", atomic_manifest("test.local"))
    (component_dir / "CMakeLists.txt").write_text(
        "add_library(test_local SHARED src/local.c)\n", encoding="utf-8"
    )
    write_yaml(
        project_dir / "project.yaml",
        project_document(["native/local/component.yaml"], "test.local"),
    )
    project = ProjectLoader(builtin_registry()).load(project_dir)
    calls: list[list[str]] = []
    builder = ComponentBuilder(ROOT, tmp_path / "build", project.registry or builtin_registry())

    def fake_run(args: list[str]):
        calls.append(args)
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(builder, "_run_cmake", fake_run)
    builder.configure_imported_components()
    external_arg = next(
        argument
        for argument in calls[0]
        if argument.startswith("-DORPHEUS_EXTRA_COMPONENT_DIRS=")
    )
    assert str(component_dir.resolve()) in external_arg
    assert str((ROOT / "components").resolve()) not in external_arg


def test_project_component_catalog_exposes_local_definition_and_readme(tmp_path: Path) -> None:
    project_dir = tmp_path / "workspace" / "demo"
    component_dir = project_dir / "components" / "local"
    write_yaml(component_dir / "component.yaml", atomic_manifest("test.local"))
    (component_dir / "README.md").write_text("# Local component\n", encoding="utf-8")
    write_yaml(
        project_dir / "project.yaml",
        {
            "version": "1.0.0",
            "imports": ["components/local/component.yaml"],
            "graph": {
                "nodes": [{"id": "local", "component": "test.local", "params": {}}],
                "connections": [],
            },
        },
    )
    with TestClient(create_app(tmp_path)) as client:
        response = client.get("/api/projects/demo/components")
        assert response.status_code == 200
        assert any(component["id"] == "test.local" for component in response.json())
        readme = client.get("/api/projects/demo/components/test.local/readme")
        assert readme.status_code == 200
        assert "Local component" in readme.text


def test_directory_example_import_copies_definitions_resources_and_notes(tmp_path: Path) -> None:
    example = tmp_path / "examples" / "directory_demo"
    write_yaml(
        example / "components" / "chain.component.yaml",
        composite_manifest("demo.chain", "orpheus.builtin.gain", "gain"),
    )
    write_yaml(
        example / "project.yaml",
        project_document(["components/chain.component.yaml"], "demo.chain"),
    )
    (example / "assets").mkdir(parents=True)
    (example / "assets" / "marker.bin").write_bytes(b"asset")
    (example / "notes.md").write_text("directory notes\n", encoding="utf-8")
    registry = Registry([ROOT / "components"])
    registry.scan()
    manager = ProjectManager(tmp_path, registry)
    assert "directory_demo" in manager.list_examples()
    record = manager.create("imported", from_example="directory_demo")
    assert record.project.metadata["name"] == "imported"
    assert (record.directory / "components" / "chain.component.yaml").is_file()
    assert (record.directory / "assets" / "marker.bin").read_bytes() == b"asset"
    assert (record.directory / "notes.md").read_text(encoding="utf-8") == "directory notes\n"
    assert {sub.id for sub in record.project.subcomponents} == {"demo.chain"}