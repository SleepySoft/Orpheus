"""Validated, bounded offline observation requests and result summaries.

The native artifact contains an actual publication or an explicitly labelled
block-end snapshot. This module never polls running graph memory.
"""
from __future__ import annotations

import hashlib
from copy import deepcopy
import json
import math
import re
import shutil
from pathlib import Path
from typing import Any

from orpheus_core.port_metadata import PORT_METADATA

MAX_BYTES = 128 * 1024 * 1024
MAX_TRACKS = 32
MAX_VALUES = 32768
MAX_EVERY = 1_000_000
MAX_SECONDS = 600
_TAIL = 32768
_HEADER_LIMIT = 128 * 1024


def _key(item: dict) -> tuple:
    return item["node"], item["kind"], item["name"]


def observation_identity(plan) -> dict[str, str]:
    """Lossless JSON/browser representation of the native uint64 bridge hashes."""
    return {name: str(value) for name, value in plan.bridge_identity.items()}


def observation_targets(plan) -> list[dict[str, Any]]:
    targets: list[dict[str, Any]] = []
    connected = {edge["to"] for edge in plan.connections}
    for node, cfg in sorted(plan.node_configs.items()):
        for port, sig in cfg.get("port_signatures", {}).items():
            direction = sig["direction"]
            if direction not in ("input", "output") or sig["type"] == "trigger":
                continue
            if direction == "input" and f"{node}:{port}" not in connected:
                continue
            dtype = sig.get("sample_format")
            channels, frames = sig.get("channels", 0), sig.get("frames", 0)
            if dtype not in ("f32", "i32") or not 0 < channels * frames <= MAX_VALUES:
                continue
            modes = ["block_end"]
            if direction == "output" and cfg.get("output_drive_ports", {}).get(port, 0):
                modes.insert(0, "publication")
            targets.append(dict(node=node, kind=direction, name=port, dtype=dtype,
                                channels=channels, frames=frames, signal_type=sig["type"],
                                component=cfg["component"], modes=modes,
                                **{key: sig[key] for key in (*PORT_METADATA, "timing") if key in sig}))
    for row in getattr(plan, "model_releases", []):
        if row["policy"] == "direct":
            targets.append(dict(node=row["root"], kind="task", name=row["target_task"], dtype="u64",
                                channels=1, frames=1, signal_type="counter", component=row["instance"],
                                reference=row["instance"] + ":" + row["target"],
                                label=row["target"] + " · 执行次数", modes=["block_end"]))
    for slot in plan.id_map:
        node, key = slot["node"], slot["key"]
        cfg = plan.node_configs.get(node)
        if cfg is None or slot["kind"] == "CUSTOM" or slot["form"] not in ("SCALAR", "BULK"):
            continue
        if cfg.get("resource_access", {}).get(key) == "write":
            continue
        dtype = {"float": "f32", "int": "i32", "bool": "bool"}.get(slot["type"])
        count = slot.get("count", 0)
        if not dtype or not 0 < count <= MAX_VALUES or (slot["form"] == "BULK" and dtype == "bool"):
            continue
        targets.append(dict(node=node, kind="slot", name=key, dtype=dtype,
                            channels=1, frames=count, signal_type=slot["form"].lower(),
                            component=cfg["component"], label=slot.get("name") or key,
                            modes=["block_end"]))
    return targets


