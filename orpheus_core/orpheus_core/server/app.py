"""FastAPI application exposing Orpheus core services to the UI."""

from __future__ import annotations

import json
import re
import shutil
import threading
import subprocess
import sys
import tempfile
import uuid
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
from typing import Any
from urllib.parse import quote

import time
import yaml
import jsonschema

from fastapi import Body, FastAPI, File, Header, HTTPException, Query, Request, Response, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel, StrictInt, Field
from starlette.convertors import Convertor, register_url_convertor
from starlette.background import BackgroundTask

from orpheus_core.bridge import (
    AsyncFileLogSink,
    BridgeCapabilities,
    BridgeSession,
    DuplexMode,
    LengthPrefixCodec,
    TransportAdapterRegistry,
    default_hlos_adapters,
    local_pipe_address,
)
from orpheus_core.builder import BuildError, ComponentBuilder, run_cmake_with_msvc_env
from orpheus_core.generated_build import build_generated_project
from orpheus_core.compiler import Backend, CompileError, ExecutionPlan, GraphCompiler
from orpheus_core.distill_topology import build_topology
from orpheus_core.generator import CodeGenerator
from orpheus_core.graph_roles import component_role
from orpheus_core.lesson import evaluate_lesson
from orpheus_core.interfaces import preview_interfaces
from orpheus_core.project import ProjectLoader
from orpheus_core.registry import ComponentInfo, Registry
from orpheus_core.server.manager import ProjectError, ProjectManager, ProjectRecord
from orpheus_core.server.component_resources import resource_files, read_resource
from orpheus_core.i18n import localize_component_dict, localized_component_meta, localized_readme_path
from orpheus_core.build_state import build_lock, BuildStateError
from orpheus_core.component_lifecycle import component_status, validate_component, regenerate_component
from orpheus_core.component_codegen import check_generated
from orpheus_core.server.debug_session import DebugSessionManager, debug_owner
from orpheus_core.server.edit_lease import EDIT_HEADER, install_edit_lease
from orpheus_core.server.bridge_process_session import ProcessBridgeSession, describe_native_exit
from orpheus_core.server.session_manager import RuntimeSessionManager
from orpheus_core.server.local_release_adapter import WARNING as LOCAL_INLINE_WARNING, inline_project
from orpheus_core.server.debug_catalog import source_debug_profile
from orpheus_core.source_taxonomy import source_family
from orpheus_core.subgraph import flatten_project
from orpheus_core.todos import collect_todos
from orpheus_core.tuning_import import inspect_model
from orpheus_core.server.editor_tuning import EditorTuning, EditorTuningError, MAX_UPLOAD
from orpheus_core.server import live_observation
from orpheus_core.server.observation import workbench_profile, observation_targets, prepare_observation, observation_summary, validate_observation, observation_identity

RUN_TIMEOUT_SECONDS = 60
DEVICES_CACHE_SECONDS = 30
DEVICE_COMPONENTS = {"orpheus.builtin.device_in", "orpheus.builtin.device_out"}
COMPONENT_SCRIPTS = Path(__file__).resolve().parents[3] / "scripts"


class ComponentActionRequest(BaseModel):
    expected_hash: str


class SourceComponentRequest(BaseModel):
    configuration: str
    expected_sha256: str | None = None


class SourceComponentRunRequest(BaseModel):
    expected_sha256: str


class ProjectNameConvertor(Convertor[str]):
    """URL 单段以冒号表示目录分隔，避免工程名与 /files 等操作路由歧义。"""

    regex = "[^/]+"

    def convert(self, value: str) -> str:
        return value.replace(":", "/")

    def to_string(self, value: str) -> str:
        return value.replace("/", ":")


register_url_convertor("project_name", ProjectNameConvertor())


def _project_url(name: str) -> str:
    return "/api/projects/" + quote(name.replace("/", ":"), safe="")


def _session_log_path(rec: ProjectRecord, endpoint: str) -> Path:
    return rec.directory / "logs" / f"{endpoint}.log"


def _session_log_sink(rec: ProjectRecord, endpoint: str) -> AsyncFileLogSink:
    return AsyncFileLogSink(
        _session_log_path(rec, endpoint), include_timestamp=True,
    )


def _archive_completed_run(rec: ProjectRecord, endpoint: str,
                           stdout: str, stderr: str) -> str:
    sink = _session_log_sink(rec, endpoint)
    for line in stdout.splitlines():
        sink.emit(f"STDOUT {line}")
    for line in stderr.splitlines():
        sink.emit(f"STDERR {line}")
    sink.close()
    return _session_log_path(rec, endpoint).relative_to(rec.directory).as_posix()


def _wav_total_frames(path: Path) -> int:
    try:
        import wave

        with wave.open(str(path), "rb") as w:
            return w.getnframes()
    except Exception:
        return 0


def _parse_probe_lines(stdout: str) -> list[dict[str, Any]]:
    """Parse probe lines printed by the offline host.

    - `PROBE <node> <param> <value>`: scalar value (float or raw string)
    - `PROBE_JSON <node> <param> <json>`: structured value (array/object/number)
    """
    probes = []
    for line in stdout.splitlines():
        parts = line.split(maxsplit=3)
        if len(parts) == 4 and parts[0] == "PROBE":
            try:
                value: Any = float(parts[3])
            except ValueError:
                value = parts[3]
            probes.append({"node": parts[1], "param": parts[2], "value": value})
        elif len(parts) == 4 and parts[0] == "PROBE_JSON":
            try:
                value = json.loads(parts[3])
            except (json.JSONDecodeError, ValueError):
                value = parts[3]
            probes.append({"node": parts[1], "param": parts[2], "value": value})
    return probes


class CreateProjectRequest(BaseModel):
    name: str
    from_example: str | None = None
    model_project: bool = False


class InterfacePreviewRequest(BaseModel):
    document: dict[str, Any]
    view_key: str = "main"


class StaticTimingRequest(BaseModel):
    model_id: str | None = None
    document: dict[str, Any] | None = None


class CanvasCoordinates(BaseModel):
    x: float
    y: float


class CanvasPosition(BaseModel):
    component: str
    position: CanvasCoordinates


class CanvasPositionPatch(BaseModel):
    view: str
    nodes: dict[str, CanvasPosition]


class RtFaultClearRequest(BaseModel):
    session_id: str = Field(min_length=1)
    index: int = Field(ge=0, le=0xFFFFFFFF)
    generation: int = Field(ge=0, le=0xFFFFFFFF)
    mask: int = Field(default=0xFFFFFFFF, ge=0, le=0xFFFFFFFF)


class RtParamRequest(BaseModel):
    session_id: str | None = None
    node: str
    param: str
    value: float | int | str


class RtParameterAddress(BaseModel):
    node: str
    key: str


class RtParameterReadRequest(BaseModel):
    session_id: str = Field(min_length=1)
    targets: list[RtParameterAddress] = Field(min_length=1, max_length=64)


class RtBulkRequest(BaseModel):
    session_id: str | None = None
    node: str
    key: str
    values: list[StrictInt | float]


class RtIdRequest(BaseModel):
    id: int


class RtWriteRequest(BaseModel):
    id: int
    value: float | int | str


class RtWriteBulkRequest(BaseModel):
    session_id: str | None = None
    id: int
    values: list[StrictInt | float]


class RtReadBulkRequest(BaseModel):
    node: str | None = None
    key: str | None = None
    id: int | None = None


class RtStartRequest(BaseModel):
    """启动本机宿主，或连接串口/TCP/本地 Pipe 上的已有 Endpoint。"""
    target: str = "local"
    port: str | None = None
    baud: int = 921600
    host: str = "127.0.0.1"
    network_port: int | None = None
    pipe_address: str | None = None
    duplex: str = "half"
    probe_interval_ms: float = 200.0


class RtMsgRequest(BaseModel):
    hex: str


class DistillImportRequest(BaseModel):
    yaml: str


class ProjectNotesRequest(BaseModel):
    content: str


class NodeNotesRequest(BaseModel):
    notes: dict[str, str]


def _component_to_dict(info: ComponentInfo, builtin_root: Path | None = None,
                       lang: str | None = None) -> dict[str, Any]:
    m = info.manifest
    family = source_family(info)
    source_metadata = {}
    if family:
        source_metadata["source_family"] = family
    if family or m.get("clock_source"):
        source_metadata["source_capabilities"] = {
            "clock_source": m.get("clock_source", False),
            **source_debug_profile(info, builtin_root),
        }
    data = {
        **source_metadata,
        "graph_role": component_role(m),
        **({"trigger_cadence": m["trigger_cadence"]} if m.get("trigger_cadence") else {}),
        "id": info.id,
        "version": info.version,
        "abi_version": info.abi_version,
        "package_type": info.package_type,
        "blockers": m.get("blockers", []),
        "name": m.get("name", info.id),
        "category": m.get("category", "未分类"),
        "category_key": m.get("category", "未分类"),
        "order": m.get("order", 0),
        "palette_level": m.get("palette_level", "common"),
        "description": m.get("description", ""),
        "clock_source": m.get("clock_source", False),
        "declared_interfaces": "interfaces" in m,
        "platforms": info.platforms,  # 平台限制（空=全平台）；UI 平台徽标与 alter 提示用
        "ports": m.get("ports", []),
        "parameters": m.get("parameters", []),
        "bulk_slots": m.get("bulk_slots", []),
        "custom_handles": m.get("custom_handles", []),
        "bridge_config": m.get("bridge_config", False),
        "ui_hidden": m.get("ui_hidden", False),
        "user_owned": m.get("user_owned", False),
    }
    if lang:
        data = localize_component_dict(info, data, lang)
    return data


def _runtime_exe_name() -> str:
    return "orpheus_runtime.exe" if sys.platform == "win32" else "orpheus_runtime"


