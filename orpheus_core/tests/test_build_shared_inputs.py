"""Request-local shared fingerprints retain the original v1 receipt format."""
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from orpheus_core import build_state


def _write(root, name, data):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def _same_time_write(path, contents):
    stamp = path.stat()
    path.write_bytes(contents)
    os.utime(path, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))


def _fixture(root):
    build = root / "build"
    abi = _write(root, "orpheus_abi/include/abi.h", b"v1")
    generator = _write(root, "orpheus_core/orpheus_core/component_codegen.py", b"gen1")
    dependency = _write(root, "third_party/vendor.h", b"dep")
    cmake = _write(root, "CMakeLists.txt", b"cmake")
    compiler = _write(root, "tools/cc", b"compiler1")
    cache = _write(build, "CMakeCache.txt",
                   ("CMAKE_C_COMPILER:FILEPATH=" + compiler.as_posix()
                    + "\nCMAKE_C_FLAGS:STRING=-O2\nCMAKE_NUMBER_OF_MAKEFILES:INTERNAL=1\n"
                    + "ORPHEUS_EXTRA_COMPONENT_DIRS:STRING=ignore\n"
                    + "Other_SOURCE_DIR:STATIC=ignore\n").encode("utf8"))
    infos = []
    sources = []
    for name in ("a", "b"):
        package = root / "components" / name
        manifest = _write(package, "component.yaml", b"id: example\n")
        sources.append(_write(package, "user/algorithm.c", name.encode("utf8")))
        infos.append(SimpleNamespace(root_dir=package, manifest_path=manifest, manifest={}))
    return build, infos, sources, abi, generator, dependency, cmake, compiler, cache


def test_shared_snapshot_matches_original_receipt_hash(tmp_path):
    build, infos, sources, abi, generator, dependency, cmake, compiler, _ = _fixture(tmp_path)
    shared = build_state.shared_inputs(tmp_path, build)
    dependencies = {path.relative_to(tmp_path).as_posix(): build_state.file_hash(path)
                    for path in (abi, generator, dependency, cmake)}
    toolchain = {
        "CMAKE_C_COMPILER": compiler.as_posix(),
        "CMAKE_C_FLAGS": "-O2",
        "CMAKE_C_COMPILER_sha256": build_state.file_hash(compiler),
    }
    # Explicitly reconstruct the pre-refactor v1 representation. Existing
    # receipts must remain current; no gratuitous one-time rebuild.
    common = build_state.digest({"files": dependencies, "toolchain": toolchain})
    assert shared.digest == common
    for info, source in zip(infos, sources):
        expected = {
            "version": 1,
            "manifest": str(info.manifest_path.resolve()),
            "files": {"component.yaml": build_state.file_hash(info.manifest_path),
                      "user/algorithm.c": build_state.file_hash(source)},
            "shared": common,
            "dependencies": dependencies,
        }
        actual = build_state.inputs(info, tmp_path, build, shared)
        assert actual == {**expected, "hash": build_state.digest(expected)}
        assert actual == build_state.inputs(info, tmp_path, build)
        actual["dependencies"].clear()
        assert dict(shared.dependencies) == dependencies
    with pytest.raises(TypeError):
        shared.dependencies["new"] = "tampered"
    with pytest.raises(build_state.BuildStateError):
        build_state.inputs(infos[0], tmp_path, build / "other", shared)


def test_shared_files_only_hashed_once_but_component_source_always_reread(tmp_path, monkeypatch):
    build, infos, sources, abi, generator, dependency, cmake, compiler, _ = _fixture(tmp_path)
    original = build_state.file_hash
    calls = []
    def counted(path):
        calls.append(Path(path).resolve())
        return original(path)
    monkeypatch.setattr(build_state, "file_hash", counted)
    shared = build_state.shared_inputs(tmp_path, build)
    first = build_state.inputs(infos[0], tmp_path, build, shared)
    build_state.inputs(infos[1], tmp_path, build, shared)
    _same_time_write(sources[0], b"x")
    second = build_state.inputs(infos[0], tmp_path, build, shared)
    assert first["hash"] != second["hash"] and first["shared"] == second["shared"]
    for path in (abi, generator, dependency, cmake, compiler):
        assert calls.count(path.resolve()) == 1
    assert calls.count(sources[0].resolve()) == 2
    assert calls.count(sources[1].resolve()) == 1


@pytest.mark.parametrize("file_index", [3, 4, 5, 6, 7, 8], ids=[
    "abi", "generator", "dependency", "cmake", "compiler", "cache",
])
def test_fresh_snapshot_detects_shared_content_change_even_same_mtime(tmp_path, file_index):
    fixture = _fixture(tmp_path)
    build, infos = fixture[:2]
    before = build_state.shared_inputs(tmp_path, build)
    first = build_state.inputs(infos[0], tmp_path, build, before)
    path = fixture[file_index]
    _same_time_write(path, path.read_bytes() + b"\nCHANGED:STRING=1\n")
    after = build_state.shared_inputs(tmp_path, build)
    second = build_state.inputs(infos[0], tmp_path, build, after)
    assert before.digest != after.digest
    assert first["hash"] != second["hash"]
    # An intentionally frozen snapshot cannot detect mutations by itself.
    # The builder must compare a new snapshot after configure/build.
    assert first == build_state.inputs(infos[0], tmp_path, build, before)
