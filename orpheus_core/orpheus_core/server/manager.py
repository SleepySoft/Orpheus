"""In-memory project management with workspace persistence.

Projects live in memory as Project objects (ProjectManager._records) and are
written through to ``<project_root>/workspace/<name>/project.yaml`` on every
mutation. Components are NOT projects: they remain a global, read-only library
handled by the Registry.
"""

from __future__ import annotations

import copy
import hashlib
import os
import re
import shutil
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import uuid
import yaml
import jsonschema

from orpheus_core import schemas
from orpheus_core.environment_store import save_project_document
from orpheus_core.project import Graph, Project, ProjectLoader, Task, project_to_dict, readonly_layout_views
from orpheus_core.layout import apply_layout, filter_edge_labels, filter_node_ui, load_document_layout, reference_path, save_document, split_document_layout, validate_layout, write_yaml_if_changed

_INVALID_PATH_CHARS = re.compile(r'[<>:"\\|?*\x00-\x1f]')
_RESERVED_PATH_NAME = re.compile(r"^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(\.|$)", re.I)
_IGNORED_DIRECTORIES = {"node_modules", "__pycache__"}


class ProjectError(Exception):
    """Base project error carrying an HTTP-ish status code."""

    status_code = 400

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


class ProjectNotFoundError(ProjectError):
    status_code = 404


class ProjectExistsError(ProjectError):
    status_code = 409


class ProjectValidationError(ProjectError):
    status_code = 400


class ProjectRevisionError(ProjectError):
    def __init__(self, revision: str | None):
        self.status_code = 428 if revision is None else 412
        super().__init__("保存工程必须提供 If-Match 版本。" if revision is None else
                         "工程已在磁盘上更新，当前草稿未写入，请重新加载后再编辑。")


class ProjectLayoutConflictError(ProjectError):
    status_code = 412


@dataclass
class ProjectRecord:
    """A project loaded in memory."""

    name: str
    project: Project
    path: Path  # absolute path to project.yaml
    dirty: bool = False
    last_saved: float = field(default_factory=time.time)
    loaded_mtime_ns: int = 0
    dependency_versions: dict[Path, tuple[int, int, str]] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.dependency_versions = self.current_dependency_versions()

    def current_dependency_versions(self) -> dict[Path, tuple[int, int, str]]:
        versions = {}
        paths = {self.path, *self.project.environment_files.values(), *self.project.component_manifests, *self.project.layout_files,
                 *self.project.component_export_files}
        if self.project.registry:
            for graph in [self.project.graph, *(sub.graph for sub in self.project.subcomponents)]:
                for node in graph.nodes.values():
                    info = self.project.registry.get(node.component.removeprefix("sub:"))
                    if info:
                        paths.add(info.manifest_path)
        for path in paths:
            if path.is_file():
                stat = path.stat()
                versions[path] = (stat.st_mtime_ns, stat.st_size, hashlib.sha256(path.read_bytes()).hexdigest())
            else:
                versions[path] = (0, 0, "")
        return versions

    @property
    def directory(self) -> Path:
        return self.path.parent

    @property
    def revision(self) -> str:
        entries = sorted((str(path), version) for path, version in self.dependency_versions.items())
        return '"' + hashlib.sha256(repr(entries).encode("utf-8")).hexdigest() + '"'