def workbench_profile(plan, targets, profile, bindings):
    """工作台引用用户可见的模型端口或内部资源路径，重新编译后精确解析。"""
    endpoints = {b["origin"]: b["endpoint"] for b in bindings if b.get("model_port") is not None}
    catalog = {_key(t): t for t in targets}
    tracks = []
    if not isinstance(profile, dict) or type(profile.get("blocks")) is not int or not 1 <= profile["blocks"] <= 100000:
        raise ValueError("工作台需要 1 至 100000 个根拍")
    for key, kind in (("tracks", "output"), ("probes", "slot")):
        items = profile.get(key, [])
        if not isinstance(items, list):
            raise ValueError(f"工作台 {key} 需要列表")
        for item in items:
            spec = item if isinstance(item, dict) else {"port": item}
            ref = spec.get("port")
            if not isinstance(ref, str) or ref.count(":") != 1:
                raise ValueError("工作台观测点需要实例路径和端口 ID")
            node, name = endpoints.get(ref, ref).replace("/", "__").split(":")
            selected_kind = "input" if kind == "output" and spec.get("kind") == "input" else kind
            target = catalog.get((node, selected_kind, name))
            if target is None or type(spec.get("channel", 0)) is not int or not 0 <= spec.get("channel", 0) < target["channels"]:
                raise ValueError(f"工作台观测点或通道已失效：{ref}")
            mode, every = spec.get("mode", target["modes"][0]), spec.get("every", 1)
            if mode not in target["modes"] or type(every) is not int or not 1 <= every <= MAX_EVERY:
                raise ValueError(f"工作台采样设置无效：{ref}")
            tracks.append(dict(target, label=str(spec.get("name") or ref), reference=ref,
                               channel=spec.get("channel", 0), mode=mode, every=every))
    counters = {t["reference"]: t for t in targets if t["kind"] == "task"}
    selected = profile.get("tasks", list(counters))
    if not isinstance(selected, list):
        raise ValueError("工作台 tasks 需要任务端口列表")
    for ref in selected:
        if not isinstance(ref, str) or ref not in counters:
            raise ValueError(f"工作台任务已失效：{ref}")
        tracks.append(dict(counters[ref], mode="block_end", every=1))
    if not 1 <= len(tracks) <= MAX_TRACKS or len({_key(t) for t in tracks}) != len(tracks):
        raise ValueError("工作台请配置 1 至 32 个不重复的观测点")
    tick = plan.schedule["tick"]
    return dict(blocks=profile["blocks"], tick=tick, tracks=tracks, releases=plan.model_releases,
                duration_seconds=profile["blocks"] * tick / plan.sample_rate)


def validate_observation(plan, request: Any, *, revision: str) -> dict:
    if not isinstance(request, dict) or type(request.get("schema")) is not int or request["schema"] != 1:
        raise ValueError("Unsupported observation request schema")
    if request.get("revision") not in (None, revision):
        raise ValueError("Model revision changed; refresh observation targets")
    if request.get("plan_identity") not in (None, observation_identity(plan)):
        raise ValueError("Compiled model changed; refresh observation targets")
    duration = request.get("duration_seconds")
    frames = 0
    if duration is not None:
        if (type(duration) not in (float, int) or not 0 < duration <= MAX_SECONDS
                or not math.isfinite(duration)):
            raise ValueError("Observation duration must be 0 < seconds <= 600")
        frames = round(duration * plan.sample_rate)
        if not 0 < frames <= 0xFFFFFFFF:
            raise ValueError("Observation duration does not resolve to a valid frame count")
    maximum = request.get("max_bytes", MAX_BYTES)
    if type(maximum) is not int or not 128 * 1024 <= maximum <= MAX_BYTES:
        raise ValueError("Observation budget must be between 128 KiB and 128 MiB")
    tracks = request.get("tracks")
    if not isinstance(tracks, list) or not 1 <= len(tracks) <= MAX_TRACKS:
        raise ValueError("Select between 1 and 32 observation targets")
    catalog = {_key(item): item for item in observation_targets(plan)}
    unique: set[tuple] = set()
    normalized = []
    frozen_metadata = []
    for track in tracks:
        if not isinstance(track, dict) or set(track) - {"node", "name", "kind", "mode", "every"}:
            raise ValueError("Invalid observation selector")
        if any(type(track.get(key)) is not str or not track[key] for key in ("node", "name", "kind", "mode")):
            raise ValueError("Observation selector requires an exact node, kind, name and mode")
        target = catalog.get(_key(track))
        if target is None or track["mode"] not in target["modes"]:
            raise ValueError(f"Unknown or incompatible observation selector: {track['node']}:{track['name']}")
        key = (*_key(track), track["mode"])
        if key in unique:
            raise ValueError("Duplicate observation selector")
        unique.add(key)
        every = track.get("every", 1)
        if type(every) is not int or not 1 <= every <= MAX_EVERY:
            raise ValueError("Invalid observation sampling interval")
        selector = {"node": target["node"], "name": target["name"], "kind": target["kind"],
                    "mode": track["mode"], "every": every}
        normalized.append(selector)
        # Freeze only trusted, resolved capture-time metadata. Never recover
        # typing from the current editable graph after a recording.
        metadata = {key: deepcopy(target[key]) for key in
                    ("signal_type", "dtype", "channels", "frames", "component", *PORT_METADATA, "timing")
                    if key in target}
        if target["signal_type"] == "audio":
            metadata["sample_rate"] = plan.node_configs[target["node"]]["port_signatures"][target["name"]]["sample_rate"]
        frozen_metadata.append({**selector, **metadata})
    config = {"schema": 1, "tracks": normalized, "track_metadata": frozen_metadata, "max_bytes": maximum,
              "model_revision": revision, "plan_identity": observation_identity(plan)}
    if frames:
        config["duration_frames"] = frames
    return config


