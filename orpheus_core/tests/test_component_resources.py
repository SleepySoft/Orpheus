"""资源浏览必须保持实际组件归属，且不能变成任意文件读取接口。"""
import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
import yaml
from fastapi.testclient import TestClient

from orpheus_core.server.app import create_app
from orpheus_core.server.component_resources import MAX_BYTES, read_resource, resource_files

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture()
def resources(tmp_path):
    package = tmp_path / "components/orpheus/builtin/gain"
    shutil.copytree(ROOT / "components/orpheus/builtin/gain", package)
    (package / ".env").write_text("secret", encoding="utf-8")
    (package / "cache.dll").write_bytes(b"binary")
    (package / "build").mkdir()
    (package / "build/private.c").write_text("excluded", encoding="utf-8")
    with TestClient(create_app(tmp_path)) as client:
        yield client, package, tmp_path


def test_library_resource_content_is_original(resources):
    client, package, _ = resources
    response = client.get("/api/components/orpheus.builtin.gain/resources")
    assert response.status_code == 200
    data = response.json()
    by_path = {item["path"]: item for item in data["files"]}
    assert by_path["component.yaml"]["group"] == "声明"
    assert by_path["user/algorithm.c"]["language"] == "c"
    assert by_path["generated/component_shell.c"]["group"] == "生成代码"
    assert ".env" not in by_path and "cache.dll" not in by_path and "build/private.c" not in by_path
    file = client.get("/api/components/orpheus.builtin.gain/resources", params={"file": "component.yaml"})
    assert file.json()["content"] == (package / "component.yaml").read_bytes().decode("utf-8")


@pytest.mark.parametrize("path", ["../component.yaml", "user/../../secret.txt", "C:/Windows/win.ini",
                                  ".env", "cache.dll", "user\\algorithm.c", "/component.yaml"])
def test_resource_path_is_allowlisted(resources, path):
    client, _, _ = resources
    assert client.get("/api/components/orpheus.builtin.gain/resources", params={"file": path}).status_code == 404


def test_large_and_binary_text_are_not_read(resources):
    client, package, _ = resources
    (package / "huge.c").write_bytes(b"x" * (MAX_BYTES + 1))
    (package / "binary.c").write_bytes(b"\0binary")
    base = "/api/components/orpheus.builtin.gain/resources"
    assert client.get(base, params={"file": "huge.c"}).status_code == 413
    assert client.get(base, params={"file": "binary.c"}).status_code == 422
    assert client.get("/api/components/not-found/resources").status_code == 404


def test_project_resources_use_imported_private_package(resources):
    client, package, root = resources
    project = root / "workspace/team/demo"
    private = project / "components/private_gain"
    shutil.copytree(package, private)
    manifest = yaml.safe_load((private / "component.yaml").read_text(encoding="utf-8"))
    manifest["id"] = "demo.private_gain"
    (private / "component.yaml").write_text(yaml.safe_dump(manifest, allow_unicode=True), encoding="utf-8")
    (private / "user/algorithm.c").write_text("/* 工程专用源码 */\n", encoding="utf-8", newline="\n")
    (project / "project.yaml").write_text(yaml.safe_dump({"version": "0.1.0", "imports": ["components/private_gain/component.yaml"],
        "graph": {"nodes": [], "connections": []}}), encoding="utf-8")
    base = "/api/projects/team:demo/components/demo.private_gain/resources"
    assert client.get(base).json()["origin"] == "工程组件"
    assert client.get(base, params={"file": "user/algorithm.c"}).json()["content"] == "/* 工程专用源码 */\n"
    assert client.get("/api/components/demo.private_gain/resources").status_code == 404


def test_flat_composite_does_not_expose_sibling_files(tmp_path):
    manifest = tmp_path / "mine.component.yaml"
    manifest.write_text("id: mine\n", encoding="utf-8")
    (tmp_path / "other.component.yaml").write_text("private: true\n", encoding="utf-8")
    info = SimpleNamespace(root_dir=tmp_path, manifest_path=manifest)
    assert [item["path"] for item in resource_files(info)] == ["mine.component.yaml"]


def test_resource_symlink_cannot_escape_package(resources):
    client, package, root = resources
    outside = root / "outside.c"
    outside.write_text("secret", encoding="utf-8")
    try:
        (package / "link.c").symlink_to(outside)
    except OSError:
        pytest.skip("当前 Windows 账号不能创建符号链接")
    assert client.get("/api/components/orpheus.builtin.gain/resources", params={"file": "link.c"}).status_code == 404


def test_flat_composite_exposes_only_manifest_layout_and_exact_readme(tmp_path):
    manifest = tmp_path / "mine.component.yaml"
    layout = tmp_path / "mine.layout.yaml"
    readme = tmp_path / "README.md"
    content = "# Group algorithm\n"
    for path in (manifest, layout, readme, tmp_path / "other.c", tmp_path / "notes.md",
                 tmp_path / "other.component.yaml", tmp_path / "README.txt"):
        path.write_text(content if path == readme else "id: mine\n", encoding="utf-8")
    nested = tmp_path / "nested"
    nested.mkdir()
    (nested / "README.md").write_text(content, encoding="utf-8")
    info = SimpleNamespace(root_dir=tmp_path, manifest_path=manifest, layout_path=layout)
    assert [item["path"] for item in resource_files(info)] == [
        "README.md", "mine.component.yaml", "mine.layout.yaml",
    ]
    result = read_resource(info, "README.md")
    assert result["language"] == "markdown"
    assert result["content"] == readme.read_bytes().decode("utf-8")
    for path in ("other.c", "notes.md", "other.component.yaml", "README.txt",
                 "nested/README.md", "../README.md", "readme.md"):
        with pytest.raises(HTTPException) as error:
            read_resource(info, path)
        assert error.value.status_code == 404


def test_flat_composite_readme_symlink_is_not_listed(tmp_path):
    root = tmp_path / "definitions"
    root.mkdir()
    manifest = root / "mine.component.yaml"
    manifest.write_text("id: mine\n", encoding="utf-8")
    outside = tmp_path / "README.md"
    outside.write_text("Private\n", encoding="utf-8")
    try:
        (root / "README.md").symlink_to(outside)
    except OSError:
        pytest.skip("Windows account cannot create symbolic links")
    info = SimpleNamespace(root_dir=root, manifest_path=manifest)
    assert [item["path"] for item in resource_files(info)] == [manifest.name]
    with pytest.raises(HTTPException) as error:
        read_resource(info, "README.md")
    assert error.value.status_code == 404
