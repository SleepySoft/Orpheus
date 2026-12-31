import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest
import yaml
from fastapi.testclient import TestClient

from orpheus_core.builder import ComponentBuilder, configured_c_compiler
from orpheus_core.component_codegen import generate_component
from orpheus_core.registry import Registry
from orpheus_core.server.app import create_app

ROOT = Path(__file__).resolve().parents[2]
CID = "orpheus.builtin.gain"


@pytest.fixture()
def api(tmp_path):
    package = tmp_path / "components/gain"
    shutil.copytree(ROOT / "components/orpheus/builtin/gain", package)
    app = create_app(tmp_path)
    with TestClient(app) as client:
        token = client.post('/api/editor/acquire', json={}).json()['token']
        yield client, package, {"X-Orpheus-Edit-Token": token}


def test_status_generation_and_stale_hash(api):
    client, package, headers = api
    url = f"/api/components/{CID}/lifecycle"
    state = client.get(url).json()
    assert state["generation"]["current"] and not state["build"]["current"]
    algorithm = (package / "user/algorithm.c").read_bytes()
    raw = (package / "component.yaml").read_text(encoding="utf-8")
    (package / "component.yaml").write_text(raw + "\n# changed\n", encoding="utf-8", newline="\n")
    refused = client.post(url + "/generate", json={"expected_hash": state["hash"]}, headers=headers)
    assert refused.status_code == 409
    state = client.get(url).json()
    assert not state["generation"]["current"] and not state["can_build"]
    assert client.post(url + "/generate", json={"expected_hash": state["hash"]}).status_code == 409
    result = client.post(url + "/generate", json={"expected_hash": state["hash"]}, headers=headers)
    assert result.status_code == 200, result.text
    assert result.json()["status"]["generation"]["current"]
    assert (package / "user/algorithm.c").read_bytes() == algorithm


def test_invalid_definition_is_reported_without_writing(api):
    client, package, headers = api
    (package / "component.yaml").write_bytes(b"interfaces: [")
    url = f"/api/components/{CID}/lifecycle"
    state = client.get(url).json()
    assert not state["validation"]["ok"] and not state["can_generate"] and not state["can_build"]
    response = client.post(url + "/validate", json={"expected_hash": state["hash"]}, headers=headers)
    assert response.status_code == 400
    assert (package / "component.yaml").read_bytes() == b"interfaces: ["


def test_build_endpoint_requires_current_generation_and_reports_build_errors(api, monkeypatch):
    client, _, headers = api
    url = f"/api/components/{CID}/lifecycle"
    def fail(_):
        from orpheus_core.builder import BuildError
        raise BuildError("模拟编译诊断")
    monkeypatch.setattr(ComponentBuilder, "configure_imported_components", fail)
    state = client.get(url).json()
    response = client.post(url + "/build", json={"expected_hash": state["hash"]}, headers=headers)
    assert response.status_code == 400 and "模拟编译诊断" in response.json()["detail"]
    assert not client.get(url).json()["build"]["current"]


