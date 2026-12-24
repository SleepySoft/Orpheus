"""哈希构建不能依赖时间戳，也不能把失败或并发修改记为成功。"""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import threading

import pytest

from orpheus_core.builder import ComponentBuilder, BuildError
from orpheus_core.build_state import build_lock, BuildStateError, record_path, read_record, write_record
from orpheus_core.registry import Registry

ROOT = Path(__file__).resolve().parents[2]
CID = "orpheus.builtin.gain"


@pytest.fixture()
def fake_builder(tmp_path, monkeypatch):
    package = tmp_path / "components/gain"
    shutil.copytree(ROOT / "components/orpheus/builtin/gain", package)
    registry = Registry([tmp_path / "components"]); registry.scan()
    builder = ComponentBuilder(tmp_path, tmp_path / "build", registry)
    calls = []
    def run(args):
        calls.append(args)
        path = builder.build_dir / "components/orpheus_builtin_gain.dll"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes((package / "user/algorithm.c").read_bytes())
        return subprocess.CompletedProcess(args, 0, "ok", "")
    monkeypatch.setattr(builder, "_run_cmake", run)
    monkeypatch.setattr(builder, "configure_imported_components", lambda: None)
    return builder, package, calls


def test_build_records_content_and_skips_unchanged(fake_builder):
    builder, package, calls = fake_builder
    builder.build_component(CID)
    assert builder.component_build_state(CID)["current"]
    (package / "README.md").write_bytes(b"new docs")
    builder.build_component(CID)
    assert len(calls) == 1


