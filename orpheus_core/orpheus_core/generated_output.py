"""Publish a deterministic generated source tree without rewriting identical files."""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass, field
from hashlib import sha256
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import time
from tempfile import NamedTemporaryFile, TemporaryDirectory
from typing import Iterator

_MANIFEST = ".orpheus_generated_files.json"
_MANAGED_ROOT = {"CMakeLists.txt", "OrpheusMsvcDeps.cmake", "orpheus_app_manifest.json",
                 "memory_map.md", "model_resources.json", "model_ports.json"}
_MANAGED_DIRS = {"src", "include", "components"}


@dataclass
class GeneratedChanges:
    """Managed output paths actually published or cleaned (inventory excluded)."""
    changed: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)

    @property
    def cmake_changed(self) -> bool:
        return any(Path(path).name == "CMakeLists.txt" or path.endswith(".cmake")
                   for path in (*self.changed, *self.removed))


def _hash(path: Path) -> str:
    digest = sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _relative(name: str) -> PurePosixPath:
    # Treat the inventory as untrusted on disk. Never follow an absolute path,
    # Windows drive/ADS, backslash or parent component from its entries.
    p = PurePosixPath(name)
    if (not name or not p.parts or p.is_absolute() or str(p) != name or
            any(part in ("", ".", "..") or ":" in part or "\\" in part for part in p.parts)):
        raise ValueError(f"Invalid generated file path: {name}")
    return p


def _destination(root: Path, name: str) -> Path:
    path = root.joinpath(*_relative(name).parts)
    # A generated path must remain within the explicit output root, including
    # on Windows where directories may be junctions.
    if not path.resolve().is_relative_to(root) or path.is_symlink():
        raise ValueError(f"Generated output path escapes its root: {name}")
    return path


def _old_inventory(root: Path) -> dict[str, str]:
    manifest = _destination(root, _MANIFEST)
    try:
        doc = json.loads(manifest.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(doc, dict) or doc.get("version") != 1 or not isinstance(doc.get("files"), dict):
        return {}
    files = {}
    for name, digest in doc["files"].items():
        if not isinstance(name, str) or name == _MANIFEST or not isinstance(digest, str):
            continue
        try:
            path = _relative(name)
        except ValueError:
            continue
        # Even a forged or accidentally edited inventory cannot point stale
        # cleanup at compiled build artifacts or unrelated root files.
        if name not in _MANAGED_ROOT and not (len(path.parts) > 1 and path.parts[0] in _MANAGED_DIRS):
            continue
        if len(digest) == 64 and all(c in "0123456789abcdef" for c in digest):
            files[name] = digest
    return files


def _atomic_copy(source: Path, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    # Do not copy the source's timestamp. A changed source must be newer than
    # an existing object even when the input artifact itself has an old mtime.
    old_mtime = destination.stat().st_mtime_ns if destination.is_file() else None
    with NamedTemporaryFile(prefix=".orpheus-write-", dir=destination.parent, delete=False) as tmp:
        temporary = Path(tmp.name)
    try:
        shutil.copyfile(source, temporary)
        stamp = time.time_ns()
        # Guarantee a different, fresh timestamp for edited sources even if
        # their original mtime was preserved. Avoid propagating wild future
        # timestamps from an externally edited output.
        if old_mtime is not None and old_mtime <= stamp + 1_000_000_000:
            stamp = max(stamp, old_mtime + 1_000_000)
        os.utime(temporary, ns=(stamp, stamp))
        if os.name != "nt":
            # NamedTemporaryFile starts as 0600; preserve source permissions
            # for portable generated packages, without copying timestamps.
            shutil.copymode(source, temporary)
        os.replace(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)


def _publish(stage: Path, root: Path, changes: GeneratedChanges) -> None:
    root.mkdir(parents=True, exist_ok=True)
    files = {path.relative_to(stage).as_posix(): _hash(path)
             for path in sorted(stage.rglob("*")) if path.is_file()}
    previous = _old_inventory(root)
    # Validate target paths before publishing any file.
    destinations = {name: _destination(root, name) for name in files}
    stale = {name: _destination(root, name) for name in previous.keys() - files.keys()}
    inventory = _destination(root, _MANIFEST)
    for name, digest in files.items():
        destination = destinations[name]
        if destination.is_file() and _hash(destination) == digest:
            continue
        _atomic_copy(stage / name, destination)
        changes.changed.append(name)

    # Delete only files written by our last successful generation, and only
    # if still unchanged. Keep unknown files, user-edited stale sources and
    # build directories (including trees generated before the inventory existed).
    for name, destination in sorted(stale.items()):
        if destination.is_file() and _hash(destination) == previous[name]:
            destination.unlink()
            changes.removed.append(name)

    manifest = stage / _MANIFEST
    manifest.write_text(json.dumps({"version": 1, "files": files}, sort_keys=True,
                                  ensure_ascii=False, indent=2) + "\n",
                        encoding="utf-8", newline="\n")
    if not inventory.is_file() or _hash(inventory) != _hash(manifest):
        _atomic_copy(manifest, inventory)


@contextmanager
def generated_output(output_dir: Path, changes: GeneratedChanges | None = None) -> Iterator[Path]:
    """Build all outputs in a clean sibling tree; publish only changed bytes.

    A clean stage makes optional generated files and all extension/appends
    deterministic, and protects the last published tree if generation fails.
    """
    root = Path(output_dir).resolve()
    root.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".og-", dir=root.parent) as temporary:
        stage = Path(temporary)
        yield stage
        _publish(stage, root, changes if changes is not None else GeneratedChanges())
