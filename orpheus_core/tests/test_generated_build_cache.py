"""The editor always executes the Ninja build, but can reuse valid config."""
import os
from pathlib import Path
from subprocess import CompletedProcess

import pytest

from orpheus_core.builder import BuildError
from orpheus_core.generated_build import build_generated_project
from orpheus_core.generated_output import GeneratedChanges


@pytest.fixture
def generated(tmp_path):
    root = tmp_path / "root"
    gen = root / "example/generated"
    gen.mkdir(parents=True)
    (gen / "CMakeLists.txt").write_text("project(test C)\n", encoding="utf8")
    source = gen / "main.c"
    source.write_text("int main(void){return 0;}\n", encoding="utf8")
    compiler = root / "compiler"
    compiler.write_bytes(b"compiler-v1")
    (root / "build").mkdir()
    (root / "build/CMakeCache.txt").write_text(f"CMAKE_C_COMPILER:FILEPATH={compiler}\n", encoding="utf8")
    build = gen / "build"
    expected = build / "app.exe"
    calls = []
    def cmake(args, **kwargs):
        calls.append(args)
        if args[1] == "-S":
            build.mkdir(exist_ok=True)
            (build / "CMakeCache.txt").write_text(
                f"CMAKE_HOME_DIRECTORY:INTERNAL={gen}\nCMAKE_GENERATOR:INTERNAL=Ninja\n"
                f"CMAKE_C_COMPILER:FILEPATH={compiler}\n", encoding="utf8")
            (build / "build.ninja").write_text("# fixture", encoding="utf8")
        else:
            expected.write_bytes(b"binary")
        return CompletedProcess(args, 0, "", "")
    def run(changes=None, runner=cmake):
        return build_generated_project(root, gen, changes=changes or GeneratedChanges([], []),
                                       expected=expected, cwd=gen.parent, run_cmake=runner)
    return run, calls, source, compiler, expected, build


def test_identical_build_reuses_config_but_runs_ninja(generated):
    run, calls, source, compiler, expected, build = generated
    run(GeneratedChanges(["CMakeLists.txt", "main.c"], []))
    assert [a[1] for a in calls] == ["-S", "--build"]
    assert (build / ".orpheus_generated_build.json").is_file()
    calls.clear()
    run()
    assert [a[1] for a in calls] == ["--build"]
    assert "--clean-first" not in calls[0]


@pytest.mark.parametrize("change", ["compiler", "artifact", "unmanaged_source"])
def test_content_change_with_preserved_mtime_forces_rebuild(generated, change):
    run, calls, source, compiler, expected, build = generated
    run(GeneratedChanges(["CMakeLists.txt", "main.c"], []))
    modified = {"compiler": compiler, "artifact": expected, "unmanaged_source": source}[change]
    stamp = modified.stat()
    modified.write_bytes(b"changed same timestamp")
    os.utime(modified, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
    calls.clear()
    run()
    assert [a[1] for a in calls] == ["--build"]
    assert "--clean-first" in calls[0]


def test_managed_changes_allow_ninja_incremental_and_cmake_changes_configure(generated):
    run, calls, source, compiler, expected, build = generated
    run(GeneratedChanges(["CMakeLists.txt", "main.c"], []))
    source.write_text("int main(void){return 1;}\n", encoding="utf8")
    calls.clear()
    run(GeneratedChanges(["main.c"], []))
    assert [a[1] for a in calls] == ["--build"] and "--clean-first" not in calls[0]
    calls.clear()
    run(GeneratedChanges(["CMakeLists.txt"], []))
    assert [a[1] for a in calls] == ["-S", "--build"]


def test_failed_or_changed_during_build_does_not_publish_receipt(generated):
    run, calls, source, compiler, expected, build = generated
    run(GeneratedChanges(["CMakeLists.txt", "main.c"], []))
    receipt = build / ".orpheus_generated_build.json"
    def fail(args, **kwargs):
        return CompletedProcess(args, 1, "", "failure")
    with pytest.raises(BuildError, match="failure"):
        run(runner=fail)
    assert not receipt.exists()
    run()
    def mutate(args, **kwargs):
        source.write_text("changed during build", encoding="utf8")
        return CompletedProcess(args, 0, "", "")
    with pytest.raises(BuildError, match="构建期间发生变化"):
        run(runner=mutate)
    assert not receipt.exists()
