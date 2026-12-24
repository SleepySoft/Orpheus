"""Build orchestrator: compile components into dynamic libraries."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

from orpheus_core.registry import ComponentInfo, Registry
from orpheus_core.build_state import (build_lock, inputs, file_hash, record_path, read_record,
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
        and "could not create temporary file whilst writing archive: Permission denied" in output
    )
    if result.returncode != 0 and transient_archive_lock:
        retry_args = [*args, "--", "-j1"]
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

    def component_build_state(self, component_id: str) -> dict:
        info = self.registry.get(component_id)
        if info is None:
            raise BuildError(f"component not in registry: {component_id}")
        snapshot = inputs(info, self.project_root, self.build_dir)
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

    def build_component(self, component_id: str, expected_hash: str | None = None) -> Path:
        try:
            with build_lock(self.build_dir):
                info = self.registry.get(component_id)
                if info is None:
                    raise BuildError(f"component not in registry: {component_id}")
                if info.package_type != "source":
                    return self._build_component(component_id)
                from orpheus_core.component_codegen import check_generated
                from orpheus_core.component_definition import ComponentDefinitionError
                if "interfaces" in info.manifest and not info.manifest.get("execution", {}).get("none"):
                    try:
                        check_generated(info.manifest_path)
                    except ComponentDefinitionError as exc:
                        raise BuildError(f"组件生成物不可用：{info.id}：{exc}") from exc
                state = self.component_build_state(component_id)
                if expected_hash is not None and state["hash"] != expected_hash:
                    raise BuildError("组件输入在操作开始后发生变化，请刷新后重试")
                if state["current"]:
                    return self.find_library(component_id)
                initial = state["snapshot"]
                if self._configured_inputs != self._configuration_signature():
                    self.configure_imported_components()
                before = self.component_build_state(component_id)["snapshot"]
                if initial["files"] != before["files"] or initial["dependencies"] != before["dependencies"]:
                    raise BuildError("配置期间输入发生变化，未开始编译；请刷新后重试")
                shared_path = self.build_dir / ".component_builds/shared.json"
                common_changed = read_record(shared_path).get("hash") != before["shared"]
                invalidate_objects(self.build_dir, self._cmake_target_name(component_id), common_changed)
                library = self._build_component(component_id)
                after = inputs(info, self.project_root, self.build_dir)
                if after["hash"] != before["hash"]:
                    raise BuildError("构建期间输入发生变化，未标记成功；请刷新后重新构建")
                write_record(record_path(self.build_dir, component_id),
                             {**after, "library_sha256": file_hash(library)})
                write_record(shared_path, {"hash": after["shared"]})
                return library
        except (BuildStateError, OSError) as exc:
            raise BuildError(str(exc)) from exc

    def build_runtime_target(self, target: str, output: Path, before_build=None) -> Path:
        """运行宿主也绑定 ABI／源码指纹，避免新组件配旧 Runtime。"""
        from types import SimpleNamespace
        info = SimpleNamespace(root_dir=self.project_root / "orpheus_runtime",
                               manifest_path=self.project_root / "orpheus_runtime/CMakeLists.txt")
        try:
            with build_lock(self.build_dir):
                before = inputs(info, self.project_root, self.build_dir)
                path = record_path(self.build_dir, "@runtime:" + target)
                record = read_record(path)
                # Legacy receipts may have linked objects using different layouts of the same header.
                if (record.get("runtime_object_schema") == 1 and output.is_file()
                        and record.get("hash") == before["hash"]
                        and record.get("library_sha256") == file_hash(output)):
                    return output
                if before_build:
                    before_build()
                if self._configured_inputs != self._configuration_signature():
                    self.configure()
                configured = inputs(info, self.project_root, self.build_dir)
                if before["files"] != configured["files"] or before["dependencies"] != configured["dependencies"]:
                    raise BuildError("配置期间宿主输入发生变化，请重新构建")
                shared_path = self.build_dir / ".component_builds/shared.json"
                # The executable embeds these libraries. Rebuild their objects too, even
                # when Ninja missed a header dependency or a timestamp was preserved.
                invalidate_objects(self.build_dir, (target, "orpheus_runtime_lib", "orpheus_bridge_endpoint"),
                                   read_record(shared_path).get("hash") != configured["shared"])
                result = self._run_cmake(["cmake", "--build", str(self.build_dir), "--target", target])
                if result.returncode != 0 or not output.is_file():
                    raise BuildError(f"宿主构建失败：{target}\n{result.stdout}\n{result.stderr}")
                after = inputs(info, self.project_root, self.build_dir)
                if after["hash"] != configured["hash"]:
                    raise BuildError("宿主构建期间输入发生变化，未标记成功")
                write_record(path, {**after, "runtime_object_schema": 1, "library_sha256": file_hash(output)})
                write_record(shared_path, {"hash": after["shared"]})
                return output
        except (BuildStateError, OSError) as exc:
            raise BuildError(str(exc)) from exc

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