def test_same_mtime_source_change_forces_object_recompile(fake_builder):
    builder, package, calls = fake_builder
    builder.build_component(CID)
    source = package / "user/algorithm.c"
    stamp = source.stat()
    source.write_bytes(source.read_bytes() + b"\n/* changed */\n")
    os.utime(source, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
    obj = builder.build_dir / "components/CMakeFiles/orpheus_builtin_gain.dir/user/algorithm.c.obj"
    obj.parent.mkdir(parents=True); obj.write_bytes(b"old object")
    assert not builder.component_build_state(CID)["current"]
    builder.build_component(CID)
    assert len(calls) == 2 and not obj.exists()
    assert builder.component_build_state(CID)["current"]


def test_modified_dll_is_not_trusted(fake_builder):
    builder, _, calls = fake_builder
    library = builder.build_component(CID)
    library.write_bytes(b"replaced")
    assert not builder.component_build_state(CID)["current"]
    builder.build_component(CID)
    assert len(calls) == 2


def test_prefixed_dll_wins_over_stale_unprefixed_artifact(fake_builder):
    builder, _, _ = fake_builder
    stale = builder.build_component(CID)
    assert builder.component_build_state(CID)["current"]
    actual = stale.with_name("lib" + stale.name)
    actual.write_bytes(b"the file that the runtime will load")
    assert builder.find_library(CID) == actual
    assert not builder.component_build_state(CID)["current"]


def test_abi_change_invalidates_dependency_objects(fake_builder):
    builder, _, _ = fake_builder
    builder.build_component(CID)
    header = builder.project_root / "orpheus_abi/include/abi.h"
    header.parent.mkdir(parents=True); header.write_bytes(b"new ABI")
    obj = builder.build_dir / "CMakeFiles/shared_abi.dir/abi.c.obj"
    obj.parent.mkdir(parents=True); obj.write_bytes(b"old ABI object")
    assert not builder.component_build_state(CID)["current"]
    builder.build_component(CID)
    assert not obj.exists()


def test_failed_build_does_not_publish_record(fake_builder, monkeypatch):
    builder, _, _ = fake_builder
    monkeypatch.setattr(builder, "_run_cmake", lambda args: subprocess.CompletedProcess(args, 1, "", "compile failed"))
    with pytest.raises(BuildError, match="compile failed"):
        builder.build_component(CID)
    assert not record_path(builder.build_dir, CID).exists()


def test_changes_during_build_are_rejected(fake_builder, monkeypatch):
    builder, package, _ = fake_builder
    original = builder._run_cmake
    def changing(args):
        result = original(args)
        (package / "user/algorithm.h").write_bytes(b"changed while building")
        return result
    monkeypatch.setattr(builder, "_run_cmake", changing)
    with pytest.raises(BuildError, match="构建期间输入发生变化"):
        builder.build_component(CID)
    assert not record_path(builder.build_dir, CID).exists()


def test_lock_is_reentrant_and_other_threads_are_refused(tmp_path):
    failures = []
    def enter():
        try:
            with build_lock(tmp_path):
                pass
        except BuildStateError:
            failures.append(True)
    with build_lock(tmp_path):
        with build_lock(tmp_path):
            worker = threading.Thread(target=enter); worker.start(); worker.join()
    assert failures == [True]
    with build_lock(tmp_path):
        pass


def test_os_lock_also_refuses_other_processes(tmp_path):
    code = '''from pathlib import Path
import sys
from orpheus_core.build_state import build_lock, BuildStateError
try:
    with build_lock(Path(sys.argv[1])):
        print("unexpected")
except BuildStateError:
    print("locked")
'''
    with build_lock(tmp_path):
        result = subprocess.check_output([sys.executable, "-c", code, str(tmp_path)], encoding="utf-8")
    assert result.strip() == "locked"


def test_toolchain_flags_are_part_of_fingerprint(fake_builder):
    builder, _, _ = fake_builder
    builder.build_component(CID)
    (builder.build_dir / "CMakeCache.txt").write_text("CMAKE_C_FLAGS:STRING=-DCHANGED=1\n", encoding="utf-8", newline="\n")
    assert not builder.component_build_state(CID)["current"]


def test_runtime_executable_uses_content_and_abi_records(fake_builder, monkeypatch):
    builder, _, _ = fake_builder
    runtime = builder.project_root / "orpheus_runtime"
    runtime.mkdir()
    source = runtime / "main.cpp"
    source.write_bytes(b"host v1")
    output = builder.build_dir / "orpheus_runtime.exe"
    builds = []
    def run(args):
        if "--build" in args:
            builds.append(True)
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_bytes(source.read_bytes())
        return subprocess.CompletedProcess(args, 0, "", "")
    monkeypatch.setattr(builder, "_run_cmake", run)
    builder.build_runtime_target("orpheus_runtime", output)
    builder.build_runtime_target("orpheus_runtime", output)
    assert len(builds) == 1
    stamp = source.stat()
    source.write_bytes(b"host v2")
    os.utime(source, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
    builder.build_runtime_target("orpheus_runtime", output)
    assert output.read_bytes() == b"host v2" and len(builds) == 2


def test_runtime_rebuild_invalidates_linked_objects_and_legacy_receipts(fake_builder, monkeypatch):
    builder, _, _ = fake_builder
    runtime = builder.project_root / "orpheus_runtime"
    runtime.mkdir()
    header = runtime / "plan.h"
    header.write_bytes(b"struct Node { int payload; };")
    target = "orpheus_debug_host"
    output = builder.build_dir / (target + ".exe")
    objects = [builder.build_dir / "CMakeFiles" / (name + ".dir") / "object.obj"
               for name in (target, "orpheus_runtime_lib", "orpheus_bridge_endpoint", "unrelated")]
    for obj in objects:
        obj.parent.mkdir(parents=True, exist_ok=True)
    builds = []

    def run(args):
        if "--build" in args:
            builds.append([obj.exists() for obj in objects])
            output.write_bytes(header.read_bytes())
            for obj in objects:
                obj.write_bytes(b"compiled")
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(builder, "_run_cmake", run)
    builder.build_runtime_target(target, output)
    receipt = record_path(builder.build_dir, "@runtime:" + target)
    legacy = read_record(receipt)
    del legacy["runtime_object_schema"]
    write_record(receipt, legacy)
    builder.build_runtime_target(target, output)
    assert builds[-1] == [False, False, False, True] and len(builds) == 2

    stamp = header.stat()
    header.write_bytes(b"struct Node { int payload, kind; };")
    os.utime(header, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
    builder.build_runtime_target(target, output)
    builder.build_runtime_target(target, output)
    assert builds[-1] == [False, False, False, True] and len(builds) == 3
    assert output.read_bytes() == header.read_bytes()