def create_app(project_root: Path, *,
               transport_adapters: TransportAdapterRegistry | None = None) -> FastAPI:
    root = Path(project_root).resolve()
    app = FastAPI(title="Orpheus Server", version="0.1.0")
    install_edit_lease(app)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:3000", "http://127.0.0.1:3000"],
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["ETag"],
    )

    registry = Registry()
    registry.add_search_path(root / "components")
    registry.scan()
    manager = ProjectManager(root, registry)
    builder = ComponentBuilder(root, root / "build", registry)
    rt_sessions = RuntimeSessionManager()
    tuning = EditorTuning(root)
    debug = DebugSessionManager(manager, registry, rt_sessions, app.state.edit_lease)
    hlos_adapters = transport_adapters or default_hlos_adapters()
    state: dict[str, Any] = {}

    @app.on_event("shutdown")
    def shutdown_sessions() -> None:
        try:
            debug.stop_all()
        finally:
            rt_sessions.stop_all()

    # ------------------------------------------------------------- helpers

    def compile_record(rec: ProjectRecord, target: str | None = None, *,
                       backend: Backend | None = None, local_inline: bool = False) -> tuple[ExecutionPlan, Path]:
        """Flatten subcomponents, compile to a plan, and write plan.json.

        target：目标平台覆盖（None=工程 target 字段/auto）。平台解析（alter 组
        激活、平台交集校验）在 GraphCompiler.compile 内部完成。"""
        try:
            source_project = rec.project
            source_revision = rec.revision
            # Freeze the selected environment with the project being compiled,
            # before any local lowering or asynchronous build/launch. It is
            # host diagnostic metadata, not part of the native plan identity.
            active = source_project.extra.get("active_environment")
            execution_environment = active if isinstance(active, str) and active else None
            project = inline_project(source_project, manager.workspace) if local_inline else source_project
            project_registry = project.registry or registry
            flat = flatten_project(project)
            plan = GraphCompiler(project_registry).compile(flat, target=target, backend=backend)
            plan.execution_environment = execution_environment
            plan.execution_project_revision = source_revision
        except CompileError as exc:
            raise HTTPException(status_code=400, detail=f"compile error: {exc}") from exc
        compat = project is not source_project
        if compat:
            plan.warnings.append(LOCAL_INLINE_WARNING)
        plan_path = rec.path.with_suffix(".inline-run.plan.json" if compat else ".plan.json")
        with open(plan_path, "w", encoding="utf-8") as f:
            json.dump(plan.__dict__, f, indent=2, ensure_ascii=False)
        rec.dirty = False
        return plan, plan_path

    def require_task_release_adapter(plan: ExecutionPlan) -> None:
        if any(r["policy"] == "external" for r in getattr(plan, "model_releases", ())):
            raise HTTPException(status_code=400, detail="外部调度需要宿主适配器，请生成工程并注册任务释放回调。")
        if plan.task_release_routes or plan.task_release_targets:
            raise HTTPException(
                status_code=400,
                detail="此工程含有公开 Task 入口或时钟树释放绑定。默认宿主不能代替释放适配器；"
                       "请生成 C 工程并接入直接调用或排队适配器。",
            )

    def require_single_source_host(plan: ExecutionPlan) -> None:
        require_task_release_adapter(plan)
        if plan.flow_mode == "task_sequence" and sum(not t.get("activation") for t in plan.tasks) > 1:
            raise HTTPException(
                status_code=400,
                detail="本机默认宿主暂不自动分派多个 Source 的独立 Task；"
                       "请使用各 Task 的动态/生成入口接入对应驱动。"
                       "仍可编译或生成，不允许全局入口伪造多时钟同步。",
            )

    def start_process_bridge(name: str, rec: ProjectRecord, argv: list[str],
                             plan: ExecutionPlan, log_name: str,
                             auto_stop_after: float | None = None) -> ProcessBridgeSession:
        device = log_name in {"dynamic-device", "generated-device", "dynamic-local"}
        with debug.starting(name, device):
            session = ProcessBridgeSession(
                argv, rec.directory, plan.id_map,
                expected_graph_hash=plan.bridge_identity["graph_hash"], expected_id_map_hash=plan.bridge_identity["id_map_hash"],
                log_path=_session_log_path(rec, log_name),
                auto_stop_after=auto_stop_after,
            )
            # This describes the actual host launch and compiler plan. File
            # input can override native frame count; the existing server
            # deadline still follows auto_stop_after and is disclosed separately.
            configure = getattr(session, "configure_execution", None)
            if configure is not None:
                paced = log_name == "dynamic-paced"
                file_input = any(cfg["component"] in {"orpheus.builtin.wav_in", "orpheus.builtin.mp3_in"}
                                 for cfg in plan.node_configs.values())
                duration_source = ("file_input" if file_input else "plan" if plan.duration_frames
                                   else "host_default") if paced else "unbounded"
                frames = (plan.duration_frames or plan.sample_rate * 10) if paced else None
                configure(mode="offline_live" if paced else "realtime",
                          planned_frames=frames, sample_rate=plan.sample_rate,
                          duration_source=duration_source, time_cap_seconds=auto_stop_after,
                          environment=getattr(plan, "execution_environment", None),
                          project_revision=getattr(plan, "execution_project_revision", None))
            session.execution_note = LOCAL_INLINE_WARNING if LOCAL_INLINE_WARNING in plan.warnings else None
            session.uses_audio_device = device
            session.uses_local_component_build = Path(argv[0]).resolve().is_relative_to((root / "build").resolve())
            try:
                if hasattr(session, "bind_parameter_aliases"):
                    session.bind_parameter_aliases(getattr(plan, "parameter_aliases", []))
                rt_sessions.adopt(name, session)
            except Exception:
                session.close()
                raise
            return session

    def session_execution(session) -> dict[str, Any]:
        metadata = getattr(session, "execution_metadata", None)
        return {"execution": metadata()} if metadata is not None else {}

    def run_bridge_batch(rec: ProjectRecord, argv: list[str], plan: ExecutionPlan, log_name: str,
                         timeout_seconds=RUN_TIMEOUT_SECONDS):
        """全速处理结束后经同一Bridge读取状态，再STOP收尾落盘。"""
        session = ProcessBridgeSession(argv, rec.directory, plan.id_map,
            expected_graph_hash=plan.bridge_identity["graph_hash"], expected_id_map_hash=plan.bridge_identity["id_map_hash"],
            log_path=_session_log_path(rec, log_name), probe_interval=0)
        try:
            deadline = time.monotonic() + timeout_seconds
            state = session.execution_state()
            while state == 0:
                if time.monotonic() > deadline:
                    raise RuntimeError("批处理等待完成超时")
                time.sleep(0.02)
                state = session.execution_state()
            session.poll_faults()
            if state != 2:
                # 录制已保留选定的数组，停止推进后无法再为 BULK 创建下一块快照。
                session.poll_observations(include_bulk="--observe-config" not in argv, live_bulk=False)
            snapshot = session.snapshot()
        except Exception:
            session.stop(timeout=1)
            raise
        session.stop(timeout=timeout_seconds)
        snapshot = session.snapshot()
        failed = snapshot["endpoint_faulted"] or any(entry["flags"] for entry in snapshot["faults"])
        code = session.proc.returncode or (1 if failed else 0)
        result = subprocess.CompletedProcess(argv,code,"", "\n".join(snapshot["logs"]))
        probes = [{"node":node,"param":key,"value":value}
                  for node,values in snapshot["probes"].items() for key,value in values.items()]
        return result, snapshot, probes

    def flattened_project(rec: ProjectRecord):
        try:
            return flatten_project(rec.project)
        except CompileError as exc:
            raise HTTPException(status_code=400, detail=f"compile error: {exc}") from exc

    def generate_record(rec: ProjectRecord, *, for_default_host: bool = False):
        """生成独立 C 工程（不构建/运行）。

        宿主形态由平台解析结果决定：含设备组件（win 平台）→ miniaudio 实时宿主
        （host_win.c，生成即可在 PC 直连声卡运行）；含 embed_in/embed_out（dsp
        平台）→ 文件时钟骨架 + platform_io.c 适配模板。平台不可达/断链由
        resolve 在编译期报错，此处不再另行拦截设备组件。"""
        plan, _ = compile_record(rec, backend="generated")
        if for_default_host:
            require_task_release_adapter(plan)
        gen_dir = rec.directory / "generated"
        try:
            with build_lock(gen_dir / "build"):
                changes = CodeGenerator(rec.project.registry or registry, root).generate(plan, gen_dir)
        except (BuildStateError, OSError) as exc:
            raise HTTPException(409, f"生成工程失败：{exc}") from exc
        return plan, gen_dir, changes

    def require_project_idle(name: str) -> None:
        debug.check_run(name)
        if rt_sessions.is_busy(name):
            raise HTTPException(409, "请先停止当前工程正在运行或启动的会话")

    def reserve_project_launch(name: str, *, debug_open: bool = False):
        if not debug_open:
            debug.check_run(name)
        try:
            return rt_sessions.reserve(name, runtime=not debug_open)
        except RuntimeError as exc:
            raise HTTPException(409, "请先停止当前工程正在运行或启动的会话") from exc

    @contextmanager
    def project_launch(name: str, *, debug_open: bool = False):
        token = reserve_project_launch(name, debug_open=debug_open)
        try:
            yield
        finally:
            rt_sessions.release(name, token)

    def require_build_idle():
        names = rt_sessions.running_names() + debug.running_names()
        if names:
            raise HTTPException(409, "请先停止持有动态库的运行会话，再构建组件：" + "、".join(names))

    def ensure_components_generated(rec: ProjectRecord, plan: ExecutionPlan,
                                    project_builder: ComponentBuilder) -> list[str]:
        """构建/运行前自动刷新生成区过期或缺失的源码组件。

        生成区由代码生成器全权拥有，重新生成是确定性的、不触碰用户文件；
        声明校验不过的组件跳过（留给构建阶段报清晰错误）。返回自动生成的
        组件 ID 列表。"""
        regenerated = []
        component_ids = sorted(cid for cid, implementation in plan.implementations.items()
                               if implementation["kind"] == "source")
        for cid in component_ids:
            info = project_builder.registry.get(cid)
            if info is None or info.package_type != "source" or "interfaces" not in info.manifest:
                continue
            if info.manifest.get("execution", {}).get("none"):
                continue
            # Code generation only needs a valid declaration and generated
            # source check. Do not hash the DLL, ABI and toolchain here; the
            # following build transaction performs that verification once.
            try:
                validate_component(info)
            except (ValueError, OSError, yaml.YAMLError, jsonschema.ValidationError):
                continue  # Keep the build-stage declaration error actionable.
            try:
                check_generated(info.manifest_path)
            except (ValueError, OSError, yaml.YAMLError, jsonschema.ValidationError):
                regenerate_component(info)
            else:
                continue
            installed = registry.get(cid)
            if installed and installed.manifest_path.resolve() == info.manifest_path.resolve():
                registry.add_manifest(info.manifest_path, replace=True)
            manager.invalidate_cached_projects()
            regenerated.append(cid)
        return regenerated

    def ensure_components_built(rec: ProjectRecord, plan: ExecutionPlan,
                                on_progress=None, *, runtime_target=None) -> list[str]:
        """验证声明后，统一构建实际选中的源码组件和可选宿主。

        ComponentBuilder 在同一构建锁内检查输入/产物内容，批量构建，并在
        发布收据前复核全部请求的目标。运行中的 DLL 不允许被替换。
        on_progress(message, progress=None)：(done, total) 以批次为单位。"""
        built = []
        project_builder = ComponentBuilder(root, root / "build", rec.project.registry or registry)
        try:
            with build_lock(root / "build"):
                relevant = set(rec.dependency_versions) - set(rec.project.layout_files)
                def declarations_unchanged():
                    current = rec.current_dependency_versions()
                    return all(current.get(path, (0, 0, ""))[2] == rec.dependency_versions[path][2] for path in relevant)
                if not declarations_unchanged():
                    raise BuildError("工程或组件声明在编译计划后发生变化，请重新检查后构建")
                component_ids = sorted(cid for cid, implementation in plan.implementations.items()
                                       if implementation["kind"] == "source")
                auto_regenerated = ensure_components_generated(rec, plan, project_builder)
                if auto_regenerated:
                    plan.warnings.append(
                        "以下组件的代码生成区已过期或缺失，已自动生成："
                        + "、".join(auto_regenerated))
                for cid in component_ids:
                    info = project_builder.registry.get(cid)
                    fresh = validate_component(info)
                    if fresh.manifest != info.manifest:
                        project_builder.registry.add_manifest(info.manifest_path, replace=True)
                        installed = registry.get(cid)
                        if installed and installed.manifest_path.resolve() == info.manifest_path.resolve():
                            registry.add_manifest(info.manifest_path, replace=True)
                        manager.invalidate_cached_projects()
                        raise BuildError(f"组件 {cid} 的声明缓存与磁盘不一致，请刷新工程后重新检查")
                built = project_builder.build_components(
                    component_ids, runtime_target=runtime_target,
                    before_build=require_build_idle, on_progress=on_progress)
                if not declarations_unchanged():
                    current = rec.current_dependency_versions()
                    changed = sorted(str(p) for p in relevant
                                     if current.get(p, (0, 0, ""))[2] != rec.dependency_versions[p][2])
                    raise BuildError("工程组件在构建期间发生变化，未启动运行；请刷新后重试"
                                     + (f"（变化文件：{'、'.join(changed)}）" if changed else ""))
        except (BuildError, BuildStateError, OSError, ValueError, yaml.YAMLError, jsonschema.ValidationError) as exc:
            raise HTTPException(400, f"组件构建失败：{exc}") from exc
        return built

    def ensure_dynamic_built(rec, plan, target: str, exe_name: str, on_progress=None):
        output = root / "build" / exe_name
        built = ensure_components_built(rec, plan, on_progress=on_progress,
                                        runtime_target=(target, output))
        return output, built

    def ensure_target_built(target: str, exe_name: str) -> Path:
        try:
            return builder.build_runtime_target(target, root / "build" / exe_name, before_build=require_build_idle)
        except (BuildError, OSError) as exc:
            raise HTTPException(500, f"宿主构建失败：{exc}") from exc

    def safe_project_file(name: str, relpath: str) -> Path:
        pdir = manager.project_dir(name).resolve()
        target = (pdir / relpath).resolve()
        if not target.is_relative_to(pdir):
            raise HTTPException(status_code=400, detail="invalid file path")
        if not target.is_file():
            raise HTTPException(status_code=404, detail=f"file not found: {relpath}")
        return target

    def editor_tuning_binding(rec, plan=None, *, local_inline=True):
        project=inline_project(rec.project,manager.workspace) if local_inline else rec.project
        if plan is None:
            flat=flatten_project(rec.project)
            active,_=GraphCompiler(rec.project.registry or registry).prepare_debug_project(flat)
            target="win" if any(n.component in DEVICE_COMPONENTS for n in active.graph.nodes.values()) else None
        else: target=plan.target
        return inspect_model(project,project.registry or registry,target=target,backend="dynamic",compiled_plan=plan)

    def editor_tuning_record(name):
        try:return manager.get(name)
        except ProjectError as exc:raise HTTPException(exc.status_code,exc.message) from exc

    def editor_tuning_live(rec):
        session=rt_sessions.get(rec.name)
        if session is None or not session.running:
            return {"running":False,"supported":False,"bulk_supported":False},None
        launch=getattr(session,"tuning_live_launch",None)
        reason=None
        if launch is None or not getattr(session,"hot_tuning_supported",False):
            reason="宿主不支持热切换，或上次切换结果未确认；请停止并重启后再试。"
        elif rec.dirty or rec.revision!=getattr(session,"tuning_live_revision",None):
            reason="保存的工程版本与实际运行的宿主不一致；请重启运行后再切换调音。"
        live={"running":True,"supported":reason is None,"reason":reason,
              "session_id":session.session_id,"run_id":launch.run_id if launch else None,
              "bulk_supported":reason is None and bool(getattr(session,"hot_tuning_bulk_supported",False)),
              "bulk_inventory_verified":launch is not None and launch.registered_runtime_slots is not None,
              "active_group_ids":getattr(session,"hot_active_groups",None),
              "active_filename":getattr(session,"hot_active_filename",None),
              "hot_switched":getattr(session,"hot_switched",False)}
        return live,session if reason is None else None

    def editor_tuning_mutation_binding(rec):
        live,session=editor_tuning_live(rec)
        if live["running"]:
            if session is None:raise HTTPException(409,live["reason"])
            return session.tuning_live_launch.binding
        return editor_tuning_binding(rec)

    def editor_tuning_status(rec,binding=None):
        error=None
        live,session=editor_tuning_live(rec)
        # Use exactly the compiled binding retained by the active host, not
        # a newly constructed graph with different running semantics.
        if session is not None:
            binding=session.tuning_live_launch.binding
        if binding is None:
            try:binding=editor_tuning_binding(rec)
            except Exception as exc:error=str(exc)
        usable=binding is not None and not binding.plan.task_release_routes and not binding.plan.task_release_targets and not (binding.plan.flow_mode=="task_sequence" and len(binding.plan.tasks)>1)
        device=bool(binding and any(c["component"] in DEVICE_COMPONENTS for c in binding.plan.node_configs.values()))
        support={"offline":usable and not device,"paced":usable and not device,"device":usable and device,
                 "debug":False,"generated":False,"serial":False,"advanced_realtime":False}
        try:return tuning.status(rec,binding,error,support,live,
            registered_runtime_slots=session.tuning_live_launch.registered_runtime_slots if session is not None else None)
        except EditorTuningError as exc:raise HTTPException(exc.status_code,str(exc)) from exc

    def editor_tuning_begin(rec,plan=None,*,local_inline=True,prepare=False,run_id=None,generation=None,defaults_only=False):
        try:binding=editor_tuning_binding(rec,plan,local_inline=local_inline)
        except Exception as exc:
            if prepare or tuning.selected(rec):raise HTTPException(409,f"当前工程无法生成调音绑定：{exc}") from exc
            return None
        try:return tuning.begin(rec,binding,prepare=prepare,run_id=run_id,generation=generation,defaults_only=defaults_only)
        except EditorTuningError as exc:raise HTTPException(exc.status_code,str(exc)) from exc

    def editor_tuning_finish(rec,launch,*,error=None,post=False):
        if launch is not None:
            try:tuning.finish(rec,launch,error=error,post=post)
            except Exception as exc:
                if launch.selected:raise HTTPException(500,f"调音回执无法确认：{exc}") from exc
        return editor_tuning_status(rec,launch.binding if launch else None)

    def editor_tuning_guard(rec,mode):
        try:tuning.guard_unsupported(rec,mode)
        except EditorTuningError as exc:raise HTTPException(exc.status_code,str(exc)) from exc

    def editor_tuning_args(launch,plan_path,*,post=False,device=False):
        return (launch.plan,launch.arguments(post=post,device=device)) if launch else (plan_path,[])

    # Prepare-only is deliberately narrower than Run: reviewed stock numerical
    # components and known host I/O wrappers only. User/custom native prepare
    # callbacks are arbitrary code and cannot be promised side-effect-free.
    PREPARE_SAFE = frozenset("""wav_in mp3_in wav_out device_in device_out gain gain_ramper linear_gain
        exponential_gain slot_gain bass midrange treble balance matrix_mul channel_router channel_selector
        deinterleave interleave same_tick_mux parameter_source linked_dynamics probe_rms probe_peak
        probe_fft probe_scope mixer iir iir_bank biquad biquad_bank fir fir_bank delay delay_line fifo
        circular_buffer overlap_add window signal_gen sweep_gen constant_source task_source buffer_source
        linkedwitz_riley linkwitz_riley lr4 limiter compressor soft_clipper input_select null_sink
        bulk_constant bulk_interleave bulk_deinterleave trigger_divider trigger_selector scalar_memory
        rfft ifft halfcomplex_decode halfcomplex_encode complex_gain_split complex_power
        complementary_coefficients trapezoid_ratio dual_trapezoid_smooth delta_hold bulk_ring_delay""".split())

    def editor_prepare_shadow(rec,launch):
        trusted=(root/"components"/"orpheus"/"builtin").resolve()
        plan=json.loads(launch.plan.read_text(encoding="utf-8"))
        for node,cfg in plan["node_configs"].items():
            cid=cfg["component"]
            info=launch.binding.registry.get(cid)
            if (not cid.startswith("orpheus.builtin.") or cid.rsplit(".",1)[-1] not in PREPARE_SAFE
                    or info is None or not info.root_dir.resolve().is_relative_to(trusted)):
                raise HTTPException(409,f"准备快照尚未审查组件 {cid} 的 prepare/destroy 副作用；请正常运行后导出快照")
            params=cfg.get("params",{})
            if cid in {"orpheus.builtin.wav_in","orpheus.builtin.mp3_in"}:
                source=(rec.directory/str(params.get("file_path",""))).resolve()
                if not source.is_relative_to(rec.directory.resolve()) or not source.is_file():
                    raise HTTPException(409,"准备快照的输入音频必须是工程目录内的真实文件")
                params["file_path"]=str(source)
            elif cid=="orpheus.builtin.wav_out":
                params["file_path"]="" # prepare/destroy cannot create or truncate project WAVs
        # The original host plan remains the trusted model identity. The only
        # shadow changes are nonnumeric file I/O paths for the isolated prepare.
        path=launch.directory/"prepare.plan.json"
        path.write_text(json.dumps(plan,ensure_ascii=False,allow_nan=False),encoding="utf-8")
        cwd=launch.directory/"prepare-cwd";cwd.mkdir()
        return path,cwd

    # ------------------------------------------------------------- routes

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        return {"status": "ok", "project_root": str(root)}

    @app.get("/api/projects/{name:project_name}/tuning/status")
    def get_editor_tuning(name: str):
        return editor_tuning_status(editor_tuning_record(name))

    @app.post("/api/projects/{name:project_name}/tuning/import")
    def import_editor_tuning(name: str,file: UploadFile,generation: str|None=None):
        rec=editor_tuning_record(name);debug.check_run(name)
        try:
            binding=editor_tuning_mutation_binding(rec)
            data=file.file.read(MAX_UPLOAD+1)
            tuning.import_file(rec,binding,file.filename,data,generation=generation)
            return editor_tuning_status(rec,binding)
        except EditorTuningError as exc:raise HTTPException(exc.status_code,str(exc)) from exc
        except HTTPException:raise
        except Exception as exc:raise HTTPException(400,f"导入调音文件失败：{exc}") from exc
        finally:file.file.close()

    @app.post("/api/projects/{name:project_name}/tuning/select")
    def select_editor_tuning(name: str,body: dict=Body(...)):
        rec=editor_tuning_record(name);debug.check_run(name)
        try:
            ids=body.get("group_ids")
            if ids:
                binding=editor_tuning_mutation_binding(rec)
            else:
                live,_=editor_tuning_live(rec)
                if live["running"] and not live["supported"]:raise HTTPException(409,live["reason"])
                binding=None
            tuning.select(rec,binding,ids,generation=body.get("generation"))
            return editor_tuning_status(rec,binding)
        except EditorTuningError as exc:raise HTTPException(exc.status_code,str(exc)) from exc
        except HTTPException:raise
        except Exception as exc:raise HTTPException(400,f"调音组选取失败：{exc}") from exc

    @app.delete("/api/projects/{name:project_name}/tuning/selection")
    def clear_editor_tuning(name: str,generation: str|None=None):
        rec=editor_tuning_record(name);debug.check_run(name)
        live,_=editor_tuning_live(rec)
        if live["running"] and not live["supported"]:raise HTTPException(409,live["reason"])
        try:tuning.clear(rec,generation=generation)
        except EditorTuningError as exc:raise HTTPException(exc.status_code,str(exc)) from exc
        return editor_tuning_status(rec)

    @app.post("/api/projects/{name:project_name}/tuning/hot_apply")
    def hot_apply_editor_tuning(name: str,body: dict=Body(...)):
        rec=editor_tuning_record(name);debug.check_run(name)
        live,session=editor_tuning_live(rec)
        if session is None:
            raise HTTPException(409,live.get("reason") or "No active host supporting hot tuning.")
        session_id=body.get("session_id")
        if session_id!=session.session_id:
            raise HTTPException(409,"运行会话已变化，请刷新状态后再尝试热切换。")
        try:
            launch=tuning.begin_hot(rec,session.tuning_live_launch.binding,
                session_id=session_id,run_id=session.tuning_live_launch.run_id,
                generation=body.get("generation"),bulk_supported=live["bulk_supported"],
                registered_runtime_slots=session.tuning_live_launch.registered_runtime_slots)
        except EditorTuningError as exc:raise HTTPException(exc.status_code,str(exc)) from exc
        receipt=None;error=None
        try:
            if rt_sessions.get(name) is not session or not session.running or session.session_id!=launch.session_id:
                raise RuntimeError("运行会话已变化，未发起热切换。")
            if launch.bulk_slots:
                receipt=session.apply_hot_tuning(str(launch.path),launch.expected_entries,includes_bulk=True)
            else:
                receipt=session.apply_hot_tuning(str(launch.path),launch.expected_entries)
            if rt_sessions.get(name) is not session or not session.running or session.session_id!=launch.session_id:
                receipt=None
                raise RuntimeError("Runtime session changed before its result could be accepted.")
            outcome=receipt["outcome"]
            if outcome==0:
                session.hot_active_groups=[launch.group_id]
                session.hot_active_filename=launch.filename
                session.hot_switched=True
            elif outcome==1:error="宿主拒绝该组且没有写入，保留之前的调音。"
            elif outcome==2:error="宿主已回滚并恢复播放，保留之前的调音。"
            else:
                session._hot_tuning_uncertain=True
                session.hot_active_groups=None;session.hot_active_filename=None
                session.hot_switched=True
                error="宿主发生故障或无法确认回滚；请停止并重启后再切换。"
        except Exception as exc:
            receipt=None
            session._hot_tuning_uncertain=True
            session.hot_active_groups=None;session.hot_active_filename=None
            session.hot_switched=True
            error=f"热切换结果未确认，禁止在本次会话中重试；请停止并重启：{exc}"
        finally:
            try:tuning.finish_hot(rec,launch,result=receipt,error=error)
            except Exception as exc:
                session._hot_tuning_uncertain=True
                raise HTTPException(500,"Failed to persist the hot tuning receipt; stop and restart before further tuning.") from exc
        return editor_tuning_status(rec)

    @app.post("/api/projects/{name:project_name}/tuning/prepare")
    def prepare_editor_tuning(name: str,body: dict|None=Body(None)):
        rec=editor_tuning_record(name);debug.check_run(name);require_build_idle()
        defaults_only=(body or {}).get("defaults_only",False)
        if type(defaults_only) is not bool:raise HTTPException(400,"defaults_only must be boolean")
        if editor_tuning_live(rec)[0]["running"]:
            raise HTTPException(409,"Stop the current Runtime before preparing an independent snapshot.")
        launch=editor_tuning_begin(rec,prepare=True,generation=(body or {}).get("generation"),defaults_only=defaults_only)
        try:
            plan=launch.binding.plan
            shadow,cwd=editor_prepare_shadow(rec,launch)
            device=any(c["component"] in DEVICE_COMPONENTS for c in plan.node_configs.values())
            if device and len(plan.tasks)<=1 and not (plan.task_release_routes or plan.task_release_targets):
                suffix=".exe" if sys.platform=="win32" else ""
                exe,_=ensure_dynamic_built(rec,plan,"orpheus_rt_host",f"orpheus_rt_host{suffix}")
                args=[str(exe),str(shadow),str(root/"build"/"components"),str(plan.sample_rate),str(plan.block_size),*launch.arguments(prepare=True,device=True)]
            else:
                exe,_=ensure_dynamic_built(rec,plan,"orpheus_runtime",_runtime_exe_name())
                args=[str(exe),str(shadow),str(root/"build"/"components"),*launch.arguments(prepare=True)]
            result=subprocess.run(args,cwd=cwd,capture_output=True,text=True,encoding="utf-8",errors="replace",timeout=RUN_TIMEOUT_SECONDS)
            if result.returncode!=0:raise HTTPException(409,result.stderr[-2000:] or "Runtime 准备快照失败")
            status=editor_tuning_finish(rec,launch)
            snapshot=status["default_snapshot" if defaults_only else "snapshot"]
            if not snapshot.get("available") or snapshot.get("run_id")!=launch.run_id:
                raise HTTPException(409,snapshot.get("error") or "未得到实际注册数值快照")
            return status
        except Exception as exc:
            if launch.key in tuning.active:editor_tuning_finish(rec,launch,error=str(getattr(exc,"detail",exc)))
            if isinstance(exc,HTTPException):raise
            raise HTTPException(400,f"Runtime 准备快照失败：{exc}") from exc

    @app.get("/api/projects/{name:project_name}/tuning/export")
    def export_editor_tuning(name: str,format: str="json",category: str="tuning",source: str="current"):
        rec=editor_tuning_record(name)
        try:data,filename,media=tuning.export(rec,format,category,source)
        except EditorTuningError as exc:raise HTTPException(exc.status_code,str(exc)) from exc
        except Exception as exc:raise HTTPException(409,f"读取调音快照失败：{exc}") from exc
        return Response(data,media_type=media,headers={"Content-Disposition":f'attachment; filename="{filename}"'})

    @app.get("/api/projects/{name:project_name}/tuning/fragments/catalog")
    def editor_fragment_catalog(name: str,source: str="current"):
        rec=editor_tuning_record(name)
        try:return tuning.fragment_catalog(rec,source)
        except EditorTuningError as exc:raise HTTPException(exc.status_code,str(exc)) from exc
        except Exception as exc:raise HTTPException(409,f"读取数据片段目录失败：{exc}") from exc

    @app.post("/api/projects/{name:project_name}/tuning/fragments/export")
    def export_editor_fragment(name: str,body: dict=Body(...)):
        rec=editor_tuning_record(name)
        try:data,filename,media=tuning.export_fragment(rec,body.get("format","json"),
            body.get("source","current"),body.get("snapshot_run_id"),body.get("entries"))
        except EditorTuningError as exc:raise HTTPException(exc.status_code,str(exc)) from exc
        except Exception as exc:raise HTTPException(409,f"导出数据片段失败：{exc}") from exc
        return Response(data,media_type=media,headers={"Content-Disposition":f'attachment; filename="{filename}"'})

    # ---- components (global read-only library)

    def source_component_path(name: str, package: str) -> Path:
        if (not re.fullmatch(r"[a-z][a-z0-9_]{0,63}", package)
                or re.match(r"^(con|prn|aux|nul|com[1-9]|lpt[1-9])$", package)):
            raise HTTPException(400, "包名须为小写英文字母开头，仅含字母、数字、下划线，且非系统保留名")
        try:
            directory = manager.project_dir(name)
        except ProjectError as exc:
            raise HTTPException(exc.status_code, exc.message) from exc
        if not (directory / "project.yaml").is_file() or (directory / "project.yaml").is_symlink():
            raise HTTPException(404, "工程文件不存在或不安全")
        path = directory / "components" / package / "component.yaml"
        # 不允许目录联接、符号链接绕过工程私有边界（包括 Windows junction）。
        for candidate in (directory / "components", path.parent, path):
            if candidate.is_symlink() or candidate.resolve() != candidate:
                raise HTTPException(400, "组件路径不可经过符号链接或目录联接")
        return path

    def component_revision(path: Path) -> str | None:
        return sha256(path.read_bytes()).hexdigest() if path.is_file() else None

    @app.get("/api/projects/{name:project_name}/source-components/{package}")
    def read_source_component(name: str, package: str) -> dict[str, Any]:
        path = source_component_path(name, package)
        if not path.is_file():
            raise HTTPException(404, "组件配置尚未保存")
        try:
            return {"configuration": path.read_text(encoding="utf-8"),
                    "sha256": component_revision(path)}
        except (OSError, UnicodeError) as exc:
            raise HTTPException(400, f"配置载入失败：{exc}") from exc

    @app.put("/api/projects/{name:project_name}/source-components/{package}")
    def save_source_component(name: str, package: str, req: SourceComponentRequest) -> dict[str, Any]:
        path = source_component_path(name, package)
        staging = path.with_name(f".component_configuration_{uuid.uuid4().hex}")
        try:
            revision = component_revision(path)
            if revision != req.expected_sha256:
                raise HTTPException(409, "组件配置已存在或被修改，请先载入配置再修订")
            if revision is None and path.parent.exists() and any(path.parent.iterdir()):
                raise HTTPException(409, "目录已有文件，拒绝覆盖已有组件")
            path.parent.mkdir(parents=True, exist_ok=True)
            # 配置允许暂时不合法；先落盘，后续校验/生成只能读取此文件。
            with (staging if revision else path).open("x", encoding="utf-8", newline="\n") as stream:
                stream.write(req.configuration)
            if revision:
                if component_revision(path) != revision:
                    raise HTTPException(409, "组件配置在保存期间被修改，请重新载入")
                staging.replace(path)
        except (OSError, UnicodeError) as exc:
            raise HTTPException(400, f"配置保存失败：{exc}") from exc
        finally:
            staging.unlink(missing_ok=True)
        return {"saved": True, "registered": False,
                "path": path.relative_to(path.parents[2]).as_posix(),
                "sha256": component_revision(path)}

    @app.post("/api/projects/{name:project_name}/source-components/{package}/{operation}")
    def run_source_component(name: str, package: str, operation: str,
                             req: SourceComponentRunRequest) -> dict[str, Any]:
        if operation not in {"validate", "generate"}:
            raise HTTPException(404, "未知组件操作")
        path = source_component_path(name, package)
        if not path.is_file():
            raise HTTPException(409, "请先保存配置，再校验或生成")
        if component_revision(path) != req.expected_sha256:
            raise HTTPException(409, "已保存配置发生变化，请重新载入")
        for relative in ("generated", "user", "user/algorithm.c", "user/algorithm.h", "CMakeLists.txt"):
            candidate_path = path.parent / relative
            if candidate_path.is_symlink() or candidate_path.resolve() != candidate_path:
                raise HTTPException(400, "生成路径不可经过符号链接或目录联接")
        result: dict[str, Any] = {"saved": True, "registered": False,
                                  "phase": "validation", "path": str(path)}
        scripts = ["validate_component.py"]
        if operation == "generate":
            scripts.append("generate_component.py")
        for script in scripts:
            result["phase"] = "generation" if script.startswith("generate") else "validation"
            try:
                completed = subprocess.run(
                    [sys.executable, str(COMPONENT_SCRIPTS / script), str(path), "--format", "json"],
                    cwd=path.parent, capture_output=True, text=True, encoding="utf-8", timeout=60,
                )
                report = json.loads(completed.stdout)
                if not isinstance(report, dict) or not isinstance(report.get("ok"), bool):
                    raise ValueError("校验/生成脚本返回了无效诊断")
                result.update(report)
                if completed.returncode != 0 or not report["ok"]:
                    result["ok"] = False
                    return result
            except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
                return {**result, "ok": False, "detail": f"脚本执行失败，配置已保留：{exc}"}
        if operation == "validate":
            return result
        result["phase"] = "registration"
        try:
            project_path = path.parents[2] / "project.yaml"
            document = yaml.safe_load(project_path.read_text(encoding="utf-8"))
            imported = path.relative_to(project_path.parent).as_posix()
            imports = list(document.get("imports", []) or [])
            if imported not in imports:
                imports.append(imported)
            candidate = {**document, "imports": imports}
            # 先通过私有 Registry 完整加载，再更新工程 imports；失败不冒充注册成功。
            loaded = ProjectLoader(registry, package_root=manager.workspace).load_document(candidate, project_path)
            info = next(i for i in loaded.registry.list_components()
                        if i.manifest_path.resolve() == path)
            manager.put(name, candidate)
            result.update({"registered": True, "imports": imports,
                           "component": _component_to_dict(info, root / "components/orpheus/builtin"), "phase": "complete"})
        except (ProjectError, ValueError, OSError, yaml.YAMLError, jsonschema.ValidationError,
                StopIteration) as exc:
            result.update({"ok": False, "detail": f"生成后注册失败，配置及文件已保留：{exc}"})
        return result

    @app.get("/api/components")
    def list_components(lang: str | None = None) -> list[dict[str, Any]]:
        return [_component_to_dict(i, root / "components/orpheus/builtin", lang)
                for i in registry.list_components()]

    @app.get("/api/projects/{name:project_name}/components")
    def list_project_components(name: str, lang: str | None = None) -> list[dict[str, Any]]:
        try:
            project = manager.get(name).project
        except ProjectError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
        project_registry = project.registry or registry
        global_manifests = {
            info.id: info.manifest_path.resolve() for info in registry.list_components()
        }
        return [
            {**_component_to_dict(info, root / "components/orpheus/builtin", lang),
             "project_local": global_manifests.get(info.id) != info.manifest_path.resolve()}
            for info in project_registry.list_components()
        ]

    def component_resources(component_id: str, file: str | None, project=None, lang: str | None = None):
        info = (project.registry or registry).get(component_id) if project else registry.get(component_id)
        if info is None:
            raise HTTPException(404, f"组件不存在：{component_id}")
        if file is not None:
            return read_resource(info, file)
        global_info = registry.get(component_id)
        local = global_info is None or global_info.manifest_path.resolve() != info.manifest_path.resolve()
        meta = localized_component_meta(info, lang)
        return {"id": info.id, "name": meta["name"],
                "description": meta["description"], "package_type": info.package_type,
                "origin": "工程组件" if local else "组件库", "files": resource_files(info)}

    @app.get("/api/components/{component_id}/resources")
    def get_component_resources(component_id: str, file: str | None = None, lang: str | None = None):
        return component_resources(component_id, file, lang=lang)

    @app.get("/api/projects/{name:project_name}/components/{component_id}/resources")
    def get_project_component_resources(name: str, component_id: str, file: str | None = None,
                                        lang: str | None = None):
        try:
            project = manager.get(name).project
        except ProjectError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
        return component_resources(component_id, file, project, lang)

    def lifecycle_context(component_id, name=None):
        project = None
        if name is not None:
            try:
                project = manager.get(name).project
            except ProjectError as exc:
                raise HTTPException(exc.status_code, exc.message) from exc
        active_registry = (project.registry or registry) if project else registry
        info = active_registry.get(component_id)
        if info is None:
            raise HTTPException(404, "组件不存在或未导入")
        return info, ComponentBuilder(root, root / "build", active_registry)

    def lifecycle_state(component_id, name=None):
        info, active_builder = lifecycle_context(component_id, name)
        try:
            return component_status(info, active_builder)
        except (ValueError, OSError, BuildError, yaml.YAMLError, jsonschema.ValidationError) as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.get("/api/components/{component_id}/lifecycle")
    def get_component_lifecycle(component_id: str):
        return lifecycle_state(component_id)

    @app.get("/api/projects/{name:project_name}/components/{component_id}/lifecycle")
    def get_project_component_lifecycle(name: str, component_id: str):
        return lifecycle_state(component_id, name)

    def component_action(component_id, operation, request, name=None):
        if operation not in {"validate", "generate", "build"}:
            raise HTTPException(404, "未知组件操作")
        info, active_builder = lifecycle_context(component_id, name)
        try:
            with build_lock(root / "build"):
                before = component_status(info, active_builder)
                if request.expected_hash != before["hash"]:
                    raise HTTPException(409, "组件文件或依赖已变化，请刷新状态后重试")
                if operation == "validate":
                    validate_component(info)
                elif operation == "generate":
                    if not before["can_generate"]:
                        raise HTTPException(400, before["generation"]["message"])
                    regenerate_component(info)
                    # 保持私有组件归属，只刷新原来的公共定义与工程缓存。
                    installed = registry.get(info.id)
                    if installed and installed.manifest_path.resolve() == info.manifest_path.resolve():
                        registry.add_manifest(info.manifest_path, replace=True)
                    manager.invalidate_cached_projects()
                else:
                    if not before["can_build"]:
                        raise HTTPException(400, before["build"]["message"])
                    if not before["build"]["current"]:
                        require_build_idle()
                    active_builder.build_component(info.id, expected_hash=before["hash"])
                return {"ok": True, "operation": operation,
                        "status": component_status(info, active_builder)}
        except (BuildError, BuildStateError, ValueError, OSError, yaml.YAMLError, jsonschema.ValidationError) as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.post("/api/components/{component_id}/lifecycle/{operation}")
    def run_component_action(component_id: str, operation: str, request: ComponentActionRequest):
        return component_action(component_id, operation, request)

    @app.post("/api/projects/{name:project_name}/components/{component_id}/lifecycle/{operation}")
    def run_project_component_action(name: str, component_id: str, operation: str, request: ComponentActionRequest):
        return component_action(component_id, operation, request, name)

    @app.post("/api/projects/{name:project_name}/build-components")
    def build_project_components(name: str):
        try:
            rec = manager.get(name)
        except ProjectError as exc:
            raise HTTPException(exc.status_code, exc.message) from exc
        plan, _ = compile_record(rec, backend="dynamic")
        built = ensure_components_built(rec, plan)
        return {"built": built, "count": len(built), "message": f"构建完成：更新 {len(built)} 个组件；其余内容哈希未变"}

    @app.post("/api/projects/{name:project_name}/components/generate")
    def generate_project_components(name: str):
        """一键检查并刷新增译图选中的源码组件代码生成区（不编译）。

        只处理生成区过期/缺失且声明校验通过的组件；旧格式（无 interfaces）
        组件不支持生成，原样跳过并在结果中列出。"""
        try:
            rec = manager.get(name)
        except ProjectError as exc:
            raise HTTPException(exc.status_code, exc.message) from exc
        plan, _ = compile_record(rec, backend="dynamic")
        project_builder = ComponentBuilder(root, root / "build", rec.project.registry or registry)
        component_ids = sorted(cid for cid, implementation in plan.implementations.items()
                               if implementation["kind"] == "source")
        skipped_legacy = [cid for cid in component_ids
                        if (info := project_builder.registry.get(cid)) is not None
                        and info.package_type == "source" and "interfaces" not in info.manifest]
        try:
            with build_lock(root / "build"):
                regenerated = ensure_components_generated(rec, plan, project_builder)
        except (ValueError, OSError, yaml.YAMLError, jsonschema.ValidationError) as exc:
            raise HTTPException(400, f"组件代码生成失败:{exc}") from exc
        return {"regenerated": regenerated, "count": len(regenerated),
                "skipped_legacy": skipped_legacy,
                "message": (f"已自动生成 {len(regenerated)} 个组件的代码"
                            + (f"；{len(skipped_legacy)} 个旧格式组件不支持生成："
                               + "、".join(skipped_legacy) if skipped_legacy else ""))}

    # ------------------------------------------------- 任务进度（后台执行 + 轮询）
    _jobs: dict[str, dict] = {}
    _jobs_lock = threading.Lock()

    def _job_post(job_id: str, **fields) -> None:
        with _jobs_lock:
            job = _jobs.get(job_id)
            if job is not None:
                job.update(fields)

    def _job_step(job_id: str, message: str, progress=None) -> None:
        with _jobs_lock:
            job = _jobs.get(job_id)
            if job is None:
                return
            steps = job.setdefault("steps", [])
            steps.append(message)
            if len(steps) > 200:
                del steps[:-200]
            if progress is not None:
                job["progress"] = progress

    def _job_gc() -> None:
        with _jobs_lock:
            stale = [jid for jid, job in _jobs.items()
                     if time.time() - job.get("created", 0) > 1800]
            for jid in stale:
                del _jobs[jid]

    @app.get("/api/jobs/{job_id}")
    def get_job(job_id: str):
        """轮询后台任务进度：state ∈ running/done/error，progress 为 (done, total)。"""
        with _jobs_lock:
            job = _jobs.get(job_id)
            if job is None:
                raise HTTPException(404, "任务不存在或已过期")
            return {k: job.get(k) for k in
                    ("id", "title", "operation", "state", "steps", "progress", "error", "result")}

    @app.post("/api/projects/{name:project_name}/jobs")
    def start_project_job(name: str, body: dict, request: Request):
        """启动耗时工程操作的后台任务，立即返回 job_id 供轮询。

        operation：build-components（编译工程所用组件）/ components-generate
        （一键刷新生成区）/ generate（生成独立 C 工程）/ run（动态运行）/
        run-generated（生成并编译运行）/ debug-open（打开调试会话）/
        rt-start（本地实时宿主）。后台线程持有构建锁，同一时间只允许一个
        构建类任务（build_lock 非阻塞，冲突即报错）。参数随 body 透传：
        run 用 pace，debug-open 用调试字段，rt-start 用 target/port/baud。"""
        body = body or {}
        operation = body.get("operation")
        if operation not in {"build-components", "components-generate", "generate",
                             "run", "run-generated", "debug-open", "rt-start"}:
            raise HTTPException(400, f"未知任务类型：{operation}")
        try:
            rec = manager.get(name)
        except ProjectError as exc:
            raise HTTPException(exc.status_code, exc.message) from exc
        job_id = uuid.uuid4().hex
        launch_operation = operation in {"run", "run-generated", "debug-open", "rt-start"}
        reservation = (reserve_project_launch(name, debug_open=operation == "debug-open")
                       if launch_operation else None)
        titles = {"build-components": "构建组件", "components-generate": "生成组件代码",
                  "generate": "生成独立 C 工程", "run": "运行", "run-generated": "生成并编译运行",
                  "debug-open": "打开调试", "rt-start": "启动实时宿主"}
        with _jobs_lock:
            _jobs[job_id] = {"id": job_id, "title": titles[operation], "operation": operation,
                             "state": "running", "steps": [], "progress": None,
                             "error": None, "result": None, "created": time.time()}

        def finish_job(**fields):
            if reservation is not None:
                rt_sessions.release(name, reservation)
            _job_post(job_id, **fields)

        def worker():
            try:
                if operation == "build-components":
                    _job_step(job_id, "编译执行计划…")
                    plan, _ = compile_record(rec, backend="dynamic")
                    _job_step(job_id, "执行计划完成，检查组件…")
                    built = ensure_components_built(
                        rec, plan,
                        on_progress=lambda msg, progress=None: _job_step(job_id, msg, progress))
                    result = {"built": built, "count": len(built),
                              "message": f"构建完成：更新 {len(built)} 个组件；其余内容哈希未变",
                              "warnings": plan.warnings}
                elif operation == "components-generate":
                    plan, _ = compile_record(rec, backend="dynamic")
                    project_builder = ComponentBuilder(root, root / "build", rec.project.registry or registry)
                    component_ids = sorted(cid for cid, implementation in plan.implementations.items()
                                           if implementation["kind"] == "source")
                    skipped_legacy = [cid for cid in component_ids
                                      if (info := project_builder.registry.get(cid)) is not None
                                      and info.package_type == "source" and "interfaces" not in info.manifest]
                    with build_lock(root / "build"):
                        regenerated = ensure_components_generated(rec, plan, project_builder)
                    result = {"regenerated": regenerated, "count": len(regenerated),
                              "skipped_legacy": skipped_legacy,
                              "message": (f"已自动生成 {len(regenerated)} 个组件的代码"
                                          + (f"；{len(skipped_legacy)} 个旧格式组件不支持生成："
                                             + "、".join(skipped_legacy) if skipped_legacy else ""))}
                elif operation == "generate":
                    _job_step(job_id, "编译执行计划…")
                    plan, _ = compile_record(rec, backend="generated")
                    _job_step(job_id, "生成 C 代码…")
                    gen_dir = rec.directory / "generated"
                    with build_lock(gen_dir / "build"):
                        CodeGenerator(rec.project.registry or registry, root).generate(plan, gen_dir)
                    tick = int((plan.schedule or {}).get("tick", 0)) or plan.block_size
                    result = {
                        "status": "ok",
                        "generated_dir": str(gen_dir),
                        "generated_path": str(gen_dir.relative_to(rec.directory)),
                        "download_url": f"{_project_url(name)}/generated/archive",
                        "blocks_default": plan.duration_frames > 0
                        and (plan.duration_frames + tick - 1) // tick or 1000,
                        "ignored_nodes": plan.ignored_nodes,
                        "warnings": plan.warnings,
                    }
                else:  # run / run-generated / debug-open / rt-start
                    debug.check_run(name)
                    on_progress = lambda msg, progress=None: _job_step(job_id, msg, progress)
                    if operation == "run":
                        result = execute_run(name, rec, bool(body.get("pace")), on_progress, run_id=job_id,
                                             observation=body.get("observation"))
                    elif operation == "run-generated":
                        result = execute_run_generated(name, rec, on_progress)
                    elif operation == "debug-open":
                        editor_tuning_guard(rec,"调试")
                        fields = {k: v for k, v in body.items() if k != "operation"}
                        owner = request.headers.get(EDIT_HEADER) or f"job-{job_id}"
                        result = debug.open(
                            name, owner, fields, ensure_target_built,
                            lambda r, p, _on=on_progress: ensure_components_built(r, p, on_progress=_on),
                            build_runtime_components=lambda r, p, target, exe, _on=on_progress:
                                ensure_dynamic_built(r, p, target, exe, _on)[0])
                    else:  # rt-start（本地目标；串口/tcp/pipe 不构建组件，走原同步端点）
                        editor_tuning_guard(rec,"高级实时会话")
                        plan, plan_path = compile_record(rec, backend="dynamic")
                        require_single_source_host(plan)
                        suffix = ".exe" if sys.platform == "win32" else ""
                        _job_step(job_id, "检查实时宿主及所需组件…")
                        rt_exe, _ = ensure_dynamic_built(rec, plan, "orpheus_rt_host",
                                                         f"orpheus_rt_host{suffix}", on_progress)
                        try:
                            session = start_process_bridge(
                                name, rec,
                                [str(rt_exe), str(plan_path), str(root / "build" / "components"),
                                 str(plan.sample_rate), str(plan.block_size)],
                                plan, "dynamic-local",
                            )
                        except RuntimeError as exc:
                            raise HTTPException(status_code=409, detail=str(exc)) from exc
                        result = {"status": "started", "pid": session.proc.pid,
                                 "log_path": "logs/dynamic-local.log", **session_execution(session)}
                finish_job(state="done", result=result)
            except HTTPException as exc:
                finish_job(state="error", error=exc.detail)
            except Exception as exc:  # noqa: BLE001 — 后台线程统一转为任务失败
                finish_job(state="error", error=str(exc))
            finally:
                if reservation is not None:
                    rt_sessions.release(name, reservation)
                _job_gc()

        try:
            threading.Thread(target=worker, daemon=True, name=f"orpheus-job-{operation}").start()
        except BaseException:
            finish_job(state="error", error="Unable to start project worker")
            raise
        return {"job_id": job_id, "title": titles[operation]}

    @app.get("/api/components/{component_id}/readme")
    def get_component_readme(component_id: str, lang: str | None = None) -> FileResponse:
        """返回组件文档：按 lang 选择 README.<lang>.md，缺失时回退 README.md。"""
        info = registry.get(component_id)
        if info is None:
            raise HTTPException(status_code=404, detail=f"组件不存在: {component_id}")
        readme_path = localized_readme_path(info.root_dir, lang)
        if readme_path is None:
            raise HTTPException(status_code=404, detail=f"组件暂无 README: {component_id}")
        return FileResponse(readme_path, media_type="text/markdown; charset=utf-8")

    @app.get("/api/projects/{name:project_name}/components/{component_id}/readme")
    def get_project_component_readme(name: str, component_id: str,
                                     lang: str | None = None) -> FileResponse:
        try:
            project = manager.get(name).project
        except ProjectError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
        info = (project.registry or registry).get(component_id)
        if info is None:
            raise HTTPException(status_code=404, detail=f"组件不存在: {component_id}")
        readme_path = localized_readme_path(info.root_dir, lang)
        if readme_path is None:
            raise HTTPException(status_code=404, detail=f"组件暂无 README: {component_id}")
        return FileResponse(readme_path, media_type="text/markdown; charset=utf-8")

    @app.post("/api/components/rescan")
    def rescan_components() -> dict[str, Any]:
        registry.scan()
        return {
            "count": len(registry.list_components()),
            "invalidated_projects": manager.invalidate_cached_projects(),
        }

    @app.delete("/api/components/{component_id}")
    def delete_component(component_id: str) -> dict[str, Any]:
        """删除用户自定义组件（需 user_owned；公共库组件拒绝）。"""
        info = registry.get(component_id)
        if info is None:
            raise HTTPException(status_code=404, detail=f"组件不存在: {component_id}")
        if not info.manifest.get("user_owned", False):
            raise HTTPException(status_code=400, detail="公共库组件不可删除")
        # 防护：仍被工程（含子组件图）引用的组件禁止删除
        refs: list[str] = []
        for pdir in manager.project_paths():
            try:
                data = yaml.safe_load(pdir.read_text(encoding="utf-8"))
            except Exception:
                continue
            graphs = [(data or {}).get("graph") or {}]
            for sub in ((data or {}).get("subcomponents") or []):
                graphs.append(sub.get("graph") or {})
            if any(
                n.get("component") == component_id
                for g in graphs
                for n in (g.get("nodes") or [])
            ):
                refs.append(pdir.parent.relative_to(manager.workspace).as_posix())
        if refs:
            raise HTTPException(
                status_code=400,
                detail=f"组件仍被工程 {', '.join(sorted(refs))} 引用，请先移除这些工程中的节点再删除",
            )
        shutil.rmtree(info.root_dir)
        registry.scan()
        manager.invalidate_cached_projects()
        return {"deleted": component_id}

    @app.post("/api/components/{component_id}/promote")
    def promote_component(component_id: str) -> dict[str, Any]:
        """把用户自定义组件提升为公共库（user_owned=false，之后不可直接删除）。"""
        info = registry.get(component_id)
        if info is None:
            raise HTTPException(status_code=404, detail=f"组件不存在: {component_id}")
        yaml_path = info.root_dir / "component.yaml"
        data = yaml.safe_load(yaml_path.read_text(encoding="utf-8"))
        data["user_owned"] = False
        with open(yaml_path, "w", encoding="utf-8") as f:
            yaml.safe_dump(data, f, sort_keys=False, allow_unicode=True)
        registry.scan()
        manager.invalidate_cached_projects()
        return {"promoted": component_id}

    @app.get("/api/link/ports")
    def list_serial_ports() -> dict[str, Any]:
        """枚举本机串口（供串口目标选择）；pyserial 缺失时返回空表+提示。"""
        cached = state.get("serial_ports_cache")
        if cached and time.time() - cached[0] < DEVICES_CACHE_SECONDS:
            return cached[1]
        try:
            from orpheus_core.link.serial_port import list_ports
            result = {"ports": list_ports()}
        except RuntimeError as exc:
            result = {"ports": [], "note": str(exc)}
        state["serial_ports_cache"] = (time.time(), result)
        return result

    _devices_lock = threading.Lock()

    @app.get("/api/devices")
    def list_devices(refresh: int = Query(0, ge=0, le=1)) -> dict[str, Any]:
        """Enumerate audio devices via rt_host --list-devices (cached briefly)."""
        with _devices_lock:
            cached = state.get("devices_cache")
            if not refresh and cached and time.time() - cached[0] < DEVICES_CACHE_SECONDS:
                return cached[1]
            exe = root / "build" / ("orpheus_rt_host.exe" if sys.platform == "win32" else "orpheus_rt_host")
            if not exe.exists():
                raise HTTPException(status_code=400, detail="rt_host not built; run `orpheus-cli build` first")
            try:
                result = subprocess.run(
                    [str(exe), "--list-devices"], capture_output=True, text=True,
                    encoding="utf-8", errors="replace", timeout=15
                )
            except subprocess.TimeoutExpired as exc:
                raise HTTPException(status_code=500, detail="device enumeration timed out") from exc
            if result.returncode != 0:
                detail = f"device enumeration failed ({describe_native_exit(result.returncode)})\nHost executable: {exe}"
                if result.stderr.strip():
                    detail += f": {result.stderr.strip()[-2000:]}"
                raise HTTPException(status_code=500, detail=detail)
            try:
                devices = json.loads(result.stdout.strip())
            except json.JSONDecodeError as exc:
                raise HTTPException(status_code=500, detail=f"invalid device list: {result.stdout[:200]}") from exc
            if not isinstance(devices, dict) or not all(isinstance(devices.get(k), list) for k in ("capture", "playback")):
                raise HTTPException(status_code=500, detail="invalid device inventory")
            state["devices_cache"] = (time.time(), devices)
            return devices

    # ---- projects (user documents in workspace/)

    @app.get("/api/projects")
    def list_projects() -> list[dict[str, Any]]:
        return manager.list_projects()

    @app.get("/api/examples")
    def list_examples() -> list[str]:
        return manager.list_examples()

    @app.post("/api/projects", status_code=201)
    def create_project(req: CreateProjectRequest) -> dict[str, Any]:
        try:
            rec = manager.create(req.name, from_example=req.from_example, model_project=req.model_project)
        except ProjectError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
        return {"name": rec.name, "document": manager.get_document(rec.name)}

    @app.post("/api/projects/{name:project_name}/distill")
    def import_distilled_model(name: str, req: DistillImportRequest) -> dict[str, Any]:
        """一键导入蒸馏模型：接受 Orpheus 工程 YAML（含嵌套子组件与 model_tree 注释），
        校验后创建为新工程；顶层未知字段（presets/model_tree 等）原样保留。"""
        try:
            data = yaml.safe_load(req.yaml)
        except yaml.YAMLError as exc:
            raise HTTPException(status_code=400, detail=f"YAML 解析失败: {exc}") from exc
        if not isinstance(data, dict) or "graph" not in data:
            raise HTTPException(
                status_code=400,
                detail="蒸馏模型文件缺少 graph（应为 Orpheus 工程 YAML：version + graph[+ subcomponents]）",
            )
        data.setdefault("version", "0.1.0")
        data.setdefault("metadata", {})
        data["metadata"]["name"] = name
        # 蒸馏拓扑展开：model_tree.chains 存在且原图为骨架时，把每条链展开为
        # 子模块（块 → 节点，未映射块用占位组件 id，UI 标红「组件缺失」）。
        mt = data.get("model_tree")
        existing_graph = data.get("graph") or {}
        if isinstance(mt, dict) and mt.get("chains") and len(existing_graph.get("nodes") or []) <= 3:
            channels = 22
            for n in existing_graph.get("nodes") or []:
                if n.get("component") == "orpheus.builtin.embed_in":
                    channels = (n.get("params") or {}).get("channels", channels)
                    break
            graph, subs = build_topology(
                mt,
                sample_rate=data.get("sample_rate", 48000),
                channels=channels,
            )
            data["graph"] = graph
            data["subcomponents"] = subs
        try:
            manager.create(name)
        except ProjectError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
        try:
            manager.put(name, data)
        except ProjectError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
        return {"name": name, "document": manager.get_document(name)}

    @app.get("/api/projects/{name:project_name}")
    def get_project(name: str, response: Response) -> dict[str, Any]:
        try:
            document, revision = manager.get_snapshot(name)
            response.headers["ETag"] = revision
            response.headers["Cache-Control"] = "no-store"
            return document
        except ProjectError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

    @app.get("/api/projects/{name:project_name}/revision")
    def get_project_revision(name: str, response: Response) -> dict[str, str]:
        try:
            response.headers["Cache-Control"] = "no-store"
            return {"revision": manager.get(name).revision}
        except ProjectError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

    @app.patch("/api/projects/{name:project_name}/layout")
    def patch_project_layout(name: str, patch: CanvasPositionPatch) -> dict[str, str]:
        try:
            previous, revision = manager.patch_positions(
                name, patch.view, {key: value.model_dump() for key, value in patch.nodes.items()})
        except ProjectError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
        return {"previous_revision": previous, "revision": revision}

    @app.put("/api/projects/{name:project_name}")
    def put_project(name: str, doc: dict[str, Any] = Body(...),
                    if_match: str | None = Header(default=None)) -> dict[str, Any]:
        try:
            if rt_sessions.is_reserved(name):
                raise HTTPException(409, "当前工程正在准备运行；请等待启动完成后再保存")
            current = manager.get(name).project.extra
            current_environment = current.get("active_environment") or ("默认环境" if "models" in current else None)
            next_environment = doc.get("active_environment") or ("默认环境" if "models" in doc else None)
            if current_environment != next_environment:
                require_project_idle(name)
            rec = manager.put(name, doc, expected_revision=if_match, require_revision=True)
        except ProjectError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
        return {"status": "saved", "name": name, "revision": rec.revision}

    @app.post("/api/projects/{name:project_name}/lesson/check")
    def check_lesson(name: str) -> dict[str, Any]:
        try:
            rec = manager.get(name)
        except ProjectError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
        flat = None
        plan = None
        compile_error = None
        try:
            flat = flatten_project(rec.project)
            plan = GraphCompiler(rec.project.registry or registry).compile(flat)
        except CompileError as exc:
            compile_error = str(exc)
        return evaluate_lesson(rec.project, flat, plan, compile_error)

    @app.post("/api/projects/{name:project_name}/model-ports/check")
    @app.post("/api/projects/{name:project_name}/model-ports/export")
    def model_ports(name: str, request: Request, document: dict[str, Any] = Body(...),
                    model: str = Query("")):
        """仅检查当前草稿或导出模型，均不覆盖工程、计划或现有生成目录。"""
        from orpheus_core.model_export import export_model
        import io
        import zipfile

        try:
            rec = manager.get(name)
            project = ProjectLoader(registry, package_root=manager.workspace).load_document(document, rec.path)
            if request.url.path.endswith("/check"):
                flat = flatten_project(project)
                plan = GraphCompiler(project.registry or registry).compile(flat, backend="generated")
                return {"ports": [b["origin"] for b in flat.interface_bindings if b.get("model_port") is not None],
                        "warnings": plan.warnings}
            with tempfile.TemporaryDirectory() as temp:
                dest = Path(temp) / "model"
                export_model(project, model, dest, root)
                buf = io.BytesIO()
                with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as archive:
                    for file in sorted(dest.rglob("*")):
                        if file.is_file():
                            archive.write(file, file.relative_to(dest))
                return Response(buf.getvalue(), media_type="application/zip")
        except ProjectError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
        except (CompileError, ValueError, TypeError, OSError, jsonschema.ValidationError) as exc:
            raise HTTPException(status_code=422, detail=f"模型端口：{exc}") from exc

    @app.post("/api/projects/{name:project_name}/interfaces")
    def project_interfaces(name: str, request: InterfacePreviewRequest) -> dict[str, Any]:
        try:
            rec = manager.get(name)
            project = ProjectLoader(registry, package_root=manager.workspace).load_document(request.document, rec.path)
            return preview_interfaces(project, project.registry or registry, request.view_key)
        except ProjectError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
        except (CompileError, ValueError, TypeError, OSError, jsonschema.ValidationError) as exc:
            raise HTTPException(status_code=422, detail=f"接口解析失败：{exc}") from exc

    @app.post("/api/projects/{name:project_name}/timing")
    def project_static_timing(name: str, request: StaticTimingRequest) -> dict[str, Any]:
        # Read-only: compile the supplied draft, not the saved YAML; do not
        # generate, build, launch a host, or write a plan to the project.
        from orpheus_core.server.static_timing import preview_static_timing
        try:
            rec = manager.get(name)
            draft = request.document
            project = (ProjectLoader(registry, package_root=manager.workspace).load_document(draft, rec.path)
                       if draft is not None else rec.project)
            return {"project_revision": rec.revision if draft is None else None,
                    **preview_static_timing(project, project.registry or registry, request.model_id)}
        except ProjectError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
        except (CompileError, ValueError, TypeError, OSError, jsonschema.ValidationError) as exc:
            raise HTTPException(status_code=422, detail=f"时序检查失败：{exc}") from exc

    @app.get("/api/projects/{name:project_name}/notes")
    def get_project_notes(name: str) -> dict[str, Any]:
        """读取工程侧车笔记 notes.md（与 project.yaml 并置）。"""
        try:
            rec = manager.get(name)
        except ProjectError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
        notes_path = rec.path.with_name("notes.md")
        if not notes_path.is_file():
            raise HTTPException(status_code=404, detail="工程笔记不存在")
        return {"content": notes_path.read_text(encoding="utf-8")}

    @app.put("/api/projects/{name:project_name}/notes")
    def put_project_notes(name: str, req: ProjectNotesRequest) -> dict[str, Any]:
        """保存工程侧车笔记 notes.md。"""
        try:
            rec = manager.get(name)
        except ProjectError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
        notes_path = rec.path.with_name("notes.md")
        notes_path.write_text(req.content, encoding="utf-8")
        return {"status": "saved", "path": str(notes_path)}

    @app.get("/api/projects/{name:project_name}/node_notes")
    def get_node_notes(name: str) -> dict[str, Any]:
        """读取工程节点笔记 sidecar（node-notes.json）。"""
        try:
            rec = manager.get(name)
        except ProjectError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
        notes_path = rec.path.with_name("node-notes.json")
        if not notes_path.is_file():
            return {"notes": {}}
        try:
            notes = json.loads(notes_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise HTTPException(status_code=500, detail=f"node-notes.json 解析失败: {exc}") from exc
        return {"notes": notes}

    @app.put("/api/projects/{name:project_name}/node_notes")
    def put_node_notes(name: str, req: NodeNotesRequest) -> dict[str, Any]:
        """保存工程节点笔记 sidecar（node-notes.json）。"""
        try:
            rec = manager.get(name)
        except ProjectError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
        notes_path = rec.path.with_name("node-notes.json")
        notes_path.write_text(
            json.dumps(req.notes, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return {"status": "saved", "path": str(notes_path)}

    @app.delete("/api/projects/{name:project_name}")
    def delete_project(name: str) -> dict[str, Any]:
        try:
            require_project_idle(name)
            manager.delete(name)
            rt_sessions.forget_stopped(name)
        except ProjectError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
        return {"status": "deleted", "name": name}

    @app.get("/api/projects/{name:project_name}/todos")
    def get_project_todos(name: str, include_done: bool = False) -> dict[str, Any]:
        try:
            rec = manager.get(name)
        except ProjectError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
        return collect_todos(rec.project, include_done=include_done)

    @app.post("/api/projects/{name:project_name}/compile")
    def compile_project(name: str, backend: Backend | None = None) -> dict[str, Any]:
        try:
            rec = manager.get(name)
        except ProjectError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
        plan, plan_path = compile_record(rec, backend=backend)
        return {
            "status": "ok",
            "plan_path": str(plan_path),
            "execution_environment": getattr(plan, "execution_environment", None),
            "execution_project_revision": getattr(plan, "execution_project_revision", None),
            "nodes": len(plan.nodes),
            "execution_order": plan.execution_order,
            "flow_mode": plan.flow_mode,
            "tasks": plan.tasks,
            "buffers": len(plan.buffers),
            "connections": len(plan.connections),
            "ignored_nodes": plan.ignored_nodes,
            **({"compile_selection": plan.compile_selection} if hasattr(plan, "compile_selection") else {}),
            "warnings": plan.warnings,
            "bridges": plan.bridges,
            # 控制链路（编译期已校验），供 UI 显示与测试断言；空图为 []
            "control_links": plan.control_links,
            # per-node rate info for UI badges (time-tree visualization)
            "node_rates": {
                nid: {
                    "divisor": cfg.get("divisor", 1),
                    "sample_rate": cfg.get("sample_rate"),
                    "frames": cfg.get("frames"),
                    **({
                        "period": cfg["period"], "phase": cfg["phase"],
                        "output_cadences": cfg.get("output_cadences", {}),
                    } if plan.flow_mode == "task_sequence" else {}),
                }
                for nid, cfg in plan.node_configs.items()
            },
            # 数据点 ID 表（用途/形式/类型/个数），供 UI 显示 0x ID 与按 ID 解析/控制
            "id_map": plan.id_map,
            "model_resources": plan.resources,
        }

    @app.post("/api/projects/{name:project_name}/observations/targets")
    def list_observation_targets(name: str) -> dict[str, Any]:
        try:
            rec = manager.get(name)
        except ProjectError as exc:
            raise HTTPException(exc.status_code, exc.message) from exc
        debug.check_run(name)
        # Same local dynamic effective graph as the actual offline execution path.
        plan, _ = compile_record(rec, backend="dynamic", local_inline=True)
        require_single_source_host(plan)
        if any(cfg["component"] in DEVICE_COMPONENTS for cfg in plan.node_configs.values()) or len(plan.tasks) > 1 + len(plan.model_releases):
            raise HTTPException(400, "Continuous observation supports a single-clock offline graph only")
        targets = observation_targets(plan)
        for target in targets:
            target['live_supported'] = (target['kind'] == 'output' and target['signal_type'] == 'audio'
                                        and target['dtype'] == 'f32' and 'publication' in target['modes']
                                        and target.get('logical_type') != 'complex<f32>'
                                        and not target.get('logical_layout'))
            if target['live_supported']:
                target['rate'] = plan.node_configs[target['node']]['port_signatures'][target['name']]['sample_rate']
                target['sample_rate'] = target['rate']
        profile = rec.project.extra.get("workbench")
        if profile is not None:
            flat = flatten_project(rec.project)
            try:
                profile = workbench_profile(plan, targets, profile, flat.interface_bindings)
            except ValueError as error:
                profile = {"error": str(error)}
        return {"revision": rec.revision, "plan_identity": observation_identity(plan),
                "duration_seconds": plan.duration_frames / plan.sample_rate if plan.duration_frames else None,
                "sample_rate": plan.sample_rate, "tick": plan.schedule["tick"], "targets": targets,
                "releases": plan.model_releases, "workbench": profile}

    def live_files(name, run_id):
        try:
            rec = manager.get(name)
            req, artifact = live_observation.paths(rec.directory, run_id)
            return rec, (req, artifact, live_observation.read_config(req))
        except ProjectError as exc:
            raise HTTPException(exc.status_code, exc.message) from exc
        except FileNotFoundError as exc:
            raise HTTPException(404, str(exc)) from exc
        except (ValueError, OSError) as exc:
            raise HTTPException(400, str(exc)) from exc

    def live_status(name, session):
        files = getattr(session, 'live_observation_files', None)
        if files is None: return {}
        try:
            return {'observation': live_observation.status(manager.get(name).directory, files,
                         running=session.running)}
        except (ValueError, OSError, ProjectError) as exc:
            return {'observation': {'run_id': files[2]['run_id'], 'status': 'incomplete', 'error': str(exc)}}

    @app.get("/api/projects/{name:project_name}/observations/{run_id}/live")
    def live_window(name: str, run_id: str, track: int = 0, channel: int = 0,
                    start: int | None = None, end: int | None = None, seconds: float | None = None,
                    pixels: int = 800, raw: bool = False, epoch: int | None = None):
        rec, files = live_files(name, run_id)
        session = rt_sessions.get(name)
        active = bool(session and session.running and
                      getattr(session, 'live_observation_files', (None,None,{}))[2].get('run_id') == run_id)
        try:
            return live_observation.window(rec.directory, files, track=track, channel=channel,
                     start=start, end=end, seconds=seconds, pixels=pixels, raw=raw, running=active, epoch=epoch)
        except FileNotFoundError as exc:
            raise HTTPException(404, str(exc)) from exc
        except (ValueError, OSError) as exc:
            raise HTTPException(400, str(exc)) from exc

    def execute_run(name: str, rec, pace: bool, on_progress=None, run_id=None,
                    observation=None) -> dict[str, Any]:
        """Base-host run: dispatch by graph IO. Graphs with device components run
        as a realtime session; pure file graphs run the offline host.
        pace=true：离线图按真实时长播放（会话方式运行，探针流式上报）。
        on_progress(message, progress=None)：构建/运行阶段回报。"""
        if on_progress:
            on_progress("分析工程与编译执行计划…")
        flat = flattened_project(rec)
        active_flat, _ = GraphCompiler(rec.project.registry or registry).prepare_debug_project(flat)
        has_device = any(n.component in DEVICE_COMPONENTS for n in active_flat.graph.nodes.values())

        # 动态路径只在 PC 上运行：含设备组件时锁定 win 解析（即使工程 target=dsp，
        # alter 组也会在 win 下激活 device_in/out，保证「▶ 运行」语义直观）
        plan, plan_path = compile_record(rec, target="win" if has_device else None, backend="dynamic", local_inline=True)
        require_single_source_host(plan)
        note = {"execution_note": LOCAL_INLINE_WARNING} if LOCAL_INLINE_WARNING in plan.warnings else {}
        built = []
        has_device = any(cfg["component"] in DEVICE_COMPONENTS for cfg in plan.node_configs.values())
        if observation is not None and (has_device or len(plan.tasks) > 1 + len(plan.model_releases) or not run_id):
            raise HTTPException(400, "Continuous observation requires a single-clock dynamic offline run job")
        if observation is not None:
            try:
                (live_observation.validate_live if pace else validate_observation)(plan, observation, revision=rec.revision)
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from exc

        if has_device:
            suffix = ".exe" if sys.platform == "win32" else ""
            if on_progress:
                on_progress("检查设备宿主及所需组件…")
            rt_exe, built = ensure_dynamic_built(rec, plan, "orpheus_rt_host",
                                                 f"orpheus_rt_host{suffix}", on_progress)
            launch=editor_tuning_begin(rec,plan,run_id=run_id)
            host_plan,extras=editor_tuning_args(launch,plan_path,device=True)
            try:
                session = start_process_bridge(
                    name, rec,
                    [str(rt_exe), str(host_plan), str(root / "build" / "components"),
                     str(plan.sample_rate), str(plan.block_size),*extras],
                    plan, "dynamic-device",
                )
            except Exception as exc:
                status=editor_tuning_finish(rec,launch,error=str(exc))
                detail=(status.get("last_application") or {}).get("error") if launch and launch.selected else None
                raise HTTPException(status_code=409,detail=detail or str(exc)) from exc
            tuning_status=editor_tuning_finish(rec,launch)
            if launch and launch.selected and tuning_status["last_application"]["status"]!="loaded":
                session.stop();raise HTTPException(409,tuning_status["last_application"]["error"])
            if launch is not None:
                session.tuning_live_launch=launch
                session.tuning_live_revision=rec.revision
                session.hot_switched=False
                session.hot_active_groups=list(launch.selected)
                session.hot_active_filename=(tuning_status.get("package") or {}).get("filename") if launch.package_path else None
                tuning_status=editor_tuning_status(rec,launch.binding)
            return {"mode": "realtime", "status": "started", "pid": session.proc.pid,"tuning":tuning_status,
                    "log_path": "logs/dynamic-device.log",
                    "built_components": built, "ignored_nodes": plan.ignored_nodes,
                    "warnings": plan.warnings, **note, **session_execution(session)}

        if pace:
            # 主动推进 + 墙钟 pacing：处理线程与标准 Bridge Endpoint 并行。
            if on_progress:
                on_progress("检查 paced 宿主及所需组件…")
            rt_exe, built = ensure_dynamic_built(rec, plan, "orpheus_runtime",
                                                 _runtime_exe_name(), on_progress)
            (rec.directory / "outputs").mkdir(exist_ok=True)
            launch=editor_tuning_begin(rec,plan,run_id=run_id)
            host_plan,extras=editor_tuning_args(launch,plan_path)
            live_capture = None
            if observation is not None:
                try:
                    live_capture = live_observation.prepare_live(plan, observation, rec.directory,
                                                               run_id, rec.revision, plan_path)
                    extras = [*extras, '--live-observe-config', str(live_capture[0]),
                              '--live-observe-output', str(live_capture[1])]
                except (ValueError, OSError) as exc:
                    raise HTTPException(400, str(exc)) from exc
            try:
                session = start_process_bridge(
                    name, rec,
                    [str(rt_exe), str(host_plan), str(root / "build" / "components"),
                     "--bridge-stdio", "--pace",*extras],
                    plan, "dynamic-paced",
                    auto_stop_after=(plan.duration_frames / plan.sample_rate) + 0.5
                    if plan.duration_frames > 0 else 10.5,
                )
            except Exception as exc:
                status=editor_tuning_finish(rec,launch,error=str(exc))
                detail=(status.get("last_application") or {}).get("error") if launch and launch.selected else None
                raise HTTPException(409,detail or str(exc)) from exc
            tuning_status=editor_tuning_finish(rec,launch)
            if launch and launch.selected and tuning_status["last_application"]["status"]!="loaded":
                session.stop();raise HTTPException(409,tuning_status["last_application"]["error"])
            if live_capture is not None:
                try:
                    deadline = time.monotonic() + 2.0
                    while True:
                        try:
                            live_observation.header_for(live_capture[1], live_capture[2]); break
                        except (FileNotFoundError, ValueError):
                            if time.monotonic() >= deadline or not session.running: raise
                            time.sleep(.025)
                    session.live_observation_files = live_capture
                except (OSError, ValueError) as exc:
                    session.stop()
                    raise HTTPException(409, f'Native host did not start requested live recording: {exc}') from exc
            return {"mode": "offline_live", "status": "started", "pid": session.proc.pid,"tuning":tuning_status,
                    **live_status(name, session),
                    "log_path": "logs/dynamic-paced.log",
                    "built_components": built, "ignored_nodes": plan.ignored_nodes,
                    "warnings": plan.warnings, **note, **session_execution(session)}

        if on_progress:
            on_progress("检查离线宿主及所需组件…")
        exe, built = ensure_dynamic_built(rec, plan, "orpheus_runtime",
                                          _runtime_exe_name(), on_progress)
        project_dir = rec.directory
        (project_dir / "outputs").mkdir(exist_ok=True)
        if on_progress:
            on_progress(f"执行图（{plan.duration_frames} 帧）…")
        observation_files = None
        if observation is not None:
            try:
                observation_files = prepare_observation(plan, observation, project_dir, run_id,
                                                        rec.revision, plan_path)
            except (ValueError, OSError) as exc:
                raise HTTPException(400, str(exc)) from exc
        launch=editor_tuning_begin(rec,plan,run_id=run_id)
        host_plan,extras=editor_tuning_args(launch,plan_path,post=True)
        if observation_files:
            request_path, artifact_path, _ = observation_files
            extras = [*extras, "--observe-config", str(request_path), "--observe-output", str(artifact_path)]
        try:
            if observation_files:
                result, fault_snapshot, batch_probes = run_bridge_batch(rec,
                    [str(exe), str(host_plan), str(root / "build" / "components"), "--bridge-stdio",*extras],
                    plan, "dynamic-batch", timeout_seconds=600)
            else:
                result, fault_snapshot, batch_probes = run_bridge_batch(rec,
                    [str(exe), str(host_plan), str(root / "build" / "components"), "--bridge-stdio",*extras],
                    plan, "dynamic-batch")
        except Exception as exc:
            status=editor_tuning_finish(rec,launch,error=str(exc))
            detail=(status.get("last_application") or {}).get("error") if launch and launch.selected else None
            raise HTTPException(status_code=409 if detail else 500, detail=detail or str(exc)) from exc
        tuning_status=editor_tuning_finish(rec,launch,post=result.returncode==0,error=result.stderr if result.returncode else None)
        if on_progress:
            on_progress("运行结束，收集产物…")

        outputs = sorted(
            p.relative_to(project_dir).as_posix()
            for p in (project_dir / "outputs").rglob("*")
            if p.is_file()
        )
        log_path = _archive_completed_run(
            rec, "dynamic-batch", result.stdout, result.stderr,
        )
        return {
            "mode": "offline",
            "execution_environment": getattr(plan, "execution_environment", None),
            "status": "ok" if result.returncode == 0 else "error",
            **({"observation": observation_summary(project_dir, *observation_files)} if observation_files else {}),
            "tuning": tuning_status,
            "returncode": result.returncode,
            "stdout": result.stdout,
            "stderr": result.stderr,
            "log_path": log_path,
            "built_components": built,
            "ignored_nodes": plan.ignored_nodes,
            **({"compile_selection": plan.compile_selection} if hasattr(plan, "compile_selection") else {}),
            "warnings": plan.warnings,
            **note,
            "outputs": outputs,
            "probes": batch_probes,
            "faults": fault_snapshot["faults"],
            "fault_supported": fault_snapshot["fault_supported"],
            "fault_ready": fault_snapshot["fault_ready"],
            "endpoint_faulted": fault_snapshot["endpoint_faulted"],
            "session_id": fault_snapshot["session_id"],
            "fault_final_complete": fault_snapshot["fault_final_complete"],
            "fault_final_error": fault_snapshot["fault_final_error"],
            "fault_query_error": fault_snapshot["fault_query_error"],
        }

    @app.post("/api/projects/{name:project_name}/run")
    def run_project(name: str, pace: bool = False) -> dict[str, Any]:
        try:
            rec = manager.get(name)
        except ProjectError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
        with project_launch(name):
            return execute_run(name, rec, pace)

    def execute_run_generated(name: str, rec, on_progress=None) -> dict[str, Any]:
        """Codegen run: generate a standalone C project, build it statically, run it."""
        editor_tuning_guard(rec,"生成代码运行")
        if on_progress:
            on_progress("编译执行计划并生成 C 工程…")
        gen_dir = rec.directory / "generated"
        build_dir = gen_dir / "build"
        suffix = ".exe" if sys.platform == "win32" else ""
        try:
            # Generation and incremental compilation form one transaction.
            # Separate jobs cannot replace generated files during a build.
            with build_lock(build_dir):
                plan, gen_dir, changes = generate_record(rec, for_default_host=True)
                require_single_source_host(plan)
                has_device = any(cfg["component"] in DEVICE_COMPONENTS for cfg in plan.node_configs.values())
                exe = build_dir / (f"orpheus_generated_app{suffix}" if has_device else f"orpheus_generated_cli{suffix}")
                build_generated_project(root, gen_dir, changes=changes, expected=exe,
                                        cwd=rec.directory, on_progress=on_progress,
                                        run_cmake=run_cmake_with_msvc_env)
        except (BuildError, BuildStateError, OSError) as exc:
            raise HTTPException(500, f"生成工程构建失败：{exc}") from exc

        if has_device:
            # win 实时宿主：标准二进制 Bridge stdio，日志走 stderr/file sink。
            try:
                session = start_process_bridge(
                    name, rec, [str(exe), "--bridge", "stdio"], plan,
                    "generated-device",
                )
            except RuntimeError as exc:
                raise HTTPException(status_code=409, detail=str(exc)) from exc
            return {
                "mode": "realtime",
                "status": "started",
                "pid": session.proc.pid,
                "generated": True,
                **session_execution(session),
                "log_path": "logs/generated-device.log",
                "ignored_nodes": plan.ignored_nodes,
                "warnings": plan.warnings,
                "generated_path": str(gen_dir.relative_to(rec.directory)),
                "download_url": f"{_project_url(name)}/generated/archive",
            }

        # match the offline host's duration: blocks = ceil(wav_in frames / tick)
        exe = build_dir / f"orpheus_generated_cli{suffix}"
        if not exe.is_file():
            raise HTTPException(status_code=400, detail="该目标没有PC Bridge宿主，请生成工程后由目标平台运行")

        # 静态调度：宿主按主步长 tick 推进（无 schedule 的旧 plan 回退 block_size）
        tick = int((plan.schedule or {}).get("tick", 0)) or plan.block_size
        blocks = 1000
        has_wav_in = False
        for cfg in plan.node_configs.values():
            if cfg["component"] == "orpheus.builtin.wav_in":
                has_wav_in = True
                fp = cfg["params"].get("file_path")
                if fp:
                    frames = _wav_total_frames(rec.directory / str(fp))
                    if frames > 0:
                        blocks = (frames + tick - 1) // tick
                break
        if not has_wav_in and plan.duration_frames > 0:
            # 纯时钟图（扫频等）：按计划时长跑，避免 60s 扫频只跑默认 1000 块
            blocks = max(blocks, (plan.duration_frames + tick - 1) // tick)

        project_dir = rec.directory
        (project_dir / "outputs").mkdir(exist_ok=True)
        if on_progress:
            on_progress(f"执行生成程序（{blocks} 块）…")
        try:
            result, fault_snapshot, batch_probes = run_bridge_batch(rec,
                [str(exe), str(blocks), "--bridge-stdio", "--bridge-batch"], plan, "generated-batch")
        except RuntimeError as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc

        outputs = sorted(
            p.relative_to(project_dir).as_posix()
            for p in (project_dir / "outputs").rglob("*")
            if p.is_file()
        )
        log_path = _archive_completed_run(
            rec, "generated-batch", result.stdout, result.stderr,
        )
        return {
            "mode": "generated",
            "execution_environment": getattr(plan, "execution_environment", None),
            "probes": batch_probes,
            "faults": fault_snapshot["faults"],
            "fault_supported": fault_snapshot["fault_supported"],
            "fault_ready": fault_snapshot["fault_ready"],
            "endpoint_faulted": fault_snapshot["endpoint_faulted"],
            "session_id": fault_snapshot["session_id"],
            "fault_final_complete": fault_snapshot["fault_final_complete"],
            "fault_final_error": fault_snapshot["fault_final_error"],
            "fault_query_error": fault_snapshot["fault_query_error"],
            "status": "ok" if result.returncode == 0 else "error",
            "returncode": result.returncode,
            "stdout": result.stdout,
            "stderr": result.stderr,
            "log_path": log_path,
            "blocks": blocks,
            "ignored_nodes": plan.ignored_nodes,
            **({"compile_selection": plan.compile_selection} if hasattr(plan, "compile_selection") else {}),
            "warnings": plan.warnings,
            "outputs": outputs,
            "generated_path": str(gen_dir.relative_to(rec.directory)),
            "download_url": f"{_project_url(name)}/generated/archive",
        }

    @app.post("/api/projects/{name:project_name}/run_generated")
    def run_generated_project(name: str) -> dict[str, Any]:
        try:
            rec = manager.get(name)
        except ProjectError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
        with project_launch(name):
            return execute_run_generated(name, rec)

    @app.get("/api/application-templates")
    def list_application_templates():
        from orpheus_core.app_templates import list_templates
        return list_templates(root)

    @app.post("/api/projects/{name:project_name}/application-export")
    def export_project_application(name: str, template: str, revision: str,
                                   kind: str="source", product_name: str|None=None,
                                   embed_profiles: bool=False, files: list[UploadFile]=File(default=[])):
        from orpheus_core.app_templates import export_application, build_application
        rec=editor_tuning_record(name)
        debug.check_run(name)
        if rec.revision!=revision:
            raise HTTPException(409,"工程版本已变化，请重新打开应用模板。")
        if kind not in ("source","release") or (embed_profiles and kind!="release"):
            raise HTTPException(400,"invalid application export mode")
        if len(files)>8:
            raise HTTPException(413,"at most eight tuning files")
        # A unique build directory, independent of the saved model and its usual generated directory.
        base=root/"build"/"application_exports"
        base.mkdir(parents=True,exist_ok=True)
        temp=tempfile.TemporaryDirectory(prefix="app_",dir=base)
        try:
            stage=Path(temp.name);profiles=[];total=0
            for index,file in enumerate(files):
                data=file.file.read(MAX_UPLOAD+1);total+=len(data)
                if not data or total>MAX_UPLOAD:
                    raise HTTPException(413,"tuning files exceed upload limit")
                path=stage/f"profile_{index}";path.write_bytes(data);profiles.append(path)
            dest=stage/"source"
            export_application(rec.project,rec.project.registry or registry,root,dest,template,profiles,product_name)
            if editor_tuning_record(name).revision!=revision:
                raise HTTPException(409,"生成期间工程已变化，请重试。")
            package=dest if kind=="source" else build_application(dest,root,embed=embed_profiles)
            archive=shutil.make_archive(str(stage/"app"),"zip",root_dir=package)
            response=FileResponse(archive,filename=f"{rec.directory.name}_app_{kind}.zip",
                                  background=BackgroundTask(temp.cleanup))
            return response
        except HTTPException:
            temp.cleanup();raise
        except (ValueError,OSError,CompileError) as exc:
            temp.cleanup();raise HTTPException(400,str(exc)) from exc
        except Exception:
            temp.cleanup();raise
        finally:
            for file in files:file.file.close()

    @app.post("/api/projects/{name:project_name}/generate")
    def generate_project(name: str) -> dict[str, Any]:
        """只生成独立 C 工程（不构建/运行）：嵌入部署导出代码（含 platform_io.c 适配模板）。"""
        try:
            rec = manager.get(name)
        except ProjectError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
        plan, gen_dir, _ = generate_record(rec)
        tick = int((plan.schedule or {}).get("tick", 0)) or plan.block_size
        return {
            "status": "ok",
            "generated_dir": str(gen_dir),
            "generated_path": str(gen_dir.relative_to(rec.directory)),
            "download_url": f"{_project_url(name)}/generated/archive",
            "blocks_default": plan.duration_frames > 0
            and (plan.duration_frames + tick - 1) // tick
            or 1000,
            "ignored_nodes": plan.ignored_nodes,
            **({"compile_selection": plan.compile_selection} if hasattr(plan, "compile_selection") else {}),
            "warnings": plan.warnings,
        }

    @app.get("/api/projects/{name:project_name}/generated/archive")
    def download_generated_code(name: str) -> FileResponse:
        """下载生成工程目录（workspace/<name>/generated）为 zip，供嵌入部署取用。"""
        try:
            rec = manager.get(name)
        except ProjectError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
        gen_dir = rec.directory / "generated"
        if not gen_dir.exists():
            raise HTTPException(
                status_code=404,
                detail="尚未生成代码：请在「构建与运行」菜单选择「生成独立 C 工程」或「生成并编译运行」",
            )
        archive = shutil.make_archive(
            str(Path(tempfile.gettempdir()) / f"orpheus_{sha256(name.encode('utf-8')).hexdigest()}_generated"),
            "zip",
            root_dir=gen_dir,
        )
        return FileResponse(archive, filename=f"{rec.directory.name}_generated.zip")

    @app.get("/api/projects/{name:project_name}/files")
    def list_project_files(name: str, ext: str | None = None) -> list[dict[str, Any]]:
        """List files inside a project dir (relative POSIX paths), optional extension filter."""
        try:
            pdir = manager.get(name).directory
        except ProjectError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
        ext_filter = ext.lower() if ext else None
        items = []
        for p in sorted(pdir.rglob("*")):
            if not p.is_file():
                continue
            if ext_filter and p.suffix.lower() != ext_filter:
                continue
            items.append({"path": p.relative_to(pdir).as_posix(), "size": p.stat().st_size})
        return items

    @app.post("/api/projects/{name:project_name}/uploads", status_code=201)
    async def upload_project_file(name: str, file: UploadFile) -> dict[str, Any]:
        """Upload a file into the project dir; returns its project-relative path."""
        try:
            pdir = manager.get(name).directory
        except ProjectError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
        filename = Path(file.filename or "upload.bin").name  # strip any client path
        if not filename:
            raise HTTPException(status_code=400, detail="empty filename")
        dest = pdir / filename
        with open(dest, "wb") as f:
            f.write(await file.read())
        return {"path": filename, "size": dest.stat().st_size}

    # ---- ADR-0007：调试宿主独立于普通 Bridge；读取快照同样需要本机编辑租约。
    @app.get("/api/projects/{name:project_name}/debug/component")
    def debug_component_preview(name: str, node: str, request: Request, response: Response):
        debug_owner(request, response)
        result = debug.component_preview(name, node)
        debug_owner(request, response)
        return result

    @app.post("/api/projects/{name:project_name}/debug/open")
    def debug_open(name: str, request: Request, response: Response, body: dict = Body(...)):
        editor_tuning_guard(editor_tuning_record(name),"调试")
        owner = debug_owner(request, response)
        with project_launch(name, debug_open=True):
            return debug.open(name, owner, body, ensure_target_built, ensure_components_built,
                              build_runtime_components=lambda r, p, target, exe:
                                  ensure_dynamic_built(r, p, target, exe)[0])

    @app.get("/api/projects/{name:project_name}/debug/status")
    def debug_status(name: str, request: Request, response: Response, since: int = 0, limit: int = 64):
        owner = debug_owner(request, response)
        status = debug.dispatch(name, owner, {"op": "status", "since": since, "limit": limit})
        if not status["session_id"]:
            status["input_options"] = debug.input_options(name)
            debug_owner(request, response)
        return status

    @app.post("/api/projects/{name:project_name}/debug/command")
    def debug_command(name: str, request: Request, response: Response, body: dict = Body(...)):
        return debug.dispatch(name, debug_owner(request, response), body)

    @app.post("/api/projects/{name:project_name}/debug/close")
    def debug_close(name: str, request: Request, response: Response, body: dict = Body(...)):
        return debug.dispatch(name, debug_owner(request, response), body, close=True)

    # ---- realtime sessions (rt_host subprocess)

    @app.post("/api/projects/{name:project_name}/rt/start")
    def rt_start(name: str, req: RtStartRequest | None = None) -> dict[str, Any]:
        try:
            rec = manager.get(name)
        except ProjectError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
        with project_launch(name):
            target = (req.target if req else "local") or "local"
            if target == "serial":
                editor_tuning_guard(rec,"串口运行")
                return _rt_start_serial(name, rec, req)
            if target in ("tcp", "pipe"):
                editor_tuning_guard(rec,"远程运行")
                return _rt_start_hlos(name, rec, req, target)
            if target != "local":
                raise HTTPException(
                    status_code=400,
                    detail=f"未知目标: {target}（可选 local / serial / tcp / pipe）",
                )
            editor_tuning_guard(rec,"高级实时会话")
            plan, plan_path = compile_record(rec, backend="dynamic")
            require_single_source_host(plan)
            suffix = ".exe" if sys.platform == "win32" else ""
            rt_exe, _ = ensure_dynamic_built(rec, plan, "orpheus_rt_host", f"orpheus_rt_host{suffix}")
            try:
                session = start_process_bridge(
                    name, rec,
                    [str(rt_exe), str(plan_path), str(root / "build" / "components"),
                     str(plan.sample_rate), str(plan.block_size)],
                    plan, "dynamic-local",
                )
            except RuntimeError as exc:
                raise HTTPException(status_code=409, detail=str(exc)) from exc
            return {"status": "started", "pid": session.proc.pid,
                "log_path": "logs/dynamic-local.log", **session_execution(session)}

    def _rt_start_serial(name: str, rec, req: RtStartRequest) -> dict[str, Any]:
        """串口目标：对运行生成代码的远程设备开控制会话（不需要本地编译/rt_host）。"""
        if not req or not req.port:
            raise HTTPException(status_code=400, detail="串口目标需要 port（如 COM3 / /dev/ttyUSB0）")
        from orpheus_core.link.serial_port import SerialTransport
        from orpheus_core.server.serial_session import SerialSession
        plan, plan_path = compile_record(rec)
        import json as _json
        plan_dict = _json.loads(plan_path.read_text(encoding="utf-8"))
        id_map = plan_dict.get("id_map", [])
        try:
            transport = SerialTransport(req.port, req.baud)
        except RuntimeError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"打开串口失败: {exc}") from exc
        bridge = next((item for item in plan.bridges
                       if item.get("enabled", True)
                       and item.get("transport") == "uart"), None)
        params = bridge.get("params", {}) if bridge else {}
        duplex = DuplexMode(str(params.get("duplex", "half")))
        capabilities = BridgeCapabilities(
            duplex=duplex,
            unsolicited=duplex is DuplexMode.FULL,
            pipelined_calls=duplex is DuplexMode.FULL,
        )
        probe_interval = max(
            0.0, float(params.get("probe_interval_ms", 200.0) or 0.0) / 1000.0,
        )
        session = SerialSession(
            transport, id_map,
            log_sink=_session_log_sink(rec, "serial-bridge"),
            capabilities=capabilities,
            probe_interval=probe_interval,
        )
        try:
            session.connect(expected_graph_hash=plan.bridge_identity["graph_hash"], expected_id_map_hash=plan.bridge_identity["id_map_hash"])
            if hasattr(session, "bind_parameter_aliases"):
                session.bind_parameter_aliases(getattr(plan, "parameter_aliases", []))
            rt_sessions.adopt(name, session)
        except RuntimeError as exc:
            session.close()
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return {"status": "started", "target": "serial", "port": req.port,
            "baud": req.baud, "duplex": duplex.value,
            "log_path": "logs/serial-bridge.log"}

    def _rt_start_hlos(name: str, rec, req: RtStartRequest,
                       target: str) -> dict[str, Any]:
        """连接 HLOS 上已运行的二进制 Bridge Endpoint。"""
        if target == "tcp" and req.network_port is None:
            raise HTTPException(status_code=400, detail="TCP 目标需要 network_port")
        try:
            duplex = DuplexMode(req.duplex)
        except ValueError as exc:
            raise HTTPException(
                status_code=400, detail="duplex 可选 half / full",
            ) from exc
        capabilities = BridgeCapabilities(
            duplex=duplex,
            unsolicited=duplex is DuplexMode.FULL,
            pipelined_calls=duplex is DuplexMode.FULL,
        )
        plan, _ = compile_record(rec)
        try:
            if target == "tcp":
                transport = hlos_adapters.create(
                    "tcp", host=req.host, port=req.network_port,
                )
                endpoint = f"{req.host}:{req.network_port}"
            else:
                address = req.pipe_address or local_pipe_address(name.replace("/", ":"))
                transport = hlos_adapters.create("pipe", address=address)
                endpoint = address
        except HTTPException:
            raise
        except (OSError, RuntimeError, ValueError) as exc:
            raise HTTPException(
                status_code=400, detail=f"连接 {target} Endpoint 失败: {exc}",
            ) from exc

        log_sink = None
        try:
            log_sink = _session_log_sink(rec, f"{target}-bridge")
            session = BridgeSession(
                transport,
                LengthPrefixCodec(),
                plan.id_map,
                capabilities=capabilities,
                probe_interval=max(0.0, req.probe_interval_ms / 1000.0),
                log_sink=log_sink,
            )
            session.connect(expected_graph_hash=plan.bridge_identity["graph_hash"], expected_id_map_hash=plan.bridge_identity["id_map_hash"])
        except Exception:
            transport.close()
            if log_sink is not None:
                log_sink.close()
            raise
        try:
            if hasattr(session, "bind_parameter_aliases"):
                session.bind_parameter_aliases(getattr(plan, "parameter_aliases", []))
            rt_sessions.adopt(name, session)
        except RuntimeError as exc:
            session.close()
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return {
            "status": "started",
            "target": target,
            "endpoint": endpoint,
            "duplex": duplex.value,
            "log_path": f"logs/{target}-bridge.log",
        }

    @app.post("/api/projects/{name:project_name}/rt/stop")
    def rt_stop(name: str) -> dict[str, Any]:
        session = rt_sessions.get(name)
        if session is None:
            raise HTTPException(status_code=404, detail="no realtime session for this project")
        mark_stop = getattr(session, "mark_stop_requested", None)
        if mark_stop is not None:
            mark_stop("user_stop")
        session.stop()
        proc = getattr(session, "proc", None)  # 子进程会话有 exit_code；串口会话没有
        return {**session.snapshot(), **live_status(name, session), "status": "stopped", "exit_code": proc.poll() if proc else None}

    @app.get("/api/projects/{name:project_name}/rt/status")
    def rt_status(name: str) -> dict[str, Any]:
        session, starting = rt_sessions.status(name)
        if starting and (session is None or not session.running):
            # The new launch has not adopted a host. Do not return the
            # previous session's stopped environment or probe/log snapshot.
            return {"running": False, "starting": True, "logs": [], "probes": {}}
        if session is None:
            return {"running": False, "starting": False, "logs": [], "probes": {}}
        note = getattr(session, "execution_note", None)
        return {**session.snapshot(), **live_status(name, session), "starting": False,
                **({"execution_note": note} if note else {})}

    @app.get("/api/projects/{name:project_name}/rt/faults")
    def rt_faults(name: str) -> dict[str, Any]:
        session = rt_sessions.get(name)
        if session is None:
            raise HTTPException(status_code=400, detail="当前没有运行会话")
        try:
            return {"faults": session.poll_faults()}
        except (RuntimeError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/projects/{name:project_name}/rt/faults/clear")
    def rt_clear_fault(name: str, req: RtFaultClearRequest) -> dict[str, Any]:
        session = rt_sessions.get(name)
        if session is None:
            raise HTTPException(status_code=400, detail="当前没有运行会话")
        if req.session_id != session.session_id:
            raise HTTPException(status_code=409, detail="运行会话已更换，请刷新错误地图后重试")
        try:
            session.clear_fault(req.index, req.generation, req.mask, session_id=req.session_id)
        except RuntimeError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"status": "queued"}

    @app.post("/api/projects/{name:project_name}/rt/param")
    def rt_set_param(name: str, req: RtParamRequest) -> dict[str, Any]:
        session = rt_sessions.get(name)
        if session is None or not session.running:
            raise HTTPException(status_code=400, detail="realtime session not running")
        if req.session_id is not None and req.session_id != session.session_id:
            raise HTTPException(status_code=409, detail="运行会话已变更，请重新调参")
        try:
            session.set_parameter(req.node, req.param, req.value)
        except RuntimeError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"status": "sent"}

    @app.post("/api/projects/{name:project_name}/rt/parameters/read")
    def rt_read_parameters(name: str, req: RtParameterReadRequest) -> dict[str, Any]:
        session = rt_sessions.get(name)
        if session is None or not session.running:
            raise HTTPException(status_code=400, detail="realtime session not running")
        if req.session_id != session.session_id:
            raise HTTPException(status_code=409, detail="runtime session changed")
        entries = []
        for target in req.targets:
            address = {"node": target.node, "key": target.key}
            try:
                entries.append({**address, **session.read_parameter(target.node, target.key)})
            except RuntimeError as exc:
                entries.append({**address, "error": str(exc)})
        if rt_sessions.get(name) is not session or not session.running:
            raise HTTPException(status_code=409, detail="runtime session changed")
        return {"session_id": session.session_id, "entries": entries}

    @app.post("/api/projects/{name:project_name}/rt/bulk")
    def rt_write_bulk(name: str, req: RtBulkRequest) -> dict[str, Any]:
        """实时会话 BULK 直写：把数值数组写入组件注册的 BULK 槽（如 biquad_bank 系数）。"""
        session = rt_sessions.get(name)
        if session is None or not session.running:
            raise HTTPException(status_code=400, detail="realtime session not running")
        if req.session_id is not None and req.session_id != session.session_id:
            raise HTTPException(status_code=409, detail="运行会话已更新，请重新确认写入")
        try:
            session.write_bulk(req.node, req.key, req.values)
        except RuntimeError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"status": "sent"}

    @app.get("/api/projects/{name:project_name}/rt/resolve")
    def rt_resolve_id(name: str, id: int) -> dict[str, Any]:
        """内存透明：按 32 位数据 ID 查询类型/长度/基址/偏移。"""
        session = rt_sessions.get(name)
        if session is None or not session.running:
            raise HTTPException(status_code=400, detail="realtime session not running")
        try:
            return session.resolve(id)
        except RuntimeError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/projects/{name:project_name}/rt/map")
    def rt_map(name: str) -> dict[str, Any]:
        """dump 全表：所有数据点 + 模块包（含真实基址）。"""
        session = rt_sessions.get(name)
        if session is None or not session.running:
            raise HTTPException(status_code=400, detail="realtime session not running")
        try:
            return {"entries": session.map_all()}
        except RuntimeError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/projects/{name:project_name}/rt/write")
    def rt_write_id(name: str, req: RtWriteRequest) -> dict[str, Any]:
        """按 ID 实时控制（RTC 通道）：方向只在接口，PROBE/STATE 由注册表拒写。"""
        session = rt_sessions.get(name)
        if session is None or not session.running:
            raise HTTPException(status_code=400, detail="realtime session not running")
        try:
            session.write_id(req.id, req.value)
        except RuntimeError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"status": "sent", "id": req.id}

    @app.post("/api/projects/{name:project_name}/rt/read")
    def rt_read_id(name: str, req: RtIdRequest) -> dict[str, Any]:
        session = rt_sessions.get(name)
        if session is None or not session.running:
            raise HTTPException(status_code=400, detail="realtime session not running")
        try:
            value = session.read_id(req.id)
        except RuntimeError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"id": req.id, "value": value}

    @app.post("/api/projects/{name:project_name}/rt/write_bulk")
    def rt_write_bulk_id(name: str, req: RtWriteBulkRequest) -> dict[str, Any]:
        """按 ID 直写 BULK 槽（如 biquad_bank 系数）。"""
        session = rt_sessions.get(name)
        if session is None or not session.running:
            raise HTTPException(status_code=400, detail="realtime session not running")
        if req.session_id is not None and req.session_id != session.session_id:
            raise HTTPException(status_code=409, detail="运行会话已更新，请重新确认写入")
        try:
            session.write_bulk_id(req.id, req.values)
        except RuntimeError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"status": "sent", "id": req.id}

    @app.post("/api/projects/{name:project_name}/rt/read_bulk")
    def rt_read_bulk(name: str, req: RtReadBulkRequest) -> dict[str, Any]:
        """BULK 读回（active bank）：按 ID 或 (node, key)；越界检查后仅拷贝。"""
        session = rt_sessions.get(name)
        if session is None or not session.running:
            raise HTTPException(status_code=400, detail="realtime session not running")
        if req.id is None and (req.node is None or req.key is None):
            raise HTTPException(status_code=400, detail="需提供 id 或 (node, key)")
        try:
            values = session.read_bulk(node=req.node, key=req.key, data_id=req.id)
        except RuntimeError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"id": req.id, "values": values}

    @app.post("/api/projects/{name:project_name}/rt/msg")
    def rt_msg(name: str, req: RtMsgRequest) -> dict[str, Any]:
        """二进制消息：CALL → 同步 RESPONSE（按 call_id 匹配），NOTIFICATION → 无返回。"""
        session = rt_sessions.get(name)
        if session is None or not session.running:
            raise HTTPException(status_code=400, detail="realtime session not running")
        try:
            frame = bytes.fromhex(req.hex)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="无效 hex") from exc
        if len(frame) < 8:
            raise HTTPException(status_code=400, detail="消息过短（至少 8 字节头）")
        bits = int.from_bytes(frame[4:8], "little")
        call_id = (bits >> 10) & 0xFFFF
        try:
            rsp = session.msg(req.hex, call_id)
        except RuntimeError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"call_id": call_id, "response_hex": rsp or None}

    @app.get("/api/projects/{name:project_name}/files/{relpath:path}")
    def get_project_file(name: str, relpath: str) -> FileResponse:
        try:
            manager.get(name)
        except ProjectError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
        return FileResponse(safe_project_file(name, relpath))

    @app.get("/api/projects/{name:project_name}/download")
    def download_project(name: str) -> FileResponse:
        try:
            pdir = manager.get(name).directory
        except ProjectError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
        archive = shutil.make_archive(
            str(Path(tempfile.gettempdir()) / f"orpheus_{sha256(name.encode('utf-8')).hexdigest()}"),
            "zip", root_dir=pdir,
        )
        return FileResponse(archive, filename=f"{pdir.name}.zip")

    # ---- static UI hosting (single-command mode: API + web on one port)
    ui_build = root / "ui" / "build"
    if (ui_build / "index.html").exists():
        from fastapi.staticfiles import StaticFiles

        app.mount("/", StaticFiles(directory=ui_build, html=True), name="ui")
    else:
        @app.get("/")
        def index_hint() -> dict[str, Any]:
            return {
                "hint": "UI build not found. Run `cd ui && npm run build` for single-command "
                        "mode, or `npm start` for frontend development (API is under /api)."
            }

    return app
