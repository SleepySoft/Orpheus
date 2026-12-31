"""Real code generation is content-incremental; Ninja keeps its own dependencies."""
from pathlib import Path
from hashlib import sha256
import json
import os
import shutil
import subprocess
import time

import pytest

from orpheus_core.builder import configured_c_compiler, run_cmake_with_msvc_env
from orpheus_core.generated_output import GeneratedChanges, generated_output
from orpheus_core.generator import CodeGenerator
from orpheus_core.model_export import export_model
from orpheus_core.model_ports import isolated_model
from orpheus_core.project import ProjectLoader
from orpheus_core.registry import Registry

ROOT = Path(__file__).resolve().parents[2]
EXAMPLE = ROOT / "examples/model_ports/project.yaml"


def _snapshot(folder):
    return {p.relative_to(folder).as_posix(): (sha256(p.read_bytes()).hexdigest(), p.stat().st_mtime_ns)
            for p in folder.rglob("*") if p.is_file() and
            p.relative_to(folder).parts[0] != "build"}


def test_generated_tree_preserves_identical_mtimes_and_safe_stale_cleanup(tmp_path):
    output = tmp_path / "generated"
    output.mkdir()
    (output / "build").mkdir()
    user_file = output / "user-notes.txt"
    user_file.write_text("user")
    user_build = output / "build/compiled.obj"
    user_build.write_bytes(b"object")
    original = {"CMakeLists.txt": b"cmake", "src/same.c": b"same",
                "src/stale.c": b"stale", "src/edited.c": b"old"}
    def publish(files):
        changes = GeneratedChanges()
        with generated_output(output, changes) as stage:
            for name, data in files.items():
                path = stage / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
                # The incoming artifact may carry a historical timestamp.
                os.utime(path, ns=(1_000_000_000, 1_000_000_000))
        return changes

    first = publish(original)
    assert set(first.changed) == set(original) and first.cmake_changed
    snapshot = _snapshot(output)
    assert publish(original) == GeneratedChanges()
    assert _snapshot(output) == snapshot

    edited = output / "src/edited.c"
    edited.write_bytes(b"user edited generated source")
    updated = publish({"CMakeLists.txt": b"cmake", "src/same.c": b"changed"})
    assert updated.changed == ["src/same.c"] and updated.removed == ["src/stale.c"]
    assert not updated.cmake_changed
    assert not (output / "src/stale.c").exists()
    assert edited.read_bytes() == b"user edited generated source"
    assert user_file.read_text() == "user" and user_build.read_bytes() == b"object"
    assert (output / "src/same.c").stat().st_mtime_ns > snapshot["src/same.c"][1]
    assert _snapshot(output)["CMakeLists.txt"] == snapshot["CMakeLists.txt"]

    # An inventory is not authorization to delete unrelated or outside paths.
    inventory = output / ".orpheus_generated_files.json"
    doc = json.loads(inventory.read_text(encoding="utf-8"))
    outside = tmp_path / "outside.txt"
    outside.write_bytes(b"outside")
    for name, file in (("build/compiled.obj", user_build), ("user-notes.txt", user_file),
                       ("../outside.txt", outside)):
        doc["files"][name] = sha256(file.read_bytes()).hexdigest()
    inventory.write_text(json.dumps(doc), encoding="utf-8")
    assert publish({"CMakeLists.txt": b"cmake", "src/same.c": b"changed"}) == GeneratedChanges()
    assert outside.read_bytes() == b"outside"
    assert user_file.read_text() == "user" and user_build.read_bytes() == b"object"

    # Failed rendering never publishes partial content.
    old = _snapshot(output)
    with pytest.raises(RuntimeError):
        with generated_output(output) as stage:
            (stage / "CMakeLists.txt").write_text("partial")
            raise RuntimeError("render failed")
    assert _snapshot(output) == old


def _project(tmp_path, *, copied_gain=False):
    registry = Registry([ROOT / "components"])
    registry.scan()
    copied = None
    if copied_gain:
        copied = tmp_path / "dependency/gain"
        shutil.copytree(ROOT / "components/orpheus/builtin/gain", copied)
        registry.add_manifest(copied / "component.yaml", replace=True)
    return ProjectLoader(registry).load(EXAMPLE), copied


def _cmake(args, directory):
    result = run_cmake_with_msvc_env([str(a) for a in args], cwd=directory,
                                     build_dir=ROOT / "build")
    assert result.returncode == 0, result.stdout + result.stderr
    return result.stdout + result.stderr


