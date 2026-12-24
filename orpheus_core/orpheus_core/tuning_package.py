"""Version 1 portable tuning package, independent of a live graph/runtime.

JSON and the little-endian binary codec both yield the same validated values.
CRC32 is transport integrity, not authentication. Applying values is deliberately
outside this module. Alternative groups can coexist in a package; selection
rejects overlapping targets before an importer has a chance to mutate a graph.
"""
from __future__ import annotations

from dataclasses import dataclass
import json
import math
import re
import struct
from types import MappingProxyType
from typing import Any, Iterable, Mapping
import zlib

MAGIC = b"ORPHTUNE"
VERSION = 1
HEADER = struct.Struct("<8sHHII")
MAX_PAYLOAD = 64 * 1024 * 1024
MAX_STRING = 1024 * 1024
MAX_GROUPS = 4096
MAX_ENTRIES = 65536
MAX_PATH = 64
MAX_VECTOR = 1048576
_TYPES = {"f32": (1, "f"), "i32": (2, "i"), "u32": (3, "I"),
          "f64": (4, "d"), "i64": (5, "q"), "u64": (6, "Q"),
          "bool": (7, "B")}
_CODE_TYPES = {code: dtype for dtype, (code, _) in _TYPES.items()}
_HASH_KEYS = ("graph_sha256", "plan_sha256", "id_map_sha256")


class TuningPackageError(ValueError):
    """Invalid, ambiguous, incompatible or unsupported tuning package."""


def _fail(message: str):
    raise TuningPackageError(message)


def _object(obj: Any, required: set[str], optional: set[str] | None = None):
    if not isinstance(obj, dict) or not required <= obj.keys() or obj.keys() - required - (optional or set()):
        _fail("invalid object fields: expected " + repr(sorted(required)))


def _string(value: Any, label: str) -> str:
    if not isinstance(value, str) or not value or "\x00" in value:
        _fail("invalid " + label)
    try:
        n = len(value.encode("utf-8"))
    except UnicodeError:
        _fail("invalid UTF-8 in " + label)
    if n > MAX_STRING:
        _fail(label + " exceeds limit")
    return value


def _metadata(value: Any, depth: int = 0):
    if depth > 64:
        _fail("metadata nesting exceeds limit")
    if value is None or type(value) in (bool, int, str):
        return value
    if type(value) is float and math.isfinite(value):
        return value
    if isinstance(value, list):
        return tuple(_metadata(v, depth + 1) for v in value)
    if isinstance(value, dict) and all(isinstance(k, str) for k in value):
        return MappingProxyType({k: _metadata(v, depth + 1) for k, v in value.items()})
    _fail("metadata is not finite JSON")


def _thaw(value: Any):
    if isinstance(value, Mapping):
        return {k: _thaw(v) for k, v in value.items()}
    if isinstance(value, tuple):
        return [_thaw(v) for v in value]
    return value


def _json_bytes(value: Any, *, pretty=False) -> bytes:
    try:
        return json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True,
                          indent=2 if pretty else None,
                          separators=None if pretty else (",", ":")).encode("utf-8")
    except (ValueError, TypeError, UnicodeError, RecursionError, OverflowError) as e:
        raise TuningPackageError("invalid JSON data") from e


def _unique_object(items):
    result = {}
    for key, value in items:
        if key in result:
            _fail("duplicate JSON key: " + key)
        result[key] = value
    return result


def _json_load(data: bytes):
    try:
        return json.loads(data.decode("utf-8"), object_pairs_hook=_unique_object,
                          parse_constant=lambda c: _fail("non-finite JSON constant: " + c))
    except (ValueError, UnicodeError, RecursionError, OverflowError) as e:
        if isinstance(e, TuningPackageError):
            raise
        raise TuningPackageError("invalid JSON") from e


