"""组件内容指纹、跨进程构建锁与原子构建记录。时间戳不作为最新性依据。"""
from contextlib import contextmanager
from dataclasses import dataclass
from functools import lru_cache
from hashlib import sha256
import json
import os
from pathlib import Path
import threading
from types import MappingProxyType
from typing import Mapping
import uuid
from orpheus_core.i18n import is_component_locale_file


class BuildStateError(ValueError):
    pass


_local = threading.local()


@lru_cache(maxsize=None)
def _thread_lock(path):
    return threading.Lock()


@contextmanager
def build_lock(directory):
    """同线程可重入；不同线程／进程立即报告忙，进程退出自动释放 OS 锁。"""
    directory = Path(directory).resolve()
    key = str(directory)
    held = getattr(_local, "held", set())
    if key in held:
        yield
        return
    mutex = _thread_lock(key)
    if not mutex.acquire(blocking=False):
        raise BuildStateError("已有生成或构建操作进行中，请稍后重试")
    handle = None
    try:
        directory.mkdir(parents=True, exist_ok=True)
        handle = (directory / ".component_build.lock").open("a+b")
        if handle.seek(0, 2) == 0:
            handle.write(b"\0")
            handle.flush()
        handle.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise BuildStateError("其它进程正在生成或构建组件，请稍后重试") from exc
        _local.held = held | {key}
        yield
    finally:
        _local.held = held
        try:
            if handle:
                # 关闭句柄会释放 OS 锁；异常退出／进程终止也不会遗留逻辑上的占锁。
                handle.close()
        finally:
            mutex.release()



def file_hash(path):
    digest = sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def digest(value):
    return sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


_INPUT_EXTENSIONS = frozenset({".c", ".h", ".cc", ".cpp", ".cxx", ".hpp", ".hh", ".hxx",
                               ".inc", ".s", ".asm", ".cmake", ".yaml", ".yml", ".json"})


@dataclass(frozen=True)
class SharedInputs:
    """Immutable, request-local shared content snapshot. Never cache across builds."""

    project_root: Path
    build_dir: Path
    digest: str
    dependencies: Mapping[str, str]


def inputs(info, project_root, build_dir, shared=None):
    root = info.root_dir.resolve()
    files = {}
    manifest = getattr(info, "manifest", {})
    extensions = _INPUT_EXTENSIONS
    for directory, folders, names in os.walk(root, followlinks=False):
        folders[:] = sorted(name for name in folders if not name.startswith(".")
                            and name not in {"build", "logs", "outputs", "__pycache__", "node_modules"})
        for folder in folders:
            path = Path(directory) / folder
            if path.is_symlink() or path.resolve() != path:
                raise BuildStateError(f"构建输入目录不可经过符号链接或目录联接：{folder}")
        for name in sorted(names):
            path = Path(directory) / name
            if name.startswith(".") or (path.suffix.lower() not in extensions and name != "CMakeLists.txt"):
                continue
            if is_component_locale_file(name):
                continue  # 本地化显示元数据不参与构建与代码生成
            if path.is_symlink() or not path.resolve().is_relative_to(root):
                raise BuildStateError(f"构建输入不可越过组件包边界：{path.name}")
            files[path.relative_to(root).as_posix()] = file_hash(path)
    project_root = Path(project_root).resolve()
    for relative in [*manifest.get("sources", []), *manifest.get("headers", [])]:
        if isinstance(relative, str):
            path = (root / relative).resolve()
            if not path.is_relative_to(root):
                files["declared:" + str(path)] = file_hash(path) if path.is_file() else "missing"
    # 仓库内显式声明的共享头文件目录也参与检测；系统 SDK 由工具链信息界定。
    for relative in manifest.get("include_dirs", []):
        if not isinstance(relative, str):
            continue
        folder = (root / relative).resolve()
        if folder.is_relative_to(root) or not folder.is_relative_to(project_root) or not folder.is_dir():
            continue
        if any(folder.is_relative_to(project_root / name) for name in ("orpheus_abi", "third_party")):
            continue
        for directory, directories, names in os.walk(folder, followlinks=False):
            directories[:] = [name for name in directories if not name.startswith(".") and name not in {"build", "node_modules", "__pycache__"}]
            for name in names:
                path = Path(directory) / name
                if path.suffix.lower() in {".h", ".hpp", ".hh", ".hxx", ".inc"}:
                    files["include:" + str(path.resolve())] = file_hash(path)
    if shared is None:
        shared = shared_inputs(project_root, build_dir)
    elif (shared.project_root != project_root or shared.build_dir != Path(build_dir).resolve()):
        raise BuildStateError("Shared build fingerprint belongs to a different project/build directory")
    # Preserve v1 receipt schema and content hash. The copy prevents callers from
    # modifying the snapshot or another component's receipt through dependencies.
    value = {"version": 1, "manifest": str(info.manifest_path.resolve()), "files": files,
             "shared": shared.digest, "dependencies": dict(shared.dependencies)}
    return {**value, "hash": digest(value)}