def test_project_cache_detects_same_size_same_mtime_manifest_edit(api):
    client, package, _ = api
    project = package.parents[1] / "workspace/hash_project"
    project.mkdir(parents=True)
    (project / "project.yaml").write_text(yaml.safe_dump({"version": "0.1.0",
        "graph": {"nodes": [{"id": "gain", "component": CID}], "connections": []}}), encoding="utf-8", newline="\n")
    url = "/api/projects/hash_project"
    before = client.get(url)
    manifest = package / "component.yaml"
    stamp = manifest.stat()
    content = manifest.read_bytes()
    manifest.write_bytes(content.replace("name: 增益".encode(), "name: 放大".encode(), 1))
    assert manifest.stat().st_size == stamp.st_size
    os.utime(manifest, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
    catalog = client.get(url + "/components")
    assert catalog.status_code == 200, catalog.text
    assert next(item for item in catalog.json() if item["id"] == CID)["name"] == "放大"
    assert client.get(url).headers["etag"] != before.headers["etag"]


def test_real_private_build_recompiles_same_timestamp_source(tmp_path):
    package = tmp_path / "private"
    package.mkdir()
    manifest = package / "component.yaml"
    manifest.write_text(yaml.safe_dump({"id": "test.lifecycle.private", "name": "哈希构建验证",
        "version": "0.1.0", "interfaces": {"input": {"type": "audio", "direction": "input", "channels": 1, "process": True},
        "output": {"type": "audio", "direction": "output", "channels": 1}}}, allow_unicode=True), encoding="utf-8", newline="\n")
    generate_component(manifest)
    source = package / "user/algorithm.c"
    source.write_bytes(source.read_bytes() + b'\n#ifdef _WIN32\n__declspec(dllexport)\n#endif\nint hash_build_marker(void) {\n#ifndef HASH_BUILD_VALUE\n#define HASH_BUILD_VALUE 1\n#endif\nreturn HASH_BUILD_VALUE; }\n')
    registry = Registry(); registry.add_manifest(manifest)
    builder = ComponentBuilder(ROOT, tmp_path / "native", registry)
    compiler = configured_c_compiler(ROOT / "build")
    args = [f"-DORPHEUS_EXTRA_COMPONENT_DIRS={package}"]
    if compiler:
        args.append(f"-DCMAKE_C_COMPILER={compiler}")
    builder.configure(args)
    library = builder.build_component("test.lifecycle.private")
    def marker():
        # 子进程退出即释放 Windows DLL，随后允许重新链接。
        code = "import ctypes,sys;print(ctypes.CDLL(sys.argv[1]).hash_build_marker())"
        return subprocess.check_output([sys.executable, "-c", code, str(library)], encoding="utf-8").strip()
    assert marker() == "1"
    stamp = source.stat()
    source.write_bytes(source.read_bytes().replace(b"HASH_BUILD_VALUE 1", b"HASH_BUILD_VALUE 2"))
    os.utime(source, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
    assert not builder.component_build_state("test.lifecycle.private")["current"]
    builder.build_component("test.lifecycle.private")
    assert marker() == "2"
    cmake = package / "CMakeLists.txt"
    cmake_stamp = cmake.stat()
    cmake.write_bytes(cmake.read_bytes() + b"\ntarget_compile_definitions(test_lifecycle_private PRIVATE HASH_BUILD_VALUE=3)\n")
    os.utime(cmake, ns=(cmake_stamp.st_atime_ns, cmake_stamp.st_mtime_ns))
    builder.build_component("test.lifecycle.private")
    assert marker() == "3"
    assert builder.component_build_state("test.lifecycle.private")["current"]



def test_live_session_blocks_relinking_before_configure(api, monkeypatch):
    from orpheus_core.server.session_manager import RuntimeSessionManager
    client, _, headers = api
    monkeypatch.setattr(RuntimeSessionManager, "running_names", lambda self: ["live_project"])
    url = f"/api/components/{CID}/lifecycle"
    state = client.get(url).json()
    response = client.post(url + "/build", json={"expected_hash": state["hash"]}, headers=headers)
    assert response.status_code == 409 and "live_project" in response.json()["detail"]


def test_remote_and_generated_sessions_do_not_block_component_builds():
    from types import SimpleNamespace
    from orpheus_core.server.session_manager import RuntimeSessionManager
    manager = RuntimeSessionManager()
    manager.adopt("remote", SimpleNamespace(running=True))
    manager.adopt("generated", SimpleNamespace(running=True, uses_local_component_build=False))
    manager.adopt("dynamic", SimpleNamespace(running=True, uses_local_component_build=True))
    assert manager.running_names() == ["dynamic"]


def test_batch_rechecks_earlier_components_after_later_builds(api, monkeypatch):
    client, package, headers = api
    for name in ("signal_gen", "wav_out"):
        shutil.copytree(ROOT / "components/orpheus/builtin" / name, package.parent / name)
    assert client.post("/api/components/rescan", headers=headers).status_code == 200
    project = package.parents[1] / "workspace/batch"
    project.mkdir(parents=True)
    document = {"version": "0.1.0", "sample_rate": 48000, "block_size": 128, "graph": {
        "nodes": [{"id": "signal", "component": "orpheus.builtin.signal_gen", "params": {"channels": 1}},
                  {"id": "gain", "component": CID, "params": {"channels": 1}},
                  {"id": "wav", "component": "orpheus.builtin.wav_out", "params": {"channels": 1, "file_path": "test.wav"}}],
        "connections": [{"from": "signal:out", "to": "gain:in"}, {"from": "gain:out", "to": "wav:in"}]}}
    (project / "project.yaml").write_text(yaml.safe_dump(document), encoding="utf-8", newline="\n")
    changed, calls = [], []
    def fake_cmake(builder, args):
        assert args[1] == "--build"
        targets = args[args.index("--target") + 1:]
        calls.append(targets)
        for target in targets:
            library = builder.build_dir / "components" / (target + ".dll")
            library.parent.mkdir(parents=True, exist_ok=True)
            library.write_bytes(target.encode())
        if not changed:
            source = package / "user/algorithm.c"
            stamp = source.stat()
            source.write_bytes(source.read_bytes() + b"\n/* late edit */\n")
            os.utime(source, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
            changed.append(True)
        return subprocess.CompletedProcess(args, 0, "", "")
    monkeypatch.setattr(ComponentBuilder, "configure_imported_components", lambda self: None)
    monkeypatch.setattr(ComponentBuilder, "_run_cmake", fake_cmake)
    first = client.post("/api/projects/batch/build-components", headers=headers)
    # 构建期间 late edit 必须拒绝；声明级变化与组件仍脏分别报各自诊断。
    assert first.status_code == 400 and any(
        text in first.json()["detail"] for text in ("构建期间输入发生变化", "构建期间发生变化", "仍无最新构建产物")), first.text
    second = client.post("/api/projects/batch/build-components", headers=headers)
    assert second.status_code == 200, second.text
    # Failed transactions publish no target receipts, so retry the entire
    # batch rather than accepting any artifact from the rejected invocation.
    assert set(second.json()["built"]) == {CID, "orpheus.builtin.signal_gen", "orpheus.builtin.wav_out"}
    assert client.post("/api/projects/batch/build-components", headers=headers).json()["count"] == 0
    assert len(calls) == 2 and all(len(targets) == 3 for targets in calls)