def test_static_generator_identical_tree_and_changed_config(tmp_path):
    project, _ = _project(tmp_path)
    output = tmp_path / "static"
    plan, _ = isolated_model(project, "demo.amp")
    generator = CodeGenerator(project.registry, ROOT)
    first = generator.generate(plan, output)
    assert first.cmake_changed
    before = _snapshot(output)
    assert generator.generate(plan, output) == GeneratedChanges()
    assert _snapshot(output) == before
    project.subcomponents[0].graph.nodes["gain"].params["gain_db"] = -6.0
    plan, _ = isolated_model(project, "demo.amp")
    changed = generator.generate(plan, output)
    assert "src/orpheus_graph.c" in changed.changed
    assert not changed.cmake_changed
    assert _snapshot(output)["src/orpheus_graph.c"][1] > before["src/orpheus_graph.c"][1]
    assert _snapshot(output)["CMakeLists.txt"] == before["CMakeLists.txt"]


def test_repeated_model_export_no_ninja_work_then_config_and_dependency_rebuild(tmp_path):
    project, copied = _project(tmp_path, copied_gain=True)
    output = tmp_path / "model"
    build = output / "build"
    start = time.perf_counter()
    export_model(project, "demo.amp", output, ROOT)
    generation_seconds = time.perf_counter() - start
    initial = _snapshot(output)
    configure = ["cmake", "-S", output, "-B", build, "-G", "Ninja"]
    compiler = configured_c_compiler(ROOT / "build")
    if compiler:
        configure.append("-DCMAKE_C_COMPILER=" + compiler)
    _cmake(configure, tmp_path)
    _cmake(["cmake", "--build", build], tmp_path)
    app = build / ("orpheus_generated_app.exe" if os.name == "nt" else "orpheus_generated_app")
    assert subprocess.run([str(app)], cwd=tmp_path).returncode == 0

    start = time.perf_counter()
    export_model(project, "demo.amp", output, ROOT)
    repeat_seconds = time.perf_counter() - start
    assert _snapshot(output) == initial
    graph = (output / "src/orpheus_graph.c").read_text(encoding="utf-8")
    assert graph.count("int orpheus_model_init(void)") == 1
    assert (output / "include/orpheus_model.h").is_file()
    build_before = app.stat().st_mtime_ns
    start = time.perf_counter()
    noop = _cmake(["cmake", "--build", build], tmp_path)
    noop_seconds = time.perf_counter() - start
    assert "no work to do" in noop.lower(), noop
    assert app.stat().st_mtime_ns == build_before

    project.subcomponents[0].graph.nodes["gain"].params["gain_db"] = -6.0
    export_model(project, "demo.amp", output, ROOT)
    assert _snapshot(output)["src/orpheus_graph.c"] != initial["src/orpheus_graph.c"]
    assert _snapshot(output)["CMakeLists.txt"] == initial["CMakeLists.txt"]
    rebuilt = _cmake(["cmake", "--build", build], tmp_path)
    assert "orpheus_graph.c" in rebuilt and "no work to do" not in rebuilt.lower()
    assert subprocess.run([str(app)], cwd=tmp_path).returncode == 0

    # Change only an input source, deliberately restore that source's old mtime.
    dependency = copied / "user/algorithm.c"
    old_stamp = dependency.stat()
    dependency.write_bytes(dependency.read_bytes() + b"\n/* incremental dependency regression */\n")
    os.utime(dependency, ns=(old_stamp.st_atime_ns, old_stamp.st_mtime_ns))
    previous = _snapshot(output)
    export_model(project, "demo.amp", output, ROOT)
    updated = _snapshot(output)
    key = "components/orpheus_builtin_gain/user/algorithm.c"
    assert updated[key][0] != previous[key][0] and updated[key][1] > previous[key][1]
    assert updated["CMakeLists.txt"] == previous["CMakeLists.txt"]
    rebuilt = _cmake(["cmake", "--build", build], tmp_path)
    assert "algorithm.c" in rebuilt and "no work to do" not in rebuilt.lower()
    assert subprocess.run([str(app)], cwd=tmp_path).returncode == 0
    print(f"first generation {generation_seconds:.3f}s, repeated {repeat_seconds:.3f}s, Ninja no-op {noop_seconds:.3f}s")