def _number(value: Any, dtype: str):
    if dtype == "bool":
        if type(value) is not bool:
            _fail("bool value must be true or false")
        return value
    fmt = _TYPES[dtype][1]
    if dtype.startswith("f"):
        if type(value) not in (int, float):
            _fail("float value must be numeric")
        try:
            value = float(value)
            if not math.isfinite(value):
                _fail("non-finite numeric value")
            value = struct.unpack("<" + fmt, struct.pack("<" + fmt, value))[0]
            if not math.isfinite(value):
                _fail("float exceeds representable range")
        except (OverflowError, struct.error) as e:
            if isinstance(e, TuningPackageError):
                raise
            raise TuningPackageError("float exceeds representable range") from e
        return value
    if type(value) is not int:
        _fail("integer value must be integral")
    try:
        struct.pack("<" + fmt, value)
    except struct.error as e:
        raise TuningPackageError("integer exceeds representable range") from e
    return value


@dataclass(frozen=True)
class TuningEntry:
    instance_path: tuple[str, ...]
    slot: str
    dtype: str
    shape: tuple[int, ...]
    value: Any

    def to_dict(self):
        return {"instance_path": list(self.instance_path), "slot": self.slot,
                "dtype": self.dtype, "shape": list(self.shape), "value": _thaw(self.value)}


@dataclass(frozen=True)
class TuningGroup:
    id: str
    name: str
    metadata: Mapping[str, Any]
    entries: tuple[TuningEntry, ...]

    def to_dict(self):
        return {"id": self.id, "name": self.name, "metadata": _thaw(self.metadata),
                "entries": [e.to_dict() for e in self.entries]}


@dataclass(frozen=True)
class TuningPackage:
    compatibility: Mapping[str, str]
    groups: tuple[TuningGroup, ...]

    @property
    def version(self) -> int:
        return VERSION

    def to_dict(self):
        return {"version": VERSION, "compatibility": dict(self.compatibility),
                "groups": [g.to_dict() for g in self.groups]}


def parse_package(obj: dict) -> TuningPackage:
    """Validate and normalize a readable version-1 object."""
    _object(obj, {"version", "compatibility", "groups"})
    if type(obj["version"]) is not int or obj["version"] != VERSION:
        _fail("unsupported version")
    compatibility = obj["compatibility"]
    _object(compatibility, {_HASH_KEYS[0]}, set(_HASH_KEYS[1:]))
    for key, value in compatibility.items():
        if not isinstance(value, str) or re.fullmatch(r"[0-9a-f]{64}", value) is None:
            _fail("invalid compatibility fingerprint " + key)
    groups = obj["groups"]
    if not isinstance(groups, list) or not 1 <= len(groups) <= MAX_GROUPS:
        _fail("invalid group count")
    parsed_groups = []
    group_ids = set()
    total_entries = 0
    for group in groups:
        _object(group, {"id", "name", "metadata", "entries"})
        group_id = _string(group["id"], "group id")
        name = _string(group["name"], "group name")
        if group_id in group_ids:
            _fail("duplicate group id: " + group_id)
        group_ids.add(group_id)
        if not isinstance(group["metadata"], dict):
            _fail("metadata must be a JSON object")
        metadata = _metadata(group["metadata"])
        if len(_json_bytes(_thaw(metadata))) > MAX_STRING:
            _fail("metadata exceeds limit")
        entries = group["entries"]
        if not isinstance(entries, list) or not entries:
            _fail("group has no entries")
        total_entries += len(entries)
        if total_entries > MAX_ENTRIES:
            _fail("entry count exceeds limit")
        targets = set()
        parsed_entries = []
        for entry in entries:
            _object(entry, {"instance_path", "slot", "dtype", "shape", "value"})
            path = entry["instance_path"]
            if not isinstance(path, list) or not 1 <= len(path) <= MAX_PATH:
                _fail("invalid instance path")
            path = tuple(_string(p, "instance path token") for p in path)
            slot = _string(entry["slot"], "slot")
            if (path, slot) in targets:
                _fail("duplicate target in group: " + repr((path, slot)))
            targets.add((path, slot))
            dtype = entry["dtype"]
            if not isinstance(dtype, str) or dtype not in _TYPES:
                _fail("unsupported dtype")
            shape = entry["shape"]
            value = entry["value"]
            if shape == []:
                value = _number(value, dtype)
            elif (isinstance(shape, list) and len(shape) == 1
                  and type(shape[0]) is int and 1 <= shape[0] <= MAX_VECTOR):
                if not isinstance(value, list) or len(value) != shape[0]:
                    _fail("vector length does not match declared shape")
                value = tuple(_number(x, dtype) for x in value)
            else:
                _fail("shape must be [] or [N] for 1 <= N <= MAX_VECTOR")
            parsed_entries.append(TuningEntry(path, slot, dtype, tuple(shape), value))
        parsed_groups.append(TuningGroup(group_id, name, metadata, tuple(parsed_entries)))
    return TuningPackage(MappingProxyType(dict(compatibility)), tuple(parsed_groups))


