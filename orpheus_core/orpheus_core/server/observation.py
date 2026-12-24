"""Validated, bounded offline observation requests and result summaries.

The native artifact contains an actual publication or an explicitly labelled
block-end snapshot. This module never polls running graph memory.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import shutil
from pathlib import Path
from typing import Any

MAX_BYTES = 128 * 1024 * 1024
MAX_TRACKS = 32
MAX_VALUES = 32768
MAX_EVERY = 1_000_000
MAX_SECONDS = 600
_TAIL = 32768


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
                                component=cfg["component"], modes=modes))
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
        normalized.append({"node": target["node"], "name": target["name"], "kind": target["kind"],
                           "mode": track["mode"], "every": every})
    config = {"schema": 1, "tracks": normalized, "max_bytes": maximum,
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
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        pass
    return result