def prepare_observation(plan, request: Any, directory: Path, run_id: str, revision: str,
                        plan_path: Path) -> tuple[Path, Path, dict]:
    if not re.fullmatch(r"[0-9a-f]{32}", run_id):
        raise ValueError("Invalid observation run identity")
    config = validate_observation(plan, request, revision=revision)
    directory = directory.resolve()
    output_dir = (directory / "outputs" / "observations").resolve()
    if not output_dir.is_relative_to(directory):
        raise ValueError("Observation path is outside project")
    output_dir.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(output_dir).free < config["max_bytes"] + 16 * 1024 * 1024:
        raise ValueError("Insufficient space for observation recording budget")
    request_path = output_dir / f"{run_id}.request.json"
    output_path = output_dir / f"{run_id}.jsonl"
    config["plan_sha256"] = hashlib.sha256(plan_path.read_bytes()).hexdigest()
    with request_path.open("x", encoding="utf-8") as f:
        json.dump(config, f, ensure_ascii=False, indent=2)
    return request_path, output_path, config


def recorded_track_metadata(stream, config: dict) -> list[dict]:
    """Bind frozen sidecar metadata to the exact native header/track tuple.

    Old request files without track_metadata retain their raw physical format;
    no typing is reconstructed using a later plan or edited model.
    """
    metadata = config.get("track_metadata")
    if not isinstance(metadata, list):
        return []
    line = stream.readline(_HEADER_LIMIT + 1)
    if len(line) > _HEADER_LIMIT or not line.endswith(b"\n"):
        raise ValueError("Observation header is incomplete or too large")
    header = json.loads(line)
    if header.get("record") != "header" or header.get("schema") != 1:
        raise ValueError("Invalid native observation header")
    identity = config.get("plan_identity", {})
    if (set(identity) != {"graph_hash", "plan_hash", "id_map_hash"}
            or any(str(header.get(key)) != str(value) for key, value in identity.items())
            or header.get("max_bytes") != config["max_bytes"]):
        raise ValueError("Observation recording identity mismatch")
    tracks = header.get("tracks")
    if not isinstance(tracks, list) or len(tracks) != len(metadata) or len(tracks) != len(config["tracks"]):
        raise ValueError("Observation recording track count mismatch")
    for actual, expected, selector in zip(tracks, metadata, config["tracks"]):
        if any(actual.get(key) != selector[key] or expected.get(key) != selector[key]
               for key in ("node", "name", "kind", "mode", "every")):
            raise ValueError("Observation recording track identity mismatch")
        if actual.get("dtype") != expected["dtype"] or actual.get("channels") != expected["channels"]:
            raise ValueError("Observation recording physical payload mismatch")
        capacity = actual.get("frame_capacity")
        if (type(capacity) is not int or capacity < expected["frames"]
                or (expected["signal_type"] != "audio" and capacity != expected["frames"])):
            raise ValueError("Observation recording physical extent mismatch")
    return deepcopy(metadata)


def observation_summary(directory: Path, request_path: Path, output_path: Path, config: dict) -> dict:
    """Read a bounded footer, not the potentially large stream, after native exit."""
    result = {"request": request_path.relative_to(directory.resolve()).as_posix(),
              "artifact": None, "status": "missing", "bytes": 0, "tracks": config["tracks"]}
    if not output_path.is_file():
        return result
    result["artifact"] = output_path.relative_to(directory.resolve()).as_posix()
    result["bytes"] = output_path.stat().st_size
    result["status"] = "incomplete"
    if result["bytes"] > config["max_bytes"] or not result["bytes"]:
        return result
    try:
        with output_path.open("rb") as f:
            metadata = []
            if isinstance(config.get("track_metadata"), list):
                try:
                    metadata = recorded_track_metadata(f, config)
                    result["metadata_status"] = "verified"
                except (ValueError, KeyError, TypeError, AttributeError, UnicodeError) as exc:
                    # Raw recording and its terminal footer remain useful.
                    # Do not attach unverifiable logical typing to them.
                    result.update(metadata_status="unverified", metadata_error=str(exc))
            f.seek(max(0, result["bytes"] - _TAIL))
            tail = f.read(_TAIL)
        if not tail.endswith(b"\n"):
            return result
        final = json.loads(tail.splitlines()[-1].decode("utf-8"))
        if final.get("record") != "footer" or not isinstance(final.get("track_summary"), list):
            return result
        if len(final["track_summary"]) != len(config["tracks"]):
            return result
        result.update({key: final[key] for key in ("status", "run_complete", "run_rc",
                       "processed_frames", "rows", "track_summary")})
        if metadata:
            result.update(track_metadata=metadata, plan_identity=deepcopy(config["plan_identity"]))
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        pass
    return result