def _validated(package: TuningPackage) -> TuningPackage:
    if not isinstance(package, TuningPackage):
        _fail("expected a TuningPackage")
    return parse_package(package.to_dict())


def select_groups(package: TuningPackage, ids: Iterable[str] | None = None) -> TuningPackage:
    """Select active groups in package order; reject overlapping targets."""
    package = _validated(package)
    if ids is None:
        groups = package.groups
    else:
        if isinstance(ids, str):
            _fail("group ids must be a sequence, not a string")
        requested = list(ids)
        if not requested or any(not isinstance(x, str) for x in requested) or len(set(requested)) != len(requested):
            _fail("invalid or duplicate selected group id")
        known = {g.id for g in package.groups}
        if set(requested) - known:
            _fail("unknown selected group id")
        groups = tuple(g for g in package.groups if g.id in requested)
    seen = {}
    for group in groups:
        for entry in group.entries:
            target = (entry.instance_path, entry.slot)
            if target in seen:
                _fail("overlapping active target in groups " + seen[target] + " and " + group.id)
            seen[target] = group.id
    return TuningPackage(package.compatibility, groups)


def compose_packages(packages: Iterable[TuningPackage]) -> TuningPackage:
    """Compose stored groups; alternative groups may share targets."""
    packages = [_validated(p) for p in packages]
    if not packages:
        _fail("no packages to compose")
    compatibility = dict(packages[0].compatibility)
    for p in packages[1:]:
        if dict(p.compatibility) != compatibility:
            _fail("package compatibility mismatch")
    return parse_package({"version": VERSION, "compatibility": compatibility,
                          "groups": [g.to_dict() for p in packages for g in p.groups]})


def encode_json(package: TuningPackage) -> bytes:
    data = _json_bytes(_validated(package).to_dict(), pretty=True) + b"\n"
    if len(data) > MAX_PAYLOAD:
        _fail("readable package exceeds limit")
    return data


class _Writer:
    def __init__(self):
        self.data = bytearray()

    def add(self, data: bytes):
        if len(data) > MAX_PAYLOAD - len(self.data):
            _fail("binary payload exceeds limit")
        self.data.extend(data)

    def pack(self, fmt, *values):
        self.add(struct.pack("<" + fmt, *values))

    def string(self, data: bytes):
        if len(data) > MAX_STRING:
            _fail("binary string exceeds limit")
        self.pack("I", len(data))
        self.add(data)


def encode_binary(package: TuningPackage) -> bytes:
    package = _validated(package)
    w = _Writer()
    w.add(bytes.fromhex(package.compatibility[_HASH_KEYS[0]]))
    flags = sum(1 << i for i, key in enumerate(_HASH_KEYS[1:]) if key in package.compatibility)
    w.pack("B", flags)
    for key in _HASH_KEYS[1:]:
        if key in package.compatibility:
            w.add(bytes.fromhex(package.compatibility[key]))
    w.pack("I", len(package.groups))
    for group in package.groups:
        w.string(group.id.encode("utf-8"))
        w.string(group.name.encode("utf-8"))
        w.string(_json_bytes(_thaw(group.metadata)))
        w.pack("I", len(group.entries))
        for entry in group.entries:
            w.pack("I", len(entry.instance_path))
            for token in entry.instance_path:
                w.string(token.encode("utf-8"))
            w.string(entry.slot.encode("utf-8"))
            code, fmt = _TYPES[entry.dtype]
            w.pack("BB", code, len(entry.shape))
            if entry.shape:
                w.pack("I", entry.shape[0])
                w.add(struct.pack("<" + str(entry.shape[0]) + fmt, *entry.value))
            else:
                w.pack(fmt, entry.value)
    payload = bytes(w.data)
    return HEADER.pack(MAGIC, VERSION, 0, len(payload), zlib.crc32(payload)) + payload


