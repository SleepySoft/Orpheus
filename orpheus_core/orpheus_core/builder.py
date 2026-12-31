"""Build orchestrator: compile components into dynamic libraries."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from orpheus_core.registry import ComponentInfo, Registry
from orpheus_core.build_state import (build_lock, inputs, shared_inputs, file_hash, record_path, read_record,
                                      write_record, invalidate_objects, BuildStateError)


class BuildError(Exception):
    pass


def _find_vcvars64() -> str | None:
    """Locate vcvars64.bat for the latest VS install, or None."""
    candidates: list[Path] = []
    if os.environ.get("VSINSTALLDIR"):
        candidates.append(Path(os.environ["VSINSTALLDIR"]) / "VC" / "Auxiliary" / "Build" / "vcvars64.bat")
    vswhere = (
        Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"))
        / "Microsoft Visual Studio" / "Installer" / "vswhere.exe"
    )
    if vswhere.exists():
        try:
            out = subprocess.run(
                [
                    str(vswhere),
                    "-latest",
                    "-products",
                    "*",
                    "-requires",
                    "Microsoft.VisualStudio.Component.VC.Tools.x86.x64",
                    "-property",
                    "installationPath",
                ],
                capture_output=True,
                text=True,
                timeout=15,
            )
            install = out.stdout.strip()
            if install:
                candidates.append(Path(install) / "VC" / "Auxiliary" / "Build" / "vcvars64.bat")
        except (OSError, subprocess.SubprocessError):
            pass
    for p in candidates:
        if p.exists():
            return str(p)
    return None


def configured_c_compiler(build_dir: Path) -> str | None:
    """Return the configured C compiler path from CMakeCache, if available."""
    cache = Path(build_dir) / "CMakeCache.txt"
    if not cache.exists():
        return None
    try:
        for line in cache.read_text(encoding="utf-8", errors="ignore").splitlines():
            if line.startswith("CMAKE_C_COMPILER:") and "=" in line:
                return line.split("=", 1)[1].strip()
    except OSError:
        pass
    return None


def _configured_compiler_is_msvc(build_dir: Path) -> bool:
    """Check whether the configured C compiler is MSVC (cl.exe)."""
    compiler = configured_c_compiler(build_dir)
    return bool(compiler and ("MSVC" in compiler or "cl.exe" in compiler.lower()))


def run_cmake_with_msvc_env(
    args: list[str], cwd: Path, build_dir: Path
) -> subprocess.CompletedProcess[str]:
    """Run a cmake command, loading the MSVC environment first when needed.

    Ninja + MSVC requires INCLUDE/LIB environment variables (from vcvars64.bat).
    When the configured compiler is MSVC, wrap the command via cmd so plain
    shells work too; MinGW/gcc builds are unaffected.
    """
    env = os.environ.copy()
    # 编译器探测与构建使用同一语言，保证 Ninja 的头文件依赖前缀一致。
    env["VSLANG"] = "1033"
    cache = Path(build_dir) / "CMakeCache.txt"
    command: str | list[str] = args
    shell = False
    if _configured_compiler_is_msvc(build_dir) or not cache.exists():
        vcvars = _find_vcvars64()
        if vcvars:
            quoted = " ".join(f'"{a}"' for a in args)
            command = f'call "{vcvars}" >nul && {quoted}'
            shell = True
    result = subprocess.run(
        command, cwd=cwd, env=env, shell=shell, capture_output=True, text=True,
        encoding="utf-8", errors="replace",
    )
    output = (result.stdout or "") + (result.stderr or "")
    transient_archive_lock = (
        os.name == "nt"
        and len(args) >= 2
        and args[0] == "cmake"
        and args[1] == "--build"
        and "-j1" not in args
        and not ("--parallel" in args and args[args.index("--parallel") + 1] == "1")
        and "could not create temporary file whilst writing archive: Permission denied" in output
    )
    if result.returncode != 0 and transient_archive_lock:
        retry_args = list(args)
        if "--parallel" in retry_args:
            index = retry_args.index("--parallel")
            retry_args[index:index+2] = ["--parallel", "1"]
        else:
            retry_args.extend(["--", "-j1"])
        return run_cmake_with_msvc_env(retry_args, cwd, build_dir)
    return result


class ComponentBuilder:
    def __init__(
        self,
        project_root: Path,
        build_dir: Path,
        registry: Registry,
        cmake_generator: str = "Ninja",
    ):
        self.project_root = Path(project_root)
        self.build_dir = Path(build_dir)
        self.registry = registry
        self.cmake_generator = cmake_generator
        self._configured_inputs = None

    def _run_cmake(self, args: list[str]) -> subprocess.CompletedProcess[str]:
        try:
            with build_lock(self.build_dir):
                return run_cmake_with_msvc_env(args, self.project_root, self.build_dir)
        except BuildStateError as exc:
            raise BuildError(str(exc)) from exc

    def _cmake_target_name(self, component_id: str) -> str:
        # orpheus.builtin.gain -> orpheus_builtin_gain
        return component_id.replace(".", "_")

    def _library_path(self, component_id: str) -> Path | None:
        target = self._cmake_target_name(component_id)
        candidates = [
            # 优先核对 Runtime 实际加载的文件，不让陈旧无前缀 DLL 遮住新产物。
            self.build_dir / "components" / f"lib{target}.dll",
            self.build_dir / "components" / f"{target}.dll",
            self.build_dir / "components" / f"lib{target}.so",
            self.build_dir / "components" / f"lib{target}.dylib",
        ]
        for c in candidates:
            if c.exists():
                return c
        return None

    def find_library(self, component_id: str) -> Path | None:
        """Return the built library path for a component, or None if not built."""
        return self._library_path(component_id)

    def _configuration_signature(self):
        paths = {self.project_root / "CMakeLists.txt", self.project_root / "components/CMakeLists.txt",
                 self.build_dir / "CMakeCache.txt", self.project_root / "orpheus_runtime/CMakeLists.txt",
                 self.project_root / "orpheus_abi/CMakeLists.txt"}
        for folder in ("cmake", "orpheus_runtime", "orpheus_abi", "third_party"):
            path = self.project_root / folder
            if path.exists():
                paths.update(path.rglob("*.cmake"))
                paths.update(path.rglob("CMakeLists.txt"))
        for info in self.registry.list_components():
            if info.package_type == "source":
                paths.add(info.manifest_path)
                paths.add(info.root_dir / "CMakeLists.txt")
                paths.update(info.root_dir.rglob("*.cmake"))
        return {str(path.resolve()): file_hash(path) for path in paths if path.is_file()}

    def configure(self, extra_cmake_args: list[str] | None = None) -> None:
        self.build_dir.mkdir(parents=True, exist_ok=True)
        args = [
            "cmake",
            "-S", str(self.project_root),
            "-B", str(self.build_dir),
            "-G", self.cmake_generator,
            "-DORPHEUS_BUILD_RUNTIME=ON",
            "-DORPHEUS_BUILD_COMPONENTS=ON",
            "-DORPHEUS_BUILD_TESTS=ON",
        ]
        if not any(value.startswith("-DORPHEUS_EXTRA_COMPONENT_DIRS=") for value in (extra_cmake_args or [])):
            global_root = (self.project_root / "components").resolve()
            imported = sorted({str(info.root_dir.resolve()) for info in self.registry.list_components()
                               if info.package_type == "source" and not info.root_dir.resolve().is_relative_to(global_root)
                               and not info.manifest.get("execution", {}).get("none")})
            args.append("-DORPHEUS_EXTRA_COMPONENT_DIRS=" + ";".join(imported))
        if extra_cmake_args:
            args.extend(extra_cmake_args)
        result = self._run_cmake(args)
        if result.returncode != 0:
            raise BuildError(f"cmake configure failed:\n{result.stderr}\n{result.stdout}")
        self._configured_inputs = self._configuration_signature()

    def configure_imported_components(self) -> None:
        """Configure source components imported outside the repository library."""
        global_root = (self.project_root / "components").resolve()
        external_dirs: list[str] = []
        for info in self.registry.list_components():
            if info.package_type != "source" or info.manifest.get("execution", {}).get("none"):
                continue
            component_root = info.root_dir.resolve()
            try:
                component_root.relative_to(global_root)
                continue
            except ValueError:
                pass
            if not (component_root / "CMakeLists.txt").is_file():
                raise BuildError(
                    f"imported source component {info.id} has no CMakeLists.txt: {component_root}"
                )
            external_dirs.append(str(component_root))
        argument = ";".join(sorted(set(external_dirs)))
        self.configure([f"-DORPHEUS_EXTRA_COMPONENT_DIRS={argument}"])

    def component_build_state(self, component_id: str, *, shared=None) -> dict:
        info = self.registry.get(component_id)
        if info is None:
            raise BuildError(f"component not in registry: {component_id}")
        snapshot = inputs(info, self.project_root, self.build_dir, shared=shared)
        library = self.find_library(component_id)
        record = read_record(record_path(self.build_dir, component_id))
        if not isinstance(record.get("files"), dict):
            record = {}
        current = bool(library and record.get("hash") == snapshot["hash"]
                       and record.get("library_sha256") == file_hash(library))
        changes = sorted(name for name in set(snapshot["files"]) | set(record.get("files", {}))
                         if snapshot["files"].get(name) != record.get("files", {}).get(name)) if record else []
        reason = ("已是最新" if current else "尚未构建" if not library
                  else "缺少可信构建记录，首次构建将建立内容哈希基线" if not record
                  else "组件文件已变化：" + "、".join(changes[:4]) if changes
                  else "ABI、生成器、工具链、组件来源或构建产物已变化")
        return {"hash": snapshot["hash"], "current": current, "reason": reason,
                "changed_files": changes, "snapshot": snapshot}

    def build_components(self, component_ids, *, runtime_target: tuple[str, Path] | None = None,
                         before_build=None, on_progress=None) -> list[str]:
        """Build only stale source targets in one locked CMake invocation.

        Callbacks receive a message and an optional (completed, total) tuple.
        No build is started (and before_build is not called) for a current batch.
        Return the source component IDs actually rebuilt, excluding the runtime.
        """
        return self._build_batch(component_ids, runtime_target=runtime_target,
                                 before_build=before_build, on_progress=on_progress)

    def _build_batch(self, component_ids, *, runtime_target=None, before_build=None,
                     on_progress=None, expected_hashes=None):
        expected_hashes = expected_hashes or {}
        def report(message, progress=None):
            if on_progress:
                on_progress(message, progress)

        def library_for(key):
            if runtime_key is not None and key == runtime_key:
                return runtime_output if runtime_output.is_file() else None
            return self.find_library(key)

        def snapshot_all(shared):
            return {key: inputs(info, self.project_root, self.build_dir, shared=shared)
                    for key, info in infos.items()}

        def classify(snapshots):
            current = {}
            for key, snapshot in snapshots.items():
                output = library_for(key)
                record = read_record(record_path(self.build_dir, key))
                if (output is not None and isinstance(record.get("files"), dict)
                        and record.get("hash") == snapshot["hash"]
                        and (key != runtime_key or record.get("runtime_object_schema") == 1)):
                    sha = file_hash(output)
                    if record.get("library_sha256") == sha:
                        current[key] = sha
            return current

        def verify_current(snapshots, artifacts, shared):
            # Re-read requested source and artifact content first, then take a
            # fresh shared snapshot. A shared edit during the component scan
            # cannot be hidden by the request-local snapshot.
            checked = snapshot_all(shared)
            checked_artifacts = classify(checked)
            checked_shared = shared_inputs(self.project_root, self.build_dir)
            if (checked_shared.digest != shared.digest
                    or any(checked[key]["hash"] != snapshots[key]["hash"] for key in infos)
                    or checked_artifacts != artifacts):
                raise BuildError("Build inputs or artifacts changed during cache verification; retry")

        try:
            with build_lock(self.build_dir):
                infos = {}
                for cid in dict.fromkeys(component_ids):
                    info = self.registry.get(cid)
                    if info is None:
                        raise BuildError(f"component not in registry: {cid}")
                    if info.package_type != "source":
                        raise BuildError(f"batch build requires source component: {cid}")
                    if "interfaces" in info.manifest and not info.manifest.get("execution", {}).get("none"):
                        from orpheus_core.component_codegen import check_generated
                        from orpheus_core.component_definition import ComponentDefinitionError
                        try:
                            check_generated(info.manifest_path)
                        except ComponentDefinitionError as exc:
                            raise BuildError(f"生成文件不可用：{cid}：{exc}") from exc
                    infos[cid] = info
                runtime_key = runtime_output = None
                if runtime_target is not None:
                    target, runtime_output = runtime_target
                    runtime_output = Path(runtime_output)
                    runtime_key = "@runtime:" + target
                    infos[runtime_key] = SimpleNamespace(
                        root_dir=self.project_root / "orpheus_runtime",
                        manifest_path=self.project_root / "orpheus_runtime/CMakeLists.txt")
                if not infos:
                    return []
                report("检查构建输入", (0, len(infos)))
                shared = shared_inputs(self.project_root, self.build_dir)
                initial = snapshot_all(shared)
                for key, expected in expected_hashes.items():
                    if expected is not None and initial[key]["hash"] != expected:
                        raise BuildError("构建输入在操作开始前变化；请刷新后重试")
                current = classify(initial)
                if len(current) == len(infos):
                    verify_current(initial, current, shared)
                    return []
                if before_build:
                    before_build()
                if self._configured_inputs != self._configuration_signature():
                    report("配置 CMake")
                    if any(key != runtime_key for key in infos):
                        self.configure_imported_components()
                    else:
                        self.configure()
                # Configure legitimately changes the toolchain cache, but must not
                # change any component or shared source inputs.
                configured_shared = shared_inputs(self.project_root, self.build_dir)
                configured = snapshot_all(configured_shared)
                for key, snapshot in configured.items():
                    if (initial[key]["files"] != snapshot["files"]
                            or initial[key]["dependencies"] != snapshot["dependencies"]):
                        raise BuildError("构建期间输入发生变化，未开始编译；请刷新后重试")
                current = classify(configured)
                dirty = [key for key in infos if key not in current]
                if not dirty:
                    verify_current(configured, current, configured_shared)
                    return []
                shared_path = self.build_dir / ".component_builds/shared.json"
                targets = [runtime_target[0] if key == runtime_key else self._cmake_target_name(key)
                           for key in dirty]
                invalidate_targets = list(targets)
                if runtime_key in dirty:
                    invalidate_targets.extend(("orpheus_runtime_lib", "orpheus_bridge_endpoint"))
                receipts = [record_path(self.build_dir, key) for key in dirty]
                # A failed or interrupted multi-target build must not leave an old
                # successful receipt for a target touched by the compiler.
                for path in receipts:
                    path.unlink(missing_ok=True)
                invalidate_objects(self.build_dir, invalidate_targets,
                                   read_record(shared_path).get("hash") != configured_shared.digest)
                jobs = min(8, max(1, os.cpu_count() or 1))
                report(f"编译 {len(targets)} 个目标", (0, len(targets)))
                result = self._run_cmake(["cmake", "--build", str(self.build_dir), "--parallel", str(jobs),
                                          "--target", *targets])
                if result.returncode != 0:
                    raise BuildError(f"build failed for {', '.join(targets)}:\n{result.stderr}\n{result.stdout}")
                report("核对构建输出和输入", (len(targets), len(targets)))
                final_shared = shared_inputs(self.project_root, self.build_dir)
                final = snapshot_all(final_shared)
                if any(final[key]["hash"] != configured[key]["hash"] for key in infos):
                    raise BuildError("构建期间输入发生变化，未标记成功；请刷新后重新构建")
                records = {}
                for key in infos:
                    library = library_for(key)
                    if library is None:
                        raise BuildError(f"library not found after building {key}")
                    sha = file_hash(library)
                    if key in current:
                        if sha != current[key]:
                            raise BuildError(f"unexpected output change during build: {key}")
                        continue
                    extra = {"runtime_object_schema": 1} if key == runtime_key else {}
                    records[record_path(self.build_dir, key)] = {
                        **final[key], **extra, "library_sha256": sha}
                try:
                    for path, record in records.items():
                        write_record(path, record)
                    write_record(shared_path, {"hash": final_shared.digest})
                except BaseException:
                    for path in receipts:
                        path.unlink(missing_ok=True)
                    raise
                return [key for key in dirty if key != runtime_key]
        except (BuildStateError, OSError) as exc:
            raise BuildError(str(exc)) from exc

    def build_component(self, component_id: str, expected_hash: str | None = None) -> Path:
        info = self.registry.get(component_id)
        if info is None:
            raise BuildError(f"component not in registry: {component_id}")
        if info.package_type != "source":
            return self._build_component(component_id)
        self._build_batch([component_id], expected_hashes={component_id: expected_hash})
        library = self.find_library(component_id)
        if library is None:
            raise BuildError(f"library not found after building {component_id}")
        return library

    def build_runtime_target(self, target: str, output: Path, before_build=None) -> Path:
        self.build_components([], runtime_target=(target, output), before_build=before_build)
        return output

    def _build_component(self, component_id: str) -> Path:
        info = self.registry.get(component_id)
        if info is None:
            raise BuildError(f"component not in registry: {component_id}")
        if (info.package_type == "source" and "interfaces" in info.manifest
                and not info.manifest.get("execution", {}).get("none")):
            from orpheus_core.component_codegen import check_generated
            from orpheus_core.component_definition import ComponentDefinitionError
            try:
                check_generated(info.manifest_path)
            except ComponentDefinitionError as exc:
                raise BuildError(f"组件生成物不可用：{info.id}：{exc}") from exc
        if info.package_type == "binary":
            from orpheus_core.resolve import ResolutionError, select_binary

            try:
                return select_binary(info, "win", "dynamic")
            except ResolutionError as exc:
                raise BuildError(str(exc)) from exc

        target = self._cmake_target_name(component_id)
        args = ["cmake", "--build", str(self.build_dir), "--target", target]
        result = self._run_cmake(args)
        if result.returncode != 0:
            raise BuildError(f"build failed for {component_id}:\n{result.stderr}\n{result.stdout}")

        lib_path = self._library_path(component_id)
        if lib_path is None:
            raise BuildError(f"library not found after building {component_id}")
        return lib_path
