from types import SimpleNamespace

import pytest

from orpheus_core.server import local_release_adapter as compat


def test_missing_optional_adapter_preserves_project(monkeypatch):
    def absent(name):
        raise ModuleNotFoundError(name=name)

    monkeypatch.setattr(compat, "import_module", absent)
    assert compat._load_adapter() is None
    monkeypatch.setattr(compat, "_adapter", None)
    project = object()
    path = ("main", "branch", "leaf")
    assert compat.inline_project(project, None) is project
    assert compat.source_path(path) is path


def test_adapter_dependency_failure_is_not_hidden(monkeypatch):
    def broken(name):
        raise ModuleNotFoundError(name="unavailable_dependency")

    monkeypatch.setattr(compat, "import_module", broken)
    with pytest.raises(ModuleNotFoundError, match=""):
        compat._load_adapter()


def test_optional_adapter_delegates_both_operations(monkeypatch):
    project = object()
    root = object()
    monkeypatch.setattr(compat, "_adapter", SimpleNamespace(
        inline_project=lambda p, r: (p, r),
        source_path=lambda path: ("mapped", *path),
    ))
    assert compat.inline_project(project, root) == (project, root)
    assert compat.source_path(("node",)) == ("mapped", "node")