class _Reader:
    def __init__(self, data: bytes):
        self.data = data
        self.offset = 0

    def take(self, size):
        if size < 0 or size > len(self.data) - self.offset:
            _fail("truncated binary payload")
        value = self.data[self.offset:self.offset + size]
        self.offset += size
        return value

    def unpack(self, fmt):
        fmt = "<" + fmt
        return struct.unpack(fmt, self.take(struct.calcsize(fmt)))

    def string(self):
        n, = self.unpack("I")
        if n > MAX_STRING:
            _fail("binary string exceeds limit")
        return self.take(n)

    def text(self):
        try:
            return self.string().decode("utf-8")
        except UnicodeError as e:
            raise TuningPackageError("invalid UTF-8 in binary") from e


def _decode_binary(data: bytes) -> TuningPackage:
    if len(data) < HEADER.size:
        _fail("truncated binary header")
    magic, version, flags, size, checksum = HEADER.unpack_from(data)
    if magic != MAGIC or version != VERSION or flags != 0:
        _fail("unsupported binary header")
    if size > MAX_PAYLOAD or len(data) != HEADER.size + size:
        _fail("invalid binary payload size")
    payload = data[HEADER.size:]
    if zlib.crc32(payload) != checksum:
        _fail("binary checksum mismatch")
    r = _Reader(payload)
    compatibility = {_HASH_KEYS[0]: r.take(32).hex()}
    flags, = r.unpack("B")
    if flags & ~3:
        _fail("unsupported compatibility flags")
    for i, key in enumerate(_HASH_KEYS[1:]):
        if flags & (1 << i):
            compatibility[key] = r.take(32).hex()
    group_count, = r.unpack("I")
    if not 1 <= group_count <= MAX_GROUPS:
        _fail("invalid binary group count")
    groups = []
    total_entries = 0
    for _ in range(group_count):
        group_id, name, metadata = r.text(), r.text(), _json_load(r.string())
        count, = r.unpack("I")
        total_entries += count
        if not count or total_entries > MAX_ENTRIES:
            _fail("invalid binary entry count")
        entries = []
        for _ in range(count):
            n, = r.unpack("I")
            if not 1 <= n <= MAX_PATH:
                _fail("invalid binary path count")
            path = [r.text() for _ in range(n)]
            slot = r.text()
            code, rank = r.unpack("BB")
            if code not in _CODE_TYPES or rank not in (0, 1):
                _fail("unknown binary dtype/rank")
            dtype = _CODE_TYPES[code]
            fmt = _TYPES[dtype][1]
            n = r.unpack("I")[0] if rank else 1
            if not 1 <= n <= MAX_VECTOR:
                _fail("invalid binary vector length")
            values = r.unpack(str(n) + fmt)
            if dtype == "bool":
                if any(v not in (0, 1) for v in values):
                    _fail("invalid binary boolean")
                values = tuple(bool(v) for v in values)
            entries.append({"instance_path": path, "slot": slot, "dtype": dtype,
                            "shape": [n] if rank else [], "value": list(values) if rank else values[0]})
        groups.append({"id": group_id, "name": name, "metadata": metadata, "entries": entries})
    if r.offset != len(r.data):
        _fail("trailing binary payload")
    return parse_package({"version": VERSION, "compatibility": compatibility, "groups": groups})


def decode_package(data: bytes) -> TuningPackage:
    """Auto-detect JSON or binary, validate fully, and return typed immutable data."""
    if not isinstance(data, bytes):
        _fail("package data must be bytes")
    if data.startswith(MAGIC):
        return _decode_binary(data)
    if len(data) > MAX_PAYLOAD:
        _fail("readable package exceeds limit")
    return parse_package(_json_load(data))