def shared_inputs(project_root, build_dir):
    """Hash shared ABI, generators, dependencies and toolchain once per phase.

    Call again after configure/build to verify that inputs did not change.
    No global caching, timestamps, or directory-only freshness shortcuts.
    """
    project_root = Path(project_root).resolve()
    build_dir = Path(build_dir).resolve()
    extensions = _INPUT_EXTENSIONS
    shared = {}
    for folder in (project_root / "orpheus_abi", project_root / "third_party", project_root / "cmake"):
        if folder.exists():
            for path in sorted(folder.rglob("*")):
                if path.is_file() and (path.suffix.lower() in extensions or path.name == "CMakeLists.txt"):
                    shared[path.relative_to(project_root).as_posix()] = file_hash(path)
    for path in (project_root / "CMakeLists.txt", project_root / "components/CMakeLists.txt",
                 project_root / "orpheus_core/orpheus_core/component_codegen.py",
                 project_root / "orpheus_core/orpheus_core/component_definition.py"):
        if path.is_file():
            shared[path.relative_to(project_root).as_posix()] = file_hash(path)
    toolchain = {}
    cache = build_dir / "CMakeCache.txt"
    if cache.is_file():
        for line in cache.read_text(encoding="utf-8", errors="replace").splitlines():
            key = line.split(":", 1)[0]
            # 包括链接参数和用户自定义 option；排除切换导入包产生的位置缓存。
            # MAKEFILES 计数随每次 configure 的组件集合抖动，与编译结果无关，排除以免全量误重建。
            if ("=" in line and ":" in line and not line.startswith(("#", "//"))
                    and key != "ORPHEUS_EXTRA_COMPONENT_DIRS"
                    and key != "CMAKE_NUMBER_OF_MAKEFILES"
                    and not key.endswith(("_SOURCE_DIR", "_BINARY_DIR", "_IS_TOP_LEVEL"))):
                toolchain[key] = line.split("=", 1)[1]
        for key in ("CMAKE_C_COMPILER", "CMAKE_CXX_COMPILER", "CMAKE_TOOLCHAIN_FILE"):
            path = Path(toolchain.get(key, ""))
            if path.is_file():
                toolchain[key + "_sha256"] = file_hash(path)
    common = {"files": shared, "toolchain": toolchain}
    return SharedInputs(project_root, build_dir, digest(common), MappingProxyType(shared))


def record_path(build_dir, component_id):
    return Path(build_dir) / ".component_builds" / f"{digest(component_id)}.json"


def read_record(path):
    try:
        value = json.loads(Path(path).read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def write_record(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{uuid.uuid4().hex}.tmp")
    try:
        temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8", newline="\n")
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def invalidate_objects(build_dir, target, shared_changed):
    """指纹变化必须令 Ninja 重编译，即使外部工具保留了原时间戳。只清理构建对象文件。"""
    targets = (target,) if isinstance(target, str) else target
    object_dirs = {f"{name}.dir" for name in targets}
    root = Path(build_dir).resolve()
    for path in root.rglob("*"):
        if path.suffix.lower() not in {".obj", ".o"} or not path.is_file() or path.is_symlink():
            continue
        parts = path.relative_to(root).parts
        if "CMakeFiles" in parts and (shared_changed or object_dirs.intersection(parts)):
            if not path.resolve().is_relative_to(root):
                raise BuildStateError("拒绝清理构建目录以外的对象文件")
            path.unlink()
