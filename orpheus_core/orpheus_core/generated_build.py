"""Content-verified incremental builds of the generated standalone C project.

Do not replace Ninja's dependency checking: even a verified receipt runs
`cmake --build`. Only repeat configure when CMake inputs/selection require it.
"""
from pathlib import Path
from types import SimpleNamespace
import os

from orpheus_core.builder import BuildError, run_cmake_with_msvc_env
from orpheus_core.build_state import inputs, file_hash, read_record, write_record


def _cache(path):
    values = {}
    if path.is_file():
        for line in path.read_text(encoding="utf8", errors="replace").splitlines():
            if not line.startswith(("#", "//")) and ":" in line and "=" in line:
                left, value = line.split("=", 1)
                values[left.split(":", 1)[0]] = value
    return values


def _same_path(a, b):
    return bool(a and b and os.path.normcase(str(Path(a).resolve())) == os.path.normcase(str(Path(b).resolve())))


def build_generated_project(root, gen_dir, *, changes, expected, cwd, on_progress=None,
                            run_cmake=run_cmake_with_msvc_env):
    root, gen_dir = Path(root), Path(gen_dir)
    build_dir = gen_dir / "build"
    cache_path = build_dir / "CMakeCache.txt"
    receipt = build_dir / ".orpheus_generated_build.json"
    old = read_record(receipt)
    if not isinstance(old.get("files"), dict) or not isinstance(old.get("artifact"), str):
        old = {}
    expected = Path(expected)
    if not expected.resolve().is_relative_to(build_dir.resolve()):
        raise BuildError("generated executable must be within its own build directory")
    compiler = _cache(root / "build" / "CMakeCache.txt").get("CMAKE_C_COMPILER")
    configured = _cache(cache_path)
    valid_config = ((build_dir / "build.ninja").is_file()
                    and configured.get("CMAKE_GENERATOR") == "Ninja"
                    and _same_path(configured.get("CMAKE_HOME_DIRECTORY"), gen_dir)
                    and (not compiler or _same_path(configured.get("CMAKE_C_COMPILER"), compiler)))
    info = SimpleNamespace(root_dir=gen_dir, manifest_path=gen_dir / "CMakeLists.txt")
    before = inputs(info, root, build_dir)
    def report(message):
        if on_progress:
            on_progress(message)
    def cmake(args):
        result = run_cmake(args, cwd=cwd, build_dir=root / "build")
        if result.returncode != 0:
            raise BuildError(f"generated CMake failed: {args[1]}\n{result.stderr or ''}\n{result.stdout or ''}")
        return result
    # Do not retain a success receipt when a build fails or is interrupted.
    receipt.unlink(missing_ok=True)
    if not valid_config or changes.cmake_changed:
        report("配置生成工程（cmake configure）…")
        args = ["cmake", "-S", str(gen_dir), "-B", str(build_dir), "-G", "Ninja"]
        if compiler:
            args.append(f"-DCMAKE_C_COMPILER={compiler}")
        cmake(args)
    current = inputs(info, root, build_dir)
    if current["files"] != before["files"] or current["dependencies"] != before["dependencies"]:
        raise BuildError("生成工程输入在配置期间发生变化，请重试")
    # A verified receipt supplements dependency timestamps. Changed managed
    # sources get fresh timestamps from the publisher; if a file was modified
    # outside publishing, or a toolchain/output hash changed, rebuild rather
    # than risk reusing stale objects even with preserved timestamps.
    differences = {name for name in set(old.get("files", {})) | set(current["files"])
                   if old.get("files", {}).get(name) != current["files"].get(name)}
    managed_changes = set(changes.changed) | set(changes.removed)
    clean = (bool(configured) and not old or
             bool(old) and (old.get("shared") != current["shared"]
                            or bool(differences - managed_changes)
                            or (expected.is_file() and old.get("artifact") != file_hash(expected))))
    report("增量构建生成工程（cmake --build）…")
    args = ["cmake", "--build", str(build_dir), "--parallel", str(min(8, max(1, os.cpu_count() or 1)))]
    if clean:
        args.append("--clean-first")
    result = cmake(args)
    final = inputs(info, root, build_dir)
    if final["hash"] != current["hash"]:
        raise BuildError("生成工程输入或工具链在构建期间发生变化，未记录成功，请重试")
    if expected.is_file():
        write_record(receipt, {**final, "artifact": file_hash(expected)})
    return result