class ProjectManager:
    """Manages projects in memory, persisted under workspace/<name>/."""

    def __init__(self, project_root: Path, registry=None):
        self.project_root = Path(project_root).resolve()
        self.workspace = (self.project_root / "workspace").resolve()
        self.workspace.mkdir(parents=True, exist_ok=True)
        self._loader = ProjectLoader(registry, package_root=self.workspace)
        self._schema = schemas.load_project_schema()
        self._records: dict[str, ProjectRecord] = {}
        self._lock = threading.RLock()

    # ------------------------------------------------------------------ paths

    @staticmethod
    def _validate_name(name: str) -> None:
        parts = (name or "").split("/")
        if any(
            not part or part.startswith(".") or part.endswith((" ", "."))
            or part in _IGNORED_DIRECTORIES
            or _INVALID_PATH_CHARS.search(part) or _RESERVED_PATH_NAME.match(part)
            for part in parts
        ):
            raise ProjectValidationError(
                f"无效工程路径 {name!r}：请使用 workspace 内的相对路径，以 / 分隔目录，"
                "不可包含隐藏目录、上级目录、Windows 保留名称或非法文件名字符"
            )

    def project_dir(self, name: str) -> Path:
        self._validate_name(name)
        directory = self.workspace.joinpath(*name.split("/"))
        if directory.resolve() != directory:
            raise ProjectValidationError(f"工程路径不可经过符号链接或目录联接：{name}")
        return directory

    def _project_yaml(self, name: str) -> Path:
        path = self.project_dir(name) / "project.yaml"
        if path.is_symlink():
            raise ProjectValidationError(f"工程文件不可为符号链接：{name}")
        return path

    def project_paths(self, *, for_browsing: bool = False) -> list[Path]:
        """递归发现工程；仅浏览时遵循 .noproj，删除保护仍检查隐藏工程。"""
        def scan_error(error: OSError) -> None:
            raise ProjectValidationError(f"扫描 workspace 失败：{error}") from error

        paths = []
        for directory, children, files in os.walk(self.workspace, onerror=scan_error):
            if for_browsing and ".noproj" in files:
                children.clear()
                continue
            parent = Path(directory)
            children[:] = sorted(
                child for child in children
                if not child.startswith(".") and child not in _IGNORED_DIRECTORIES
                and (parent / child).resolve() == parent / child
            )
            path = parent / "project.yaml"
            if (
                parent != self.workspace and "project.yaml" in files
                and path.is_file() and not path.is_symlink()
            ):
                paths.append(path)
        return sorted(paths)

    # ------------------------------------------------------------------ CRUD

    def list_projects(self) -> list[dict[str, Any]]:
        """List projects on disk, merged with in-memory dirty state."""
        result: list[dict[str, Any]] = []
        for yaml_path in self.project_paths(for_browsing=True):
            name = yaml_path.parent.relative_to(self.workspace).as_posix()
            metadata: dict[str, Any] = {}
            error = None
            try:
                with open(yaml_path, "r", encoding="utf-8") as f:
                    document = yaml.safe_load(f) or {}
                if not isinstance(document, dict):
                    raise ValueError("工程文档必须为映射")
                metadata = document.get("metadata", {}) or {}
                if not isinstance(metadata, dict):
                    raise ValueError("metadata 必须为映射")
            except (OSError, UnicodeError, yaml.YAMLError, ValueError) as exc:
                error = f"读取工程信息失败：{exc}"
                metadata = {}
            rec = self._records.get(name)
            item = {
                "name": name,
                "metadata": metadata,
                "mtime": yaml_path.stat().st_mtime,
                "dirty": rec.dirty if rec else False,
                "open": rec is not None,
            }
            if error:
                item["error"] = error
            result.append(item)
        return sorted(result, key=lambda item: item["name"])

    def list_examples(self) -> list[str]:
        """List flat YAML and directory examples under <root>/examples/."""
        examples = self.project_root / "examples"
        if not examples.exists():
            return []
        names = {path.stem for path in examples.glob("*.yaml")}
        names.update(
            child.name
            for child in examples.iterdir()
            if child.is_dir() and (child / "project.yaml").is_file()
        )
        return sorted(names)

    def create(self, name: str, from_example: str | None = None, *, model_project: bool = False) -> ProjectRecord:
        with self._lock:
            pdir = self.project_dir(name)
            yaml_path = self._project_yaml(name)
            if yaml_path.exists():
                raise ProjectExistsError(f"project already exists: {name}")
            pdir.mkdir(parents=True, exist_ok=True)

            if from_example:
                project = self._import_example(from_example, pdir)
                project.metadata["name"] = name
            else:
                project = Project(
                    metadata={"name": name, "description": ""},
                    sample_rate=48000,
                    block_size=128,
                    buffer_size=0,
                )
                project.tasks["default"] = Task(id="default", name="Default")
                project.graph = Graph()
                if model_project:
                    project.extra.update(models=[], active_environment="默认环境")
                    project.flow_mode = "task_sequence"

            if project.extra.get("models") and project.subcomponents:
                root_doc = self._persist_composite_definitions(name, project_to_dict(project), project)
                save_project_document(root_doc, yaml_path, existing=project.environment_files,
                                      extra_node_ui=project.node_ui, extra_edge_labels=project.edge_labels)
            else:
                self._loader.save(project, yaml_path)
            rec = ProjectRecord(
                name=name,
                project=self._load_project(yaml_path),
                path=yaml_path,
                loaded_mtime_ns=yaml_path.stat().st_mtime_ns,
            )
            self._records[name] = rec
            return rec

    def _import_example(self, example: str, pdir: Path) -> Project:
        example_root = self.project_root / "examples" / example
        if (example_root / "project.yaml").is_file():
            shutil.copytree(example_root, pdir, dirs_exist_ok=True)
            for generated in pdir.glob("*.plan.json"):
                generated.unlink()
            return self._loader.load(pdir / "project.yaml")

        src = self.project_root / "examples" / f"{example}.yaml"
        if not src.exists():
            raise ProjectNotFoundError(f"example not found: {example}")
        project = self._loader.load(src)
        # Copy optional documentation sidecars from the example directory.
        for sidecar_name in (f"{example}.notes.md", f"{example}.node-notes.json"):
            sidecar_src = self.project_root / "examples" / sidecar_name
            if sidecar_src.is_file():
                shutil.copy2(sidecar_src, pdir / sidecar_name.replace(f"{example}.", ""))
        # Rewrite file_path params to project-relative paths. A node with an
        # incoming connection but no outgoing one is a sink: its file is an
        # output and goes to outputs/. Other existing files are inputs and get
        # copied into the project dir.
        incoming = {c.to_ref.node_id for c in project.graph.connections}
        outgoing = {c.from_ref.node_id for c in project.graph.connections}
        for node in project.graph.nodes.values():
            file_path = node.params.get("file_path")
            if not isinstance(file_path, str) or not file_path:
                continue
            p = Path(file_path)
            is_sink = node.id in incoming and node.id not in outgoing
            # 源文件解析：绝对路径直接用；相对路径相对示例目录解析（示例可移植）。
            src = p if p.is_absolute() else src.parent / p
            if is_sink or not src.is_file():
                # 输出文件或源文件不存在 → 落到 outputs/（保持历史行为）
                node.params["file_path"] = f"outputs/{p.name}"
                continue
            dest = pdir / p.name
            if dest.resolve() != src.resolve():
                shutil.copy2(src, dest)
            node.params["file_path"] = p.name
        return project

    def get(self, name: str) -> ProjectRecord:
        """Get a project record, loading from disk on first access."""
        with self._lock:
            yaml_path = self._project_yaml(name)
            rec = self._records.get(name)
            if rec is not None:
                current_mtime_ns = rec.path.stat().st_mtime_ns if rec.path.is_file() else 0
                if not rec.dirty and rec.current_dependency_versions() != rec.dependency_versions:
                    # 公共声明也可能由外部编辑器修改；仅刷新本工程已经引用的公共组件。
                    installed = self._loader._registry
                    if installed:
                        current = rec.current_dependency_versions()
                        for info in installed.list_components():
                            path = info.manifest_path
                            if path in rec.dependency_versions and current.get(path) != rec.dependency_versions[path]:
                                try:
                                    from orpheus_core.registry import Registry
                                    fresh = Registry().add_manifest(path)
                                    if fresh.id != info.id:
                                        raise ValueError("组件 ID 已变化，请重新扫描组件库")
                                    installed.add_manifest(path, replace=True)
                                except (ValueError, OSError, yaml.YAMLError, jsonschema.ValidationError) as exc:
                                    raise ProjectValidationError(f"组件声明载入失败：{exc}") from exc
                    rec = ProjectRecord(
                        name=name,
                        project=self._load_project(rec.path),
                        path=rec.path,
                        loaded_mtime_ns=current_mtime_ns,
                    )
                    self._records[name] = rec
                return rec
            if not yaml_path.is_file():
                raise ProjectNotFoundError(f"project not found: {name}")
            project = self._load_project(yaml_path)
            rec = ProjectRecord(
                name=name,
                project=project,
                path=yaml_path,
                loaded_mtime_ns=yaml_path.stat().st_mtime_ns,
            )
            self._records[name] = rec
            return rec

    def _load_project(self, path: Path) -> Project:
        try:
            return self._loader.load(path)
        except (ValueError, OSError, yaml.YAMLError, jsonschema.ValidationError) as exc:
            raise ProjectValidationError(f"加载工程或布局失败：{exc}") from exc

    def invalidate_cached_projects(self) -> int:
        """Drop loaded projects so Registry forks rebuild on next access.

        Project mutations are persisted synchronously, so records are only a
        cache. A global component rescan otherwise leaves each loaded project
        pointing at the old Registry snapshot.
        """
        with self._lock:
            count = len(self._records)
            self._records.clear()
            return count

    def get_document(self, name: str) -> dict[str, Any]:
        """Return the project as a plain JSON-serializable document."""
        return self.get_snapshot(name)[0]

    def get_snapshot(self, name: str) -> tuple[dict[str, Any], str]:
        with self._lock:
            rec = self.get(name)
            return project_to_dict(rec.project, materialize_imports=True), rec.revision

    def patch_positions(self, name: str, view: str, patch: dict[str, Any]) -> tuple[str, str]:
        """更新已有节点坐标，不写结构文件，不凭坐标恢复节点。"""
        with self._lock:
            rec = self.get(name)
            project = rec.project
            if view == "main":
                nodes = project.graph.nodes
                bridge_ids = {bridge.id for bridge in project.bridges}
            else:
                sub = next((sub for sub in project.subcomponents if "sub:" + sub.id == view), None)
                if sub is None:
                    raise ProjectLayoutConflictError(f"视图已不存在：{view}，未保存布局。")
                nodes, bridge_ids = sub.graph.nodes, set()
            positions: dict[str, dict[str, Any]] = {"nodes": {}, "bridges": {}}
            for node_id, change in patch.items():
                node = nodes.get(node_id)
                if node is not None and node.component == change["component"]:
                    positions["nodes"][node_id] = change["position"]
                elif node_id in bridge_ids and change["component"] == "@bridge":
                    positions["bridges"][node_id] = change["position"]
                else:
                    raise ProjectLayoutConflictError(f"节点已删除或更换组件：{node_id}，未保存布局。")
            if view == "main" and project.environment_files:
                file = project.environment_files[project.extra["active_environment"]]
                data = yaml.safe_load(file.read_text(encoding="utf-8"))
                for kind, entries in (("nodes", data["graph"]["nodes"]), ("bridges", data.get("bridges", []))):
                    for item in entries:
                        if item["id"] in positions[kind]:
                            item["position"] = positions[kind][item["id"]]
                write_yaml_if_changed(file, data)
                return rec.revision, self.get(name).revision
            if not project.layout_reference:
                raise ProjectValidationError("工程尚无独立布局文件，请由编辑者保存工程一次后再移动节点。")
            try:
                _, layout, path = load_document_layout({"layout": project.layout_reference}, rec.path)
                assert path is not None
                target = layout["views"].setdefault(view, {})
                for kind, updates in positions.items():
                    if updates:
                        target.setdefault(kind, {}).update(updates)
                validate_layout(layout)
                write_yaml_if_changed(path, layout)
            except (ValueError, OSError, yaml.YAMLError, jsonschema.ValidationError) as exc:
                raise ProjectValidationError(f"保存布局失败：{exc}") from exc
            return rec.revision, self.get(name).revision

    @staticmethod
    def _merge_composite_manifest(existing: dict[str, Any], sub: dict[str, Any]) -> dict[str, Any]:
        from orpheus_core.component_definition import composite_interface_members

        manifest = dict(existing)
        manifest.update({
            "id": sub["id"],
            "name": sub.get("name", sub["id"]),
            "description": sub.get("description", ""),
            "version": manifest.get("version", "1.0.0"),
            "abi_version": manifest.get("abi_version", 1),
            "package_type": "composite",
            "category": manifest.get("category", "工程/复合组件"),
            "graph": sub.get("graph", {"nodes": [], "connections": []}),
        })
        existing_ports, existing_parameters = composite_interface_members(existing)
        old_ports = {port["id"]: port for port in existing_ports}
        ports = []
        for port in sub.get("ports", []) or []:
            merged = dict(old_ports.get(port["id"], {}))
            merged.update(port)
            ports.append(merged)
        manifest["ports"] = ports
        old_parameters = {
            parameter["id"]: parameter
            for parameter in existing_parameters
        }
        parameters = []
        for parameter in sub.get("public_parameters", []) or []:
            merged = dict(old_parameters.get(parameter["id"], {}))
            merged.update(parameter)
            merged.setdefault("type", "float")
            parameters.append(merged)
        manifest["parameters"] = parameters
        manifest.pop("public_ports", None)
        manifest.pop("public_parameters", None)
        if not existing or "interfaces" in existing:
            items = [*manifest.pop("ports"), *manifest.pop("parameters")]
            if len({item["id"] for item in items}) != len(items):
                raise ValueError(f"复合组件 {sub['id']} 的端口和参数不能重名")
            manifest["interfaces"] = {
                item["id"]: {key: value for key, value in item.items() if key != "id"}
                for item in items
            }
        return manifest

    def _persist_composite_definitions(
        self,
        name: str,
        document: dict[str, Any],
        current: Project,
    ) -> dict[str, Any]:
        """Write materialized composite definitions back to their own files."""
        root_document = dict(document)
        imports = list(root_document.get("imports", []) or [])
        existing_paths = {
            sub.id: sub.source_path
            for sub in current.subcomponents
            if sub.imported and not sub.read_only and sub.source_path is not None
        }
        read_only_ids = {sub.id for sub in current.subcomponents if sub.imported and sub.read_only}
        previous_models = {}
        if current.extra.get("models"):
            previous_models = {sub["id"]: sub
                               for sub in project_to_dict(current, materialize_imports=True).get("subcomponents", [])
                               if sub["id"] in current.extra["models"]}
        inline: list[dict[str, Any]] = []
        for sub in root_document.get("subcomponents", []) or []:
            component_id = sub.get("id", "")
            if component_id in read_only_ids or sub.get("read_only"):
                continue
            source_path = existing_paths.get(component_id)
            if source_path is None:
                if "." not in component_id:
                    inline.append(sub)
                    continue
                folder = "models" if component_id in document.get("models", []) else "components"
                directory = self.project_dir(name).resolve()
                source_path = (directory / folder / f"{component_id}.component.yaml").resolve()
                if source_path.parent != directory / folder:
                    raise ValueError("组件定义必须位于本工程目录")
                if source_path.is_file() and folder == "models":
                    # 已移出工程的文件可能仍有外部引用，不覆盖旧定义。
                    source_path = source_path.with_name(f"{component_id}-{uuid.uuid4().hex[:8]}.component.yaml")
            # 同一个打开的编辑器在首次保存后可能仍未收到新增定义的导入路径。
            if source_path.parent in (self.project_dir(name) / "models", self.project_dir(name) / "components"):
                relative = source_path.relative_to(self.project_dir(name)).as_posix()
                if relative not in imports and (component_id not in existing_paths or relative in current.imports):
                    imports.append(relative)
            if component_id in existing_paths and sub == previous_models.get(component_id):
                continue
            existing: dict[str, Any] = {}
            if source_path.is_file():
                with open(source_path, "r", encoding="utf-8") as stream:
                    existing = yaml.safe_load(stream) or {}
            manifest = self._merge_composite_manifest(existing, sub)
            from orpheus_core.component_definition import normalize_composite_manifest
            normalize_composite_manifest(manifest)
            source_path.parent.mkdir(parents=True, exist_ok=True)
            save_document(manifest, source_path)
        # 从工程中移除模型只解除本地文件引用，不删除文件或改动共享组件。
        for removed in set(current.extra.get("models", [])) - set(document.get("models", [])):
            previous = existing_paths.get(removed)
            if previous and previous.parent == self.project_dir(name) / "models":
                imports = [item for item in imports if item != f"models/{previous.name}"]
        if imports:
            root_document["imports"] = imports
        else:
            root_document.pop("imports", None)
        if inline:
            root_document["subcomponents"] = inline
        else:
            root_document.pop("subcomponents", None)
        return root_document

    def put(self, name: str, doc: dict[str, Any], *, expected_revision: str | None = None,
            require_revision: bool = False) -> ProjectRecord:
        """Validate and persist a full project document (write-through)."""
        with self._lock:
            yaml_path = self._project_yaml(name)
            if not yaml_path.is_file():
                raise ProjectNotFoundError(f"project not found: {name}")
            try:
                schemas.validate(doc, self._schema)
            except Exception as exc:
                raise ProjectValidationError(f"invalid project document: {exc}") from exc
            record = self.get(name)
            if require_revision and expected_revision != record.revision:
                raise ProjectRevisionError(expected_revision)
            current = record.project
            try:
                # 在改写任何定义前校验全部坐标；公共定义仅在工程布局中保存位置覆盖。
                _, layout = split_document_layout(doc)
                doc = apply_layout(doc, layout)
                reference_path(doc, yaml_path)
                imports = doc.get("imports", [])
                definitions = current
                if imports != current.imports and any(
                    isinstance(item, dict) and "package" in item for item in imports
                ):
                    definitions = self._loader.load_document(doc, yaml_path)
                    read_only = {sub.id for sub in definitions.subcomponents if sub.imported and sub.read_only}
                    for sub in doc.get("subcomponents", []):
                        if sub["id"] in read_only:
                            sub["read_only"] = True
                persistent_doc = self._persist_composite_definitions(name, doc, current)
                readonly_views = readonly_layout_views(definitions, doc)
                node_ui = filter_node_ui(doc, layout.get("node_ui", current.node_ui))
                edge_labels = filter_edge_labels(doc, doc.get("layout", {}).get("edge_labels", current.edge_labels))
                if current.layout_reference and "file" not in doc.get("layout", {}):
                    persistent_doc["layout"] = copy.deepcopy(current.layout_reference)
                save_project_document(persistent_doc, yaml_path, existing=current.environment_files,
                                       extra_views=readonly_views,
                                       extra_node_ui=node_ui, extra_edge_labels=edge_labels)
                project = self._loader.load(yaml_path)
            except Exception as exc:
                raise ProjectValidationError(f"invalid project document: {exc}") from exc
            rec = ProjectRecord(
                name=name,
                project=project,
                path=yaml_path,
                loaded_mtime_ns=yaml_path.stat().st_mtime_ns,
            )
            saved_definitions = {
                sub.source_path for sub in project.subcomponents
                if sub.imported and not sub.read_only and sub.source_path is not None
            }
            # 一个定义可被父、子工程共同导入；保存后不能继续返回另一工程的旧快照。
            for cached_name, cached in list(self._records.items()):
                if cached_name != name and any(
                    sub.source_path in saved_definitions
                    for sub in cached.project.subcomponents
                ):
                    self._records.pop(cached_name)
            self._records[name] = rec
            return rec

    def delete(self, name: str) -> None:
        with self._lock:
            pdir = self.project_dir(name)
            if not self._project_yaml(name).is_file():
                raise ProjectNotFoundError(f"project not found: {name}")
            nested = [
                path.parent.relative_to(self.workspace).as_posix()
                for path in self.project_paths()
                if path.parent != pdir and pdir in path.parents
            ]
            if nested:
                raise ProjectValidationError(
                    f"工程目录包含子工程，请先移动或删除子工程：{', '.join(nested)}"
                )
            self._records.pop(name, None)
            shutil.rmtree(pdir)
