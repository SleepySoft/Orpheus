"""Optional logical type/shape metadata on numerical payloads.

Transport is unchanged. Audio shape counts logical values at one sample
instant, BULK shape counts the whole payload. Complex f32 occupies adjacent
Re/Im words per element, in frame-major and row-major order respectively.
"""
from __future__ import annotations

import math
import re
from fractions import Fraction
from typing import Any, Callable

PORT_METADATA = ("semantic", "shape", "unit", "logical_type")
LOGICAL_TYPES = ("f32", "complex<f32>")
SEMANTIC_RANK = {"scalar": 0, "vector": 1, "matrix": 2}
MAX_DIMENSION = 4294967294
_DIMENSION = re.compile(r"(?:param:[A-Za-z][A-Za-z0-9_]*|[1-9][0-9]*)(?:\*(?:param:[A-Za-z][A-Za-z0-9_]*|[1-9][0-9]*))*")


def validate_port_metadata(port: dict[str, Any]) -> None:
    if not any(key in port for key in PORT_METADATA):
        return
    kind = port.get("type")
    if kind not in ("audio", "bulk"):
        raise ValueError("logical metadata is only supported on audio/BULK ports")
    explicit = "logical_type" in port
    if kind == "audio" and not {"logical_type", "semantic", "shape"} <= port.keys():
        raise ValueError("audio metadata requires logical_type, semantic and shape")
    if explicit:
        if port["logical_type"] not in LOGICAL_TYPES:
            raise ValueError("logical_type must be f32 or complex<f32>")
        if not {"semantic", "shape"} <= port.keys():
            raise ValueError("logical_type requires semantic and shape")
        if port.get("sample_format", port.get("format", "f32")) != "f32":
            raise ValueError("logical_type requires f32 physical sample_format")
        if port.get("layout") == "halfcomplex":
            raise ValueError("logical_type cannot describe the special halfcomplex FFT encoding")
    if "unit" in port:
        unit = port["unit"]
        if not isinstance(unit, str) or not unit.strip() or len(unit) > 128 or "\0" in unit:
            raise ValueError("unit must be a nonempty string of at most 128 characters")
    if ("semantic" in port) != ("shape" in port):
        raise ValueError("semantic and shape must be declared together")
    if "semantic" not in port:
        return
    semantic, shape = port["semantic"], port["shape"]
    if not isinstance(semantic, str) or semantic not in SEMANTIC_RANK:
        raise ValueError("semantic must be scalar, vector or matrix")
    if not isinstance(shape, list) or len(shape) != SEMANTIC_RANK[semantic]:
        raise ValueError(f"shape rank for {semantic} must be {SEMANTIC_RANK[semantic]}")
    for dim in shape:
        if type(dim) is int and 1 <= dim <= MAX_DIMENSION:
            continue
        if isinstance(dim, str) and _DIMENSION.fullmatch(dim) and (
                dim.startswith("param:") or "*" in dim):
            if all(not atom.isdecimal() or (len(atom) <= 10 and int(atom) <= MAX_DIMENSION)
                   for atom in dim.split("*")):
                continue
        raise ValueError("shape dimensions must be positive integers or positive parameter products")


def resolve_port_metadata(port: dict[str, Any], resolve: Callable[[Any], Any],
                          payload_count: int | None) -> dict[str, Any]:
    validate_port_metadata(port)
    metadata = {key: port[key] for key in ("semantic", "unit", "logical_type") if key in port}
    if "shape" not in port:
        return metadata
    shape = []
    for dim in port["shape"]:
        try:
            value = resolve(dim)
            if type(value) is bool:
                raise ValueError("boolean is not a shape dimension")
            fraction = Fraction(value)
        except (ValueError, TypeError, ZeroDivisionError, OverflowError) as exc:
            raise ValueError(f"cannot resolve shape dimension {dim!r}") from exc
        if fraction.denominator != 1 or not 1 <= fraction <= MAX_DIMENSION:
            raise ValueError(f"shape dimension {dim!r} must resolve to a positive integer")
        shape.append(int(fraction))
    if payload_count is not None:
        validate_payload_shape(port.get("type"), shape, port.get("logical_type"), payload_count)
    metadata["shape"] = shape
    return metadata

def physical_payload_count(kind: str, channels: int, frames: int) -> int:
    """Audio shape excludes time; BULK describes the entire fixed payload."""
    return channels if kind == "audio" else channels * frames


def validate_payload_shape(kind: str, shape, logical_type: str | None, payload_count: int) -> None:
    elements = math.prod(shape)
    words = elements * (2 if logical_type == "complex<f32>" else 1)
    if words == payload_count:
        return
    if logical_type == "complex<f32>":
        scope = "audio frame" if kind == "audio" else "BULK payload"
        raise ValueError(f"complex shape {list(shape)} contains {elements} logical elements, "
                         f"requires {words} f32 words but {scope} contains {payload_count}")
    scope = "audio frame" if kind == "audio" else "BULK payload"
    raise ValueError(f"shape {list(shape)} contains {elements} elements but {scope} contains {payload_count}")


def effective_logical_type(logical_type, semantic, sample_format):
    """Legacy shapes declare real numerical values; metadata-free ports remain unspecified."""
    return logical_type if logical_type is not None else sample_format if semantic is not None else None
