"""Batched dynamic build receipts are trustworthy at every failure boundary."""
import shutil
import subprocess
from pathlib import Path

import pytest

from orpheus_core.builder import ComponentBuilder, BuildError
from orpheus_core.build_state import record_path, read_record
from orpheus_core.registry import Registry

ROOT = Path(__file__).resolve().parents[2]
CIDS = ["orpheus.builtin.gain", "orpheus.builtin.delay"]


@pytest.fixture
def batch(tmp_path, monkeypatch):
    for cid in CIDS:
        name = cid.rsplit(".", 1)[1]
        shutil.copytree(ROOT / "components/orpheus/builtin" / name,
                        tmp_path / "components" / name)
    registry = Registry([tmp_path / "components"])
    registry.scan()
    builder = ComponentBuilder(tmp_path, tmp_path / "build", registry)
    runtime = tmp_path / "orpheus_runtime"
    runtime.mkdir()
    (runtime / "main.c").write_text("runtime", encoding="utf-8")
    output = builder.build_dir / "host.exe"
    calls = []
    configs = []

    def configure():
        configs.append(True)
        builder._configured_inputs = builder._configuration_signature()

    def run(args):
        calls.append(args)
        for target in args[args.index("--target") + 1:]:
            artifact = (output if target == "host" else
                        builder.build_dir / "components" / (target + ".dll"))
            artifact.parent.mkdir(parents=True, exist_ok=True)
            artifact.write_bytes(target.encode())
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(builder, "configure_imported_components", configure)
    monkeypatch.setattr(builder, "_run_cmake", run)
    return builder, output, calls, configs


def test_one_configure_one_build_and_current_noop(batch):
    builder, output, calls, configs = batch
    progress = []
    guard = []
    def run():
        return builder.build_components([*CIDS, CIDS[0]], runtime_target=("host", output),
                                        before_build=lambda: guard.append(True),
                                        on_progress=lambda *args: progress.append(args))
    assert run() == CIDS
    assert len(configs) == len(calls) == len(guard) == 1
    assert calls[0][calls[0].index("--target") + 1:] == [
        "orpheus_builtin_gain", "orpheus_builtin_delay", "host"]
    assert 1 <= int(calls[0][calls[0].index("--parallel") + 1]) <= 8
    assert all(builder.component_build_state(cid)["current"] for cid in CIDS)
    assert read_record(record_path(builder.build_dir, "@runtime:host"))["runtime_object_schema"] == 1
    assert progress
    assert run() == []
    assert len(configs) == len(calls) == len(guard) == 1


def test_only_stale_component_built(batch):
    builder, output, calls, _ = batch
    builder.build_components(CIDS, runtime_target=("host", output))
    builder.find_library(CIDS[0]).write_bytes(b"modified")
    assert builder.build_components(CIDS, runtime_target=("host", output)) == CIDS[:1]
    assert calls[-1][calls[-1].index("--target") + 1:] == ["orpheus_builtin_gain"]


def test_partial_failure_no_dirty_receipts(batch, monkeypatch):
    builder, output, _, _ = batch
    original = builder._run_cmake
    def partial(args):
        original(args)
        return subprocess.CompletedProcess(args, 1, "partial success", "target failed")
    monkeypatch.setattr(builder, "_run_cmake", partial)
    with pytest.raises(BuildError, match="target failed"):
        builder.build_components(CIDS, runtime_target=("host", output))
    assert not any(record_path(builder.build_dir, key).exists()
                   for key in [*CIDS, "@runtime:host"])


def test_changed_current_component_rejects_entire_dirty_batch(batch, monkeypatch):
    builder, output, _, _ = batch
    builder.build_components(CIDS, runtime_target=("host", output))
    builder.find_library(CIDS[0]).unlink()
    original = builder._run_cmake
    def changed(args):
        result = original(args)
        (builder.registry.get(CIDS[1]).root_dir / "late.h").write_bytes(b"changed")
        return result
    monkeypatch.setattr(builder, "_run_cmake", changed)
    with pytest.raises(BuildError):
        builder.build_components(CIDS, runtime_target=("host", output))
    assert not record_path(builder.build_dir, CIDS[0]).exists()
    assert not builder.component_build_state(CIDS[1])["current"]


def test_missing_output_never_publishes_partial_receipts(batch, monkeypatch):
    builder, output, _, _ = batch
    original = builder._run_cmake
    def missing(args):
        result = original(args)
        output.unlink()
        return result
    monkeypatch.setattr(builder, "_run_cmake", missing)
    with pytest.raises(BuildError, match="library not found"):
        builder.build_components(CIDS, runtime_target=("host", output))
    assert not any(record_path(builder.build_dir, key).exists()
                   for key in [*CIDS, "@runtime:host"])


def test_configure_input_change_rejects_before_compilation(batch, monkeypatch):
    builder, output, calls, _ = batch
    original = builder.configure_imported_components
    def changed():
        original()
        (builder.registry.get(CIDS[0]).root_dir / "late.h").write_bytes(b"changed")
    monkeypatch.setattr(builder, "configure_imported_components", changed)
    with pytest.raises(BuildError):
        builder.build_components(CIDS, runtime_target=("host", output))
    assert not calls


def test_failed_rebuild_clears_old_receipt_for_unchanged_artifact(batch, monkeypatch):
    builder, output, _, _ = batch
    builder.build_components(CIDS, runtime_target=("host", output))
    source = builder.registry.get(CIDS[0]).root_dir / "late.h"
    source.write_bytes(b"changed")
    def failed(args):
        return subprocess.CompletedProcess(args, 1, "", "failed")
    monkeypatch.setattr(builder, "_run_cmake", failed)
    with pytest.raises(BuildError):
        builder.build_components(CIDS, runtime_target=("host", output))
    source.unlink()
    # Even if the inputs are restored, the failed target's old receipt
    # cannot be reused. Unrelated current targets remain valid.
    assert not builder.component_build_state(CIDS[0])["current"]
    assert builder.component_build_state(CIDS[1])["current"]

@pytest.mark.parametrize("changed_input", ["shared", "component", "artifact"])
def test_hot_hit_rechecks_shared_sources_and_outputs(batch, monkeypatch, changed_input):
    builder, output, calls, _ = batch
    builder.build_components(CIDS, runtime_target=("host", output))
    import orpheus_core.builder as builder_module
    original = builder_module.file_hash
    library = builder.find_library(CIDS[0])
    changed = False
    def mutate(path):
        nonlocal changed
        value = original(path)
        if not changed and path == library:
            changed = True
            if changed_input == "shared":
                header = builder.project_root / "orpheus_abi" / "new.h"
                header.parent.mkdir()
                header.write_bytes(b"new ABI")
            elif changed_input == "component":
                (builder.registry.get(CIDS[0]).root_dir / "late.h").write_bytes(b"new source")
            else:
                library.write_bytes(b"overwritten")
        return value
    monkeypatch.setattr(builder_module, "file_hash", mutate)
    with pytest.raises(BuildError, match="changed during cache verification"):
        builder.build_components(CIDS, runtime_target=("host", output))
    assert changed and len(calls) == 1


def test_external_host_overwrite_requires_runtime_only_rebuild(batch):
    builder, output, calls, _ = batch
    builder.build_components(CIDS, runtime_target=("host", output))
    output.write_bytes(b"external host build")
    assert builder.build_components(CIDS, runtime_target=("host", output)) == []
    assert len(calls) == 2
    assert calls[-1][calls[-1].index("--target") + 1:] == ["host"]
