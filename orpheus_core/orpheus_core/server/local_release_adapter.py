"""Optional, package-owned local execution lowering.

The default editor host has no general Task scheduler. An installation may supply
a checked compatibility implementation; if absent, leave the original project
unchanged so the ordinary host guards reject unsupported release routes.
This module does not load executable files from user projects.
"""
from importlib import import_module

_EXTENSION = __package__ + ".task_release_compat"


def _load_adapter():
    try:
        return import_module(_EXTENSION)
    except ModuleNotFoundError as exc:
        if exc.name != _EXTENSION:
            raise
        return None


_adapter = _load_adapter()
PROJECT_MIGRATED_BUILTINS = (frozenset(_adapter.PROJECT_MIGRATED_BUILTINS)
                             if _adapter is not None else frozenset())
WARNING = (_adapter.WARNING if _adapter is not None else
           "Local compatibility execution uses a checked synchronous lowering.")


def inline_project(project, package_root):
    return _adapter.inline_project(project, package_root) if _adapter is not None else project


def source_path(path):
    return _adapter.source_path(path) if _adapter is not None else path
