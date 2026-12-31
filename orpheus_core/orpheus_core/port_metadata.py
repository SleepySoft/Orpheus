"""Optional logical type/shape metadata on numerical payloads.

Transport is unchanged. In the default layout audio shape is per-sample;
BULK describes the whole payload and complex elements have adjacent Re/Im.
Explicit logical layouts describe fixed whole blocks and spectral encodings.
"""
from __future__ import annotations

import math
import re
from fractions import Fraction
from typing import Any, Callable

PORT_METADATA = ("semantic", "shape", "unit", "logical_type", "logical_layout", "axes")
LOGICAL_TYPES = ("f32", "complex<f32>", "i32", "bool")
LOGICAL_LAYOUTS = ("row_major_block", "halfcomplex", "ri_split_channels")
WHOLE_BLOCK_LAYOUTS = frozenset(LOGICAL_LAYOUTS)
SEMANTIC_RANK = {"scalar": 0, "vector": 1, "matrix": 2, "tensor": 3}
MAX_DIMENSION = 4294967294
_RFFT_BINS = re.compile(r"rfft_bins:(param:[A-Za-z][A-Za-z0-9_]*)")
_AXIS = re.compile(r"[a-z][a-z0-9_]{0,31}")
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
            raise ValueError("logical_type must be f32, complex<f32>, i32 or bool")
        if not {"semantic", "shape"} <= port.keys():
            raise ValueError("logical_type requires semantic and shape")
        physical = "i32" if port["logical_type"] in ("i32", "bool") else "f32"
        if port.get("sample_format", port.get("format", "f32")) != physical:
            raise ValueError(f"logical_type requires {physical} physical sample_format")
        if kind == "audio" and physical != "f32":
            raise ValueError("integer/bool logical types are currently supported only on BULK")
        if port.get("layout") == "halfcomplex" and port.get("logical_layout") != "halfcomplex":
            raise ValueError("logical_type cannot describe the special halfcomplex FFT encoding without logical_layout: halfcomplex")
    logical_layout = port.get("logical_layout")
    if logical_layout is not None:
        if not explicit or logical_layout not in LOGICAL_LAYOUTS:
            raise ValueError("logical_layout requires an explicit supported logical_type")
        if logical_layout in ("halfcomplex", "ri_split_channels") and port["logical_type"] != "complex<f32>":
            raise ValueError(f"{logical_layout} requires complex<f32>")
        if logical_layout == "halfcomplex" and port.get("layout") not in (None, "halfcomplex"):
            raise ValueError("halfcomplex logical_layout conflicts with legacy layout")
    if "axes" in port and not all(key in port for key in ("shape", "semantic")):
        raise ValueError("axes requires semantic and shape")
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
        raise ValueError("semantic must be scalar, vector, matrix or tensor")
    if not isinstance(shape, list) or len(shape) != SEMANTIC_RANK[semantic]:
        raise ValueError(f"shape rank for {semantic} must be {SEMANTIC_RANK[semantic]}")
    if "axes" in port:
        axes = port["axes"]
        if (not isinstance(axes, list) or len(axes) != len(shape)
                or any(not isinstance(axis, str) or not _AXIS.fullmatch(axis) for axis in axes)
                or len(set(axes)) != len(axes)):
            raise ValueError("axes must contain one unique identifier per shape dimension")
    if logical_layout == "halfcomplex" and (semantic != "tensor" or
            ("axes" in port and port["axes"] != ["batch", "bin", "channel"])):
        raise ValueError("halfcomplex requires tensor [batch, bin, channel]")
    if logical_layout == "ri_split_channels" and len(shape) < 2:
        raise ValueError("ri_split_channels requires channel as the last of at least two dimensions")
    for dim in shape:
        if isinstance(dim, str) and _RFFT_BINS.fullmatch(dim):
            if logical_layout != "halfcomplex":
                raise ValueError("rfft_bins dimension is only valid for halfcomplex")
            continue
        if type(dim) is int and 1 <= dim <= MAX_DIMENSION:
            continue
        if isinstance(dim, str) and _DIMENSION.fullmatch(dim) and (
                dim.startswith("param:") or "*" in dim):
            if all(not atom.isdecimal() or (len(atom) <= 10 and int(atom) <= MAX_DIMENSION)
                   for atom in dim.split("*")):
                continue
        raise ValueError("shape dimensions must be positive integers or positive parameter products")


def resolve_port_metadata(port: dict[str, Any], resolve: Callable[[Any], Any],
                          payload_count: int | None, *, channels: int | None = None,
                          frames: int | None = None) -> dict[str, Any]:
    validate_port_metadata(port)
    metadata = {key: port[key] for key in PORT_METADATA if key in port and key != "shape"}
    if "shape" not in port:
        return metadata
    shape = []
    for dim in port["shape"]:
        try:
            bins = _RFFT_BINS.fullmatch(dim) if isinstance(dim, str) else None
            value = resolve(bins.group(1) if bins else dim)
            if bins:
                fft_size = Fraction(value)
                if fft_size.denominator != 1 or fft_size < 2 or int(fft_size) % 2:
                    raise ValueError("rfft_bins requires positive even FFT size")
                value = fft_size // 2 + 1
            if type(value) is bool:
                raise ValueError("boolean is not a shape dimension")
            fraction = Fraction(value)
        except (ValueError, TypeError, ZeroDivisionError, OverflowError) as exc:
            raise ValueError(f"cannot resolve shape dimension {dim!r}") from exc
        if fraction.denominator != 1 or not 1 <= fraction <= MAX_DIMENSION:
            raise ValueError(f"shape dimension {dim!r} must resolve to a positive integer")
        shape.append(int(fraction))
    if payload_count is not None:
        validate_payload_shape(port.get("type"), shape, port.get("logical_type"), payload_count,
                               port.get("logical_layout"), channels=channels, frames=frames)
    metadata["shape"] = shape
    return metadata

def physical_payload_count(kind: str, channels: int, frames: int, logical_layout=None) -> int:
    """Audio shape excludes time unless explicitly declaring a whole-block layout."""
    return channels if kind == "audio" and logical_layout not in WHOLE_BLOCK_LAYOUTS else channels * frames


def validate_payload_shape(kind: str, shape, logical_type: str | None, payload_count: int,
                           logical_layout=None, *, channels=None, frames=None) -> None:
    elements = math.prod(shape)
    if logical_layout == "halfcomplex":
        batches, bins, width = shape
        if bins < 2 or (channels is not None and width != channels):
            raise ValueError("halfcomplex channel axis/positive frequency bin count mismatch")
        words = batches * 2 * (bins - 1) * width
        if frames is not None and frames != batches * 2 * (bins - 1):
            raise ValueError("halfcomplex FFT frame/batch dimensions mismatch")
    else:
        if logical_layout == "ri_split_channels" and channels is not None and shape[-1] != channels:
            raise ValueError("ri_split_channels requires physical channels equal to final shape dimension")
        words = elements * (2 if logical_type == "complex<f32>" else 1)
    if words == payload_count:
        return
    if logical_type == "complex<f32>":
        scope = "audio frame" if kind == "audio" and logical_layout not in WHOLE_BLOCK_LAYOUTS else "BULK payload" if kind == "bulk" else "whole payload"
        raise ValueError(f"complex shape {list(shape)} contains {elements} logical elements, "
                         f"requires {words} f32 words but {scope} contains {payload_count}")
    scope = "audio frame" if kind == "audio" and logical_layout not in WHOLE_BLOCK_LAYOUTS else "BULK payload" if kind == "bulk" else "whole payload"
    raise ValueError(f"shape {list(shape)} contains {elements} elements but {scope} contains {payload_count}")


def effective_logical_type(logical_type, semantic, sample_format):
    """Legacy shapes declare real numerical values; metadata-free ports remain unspecified."""
    return logical_type if logical_type is not None else sample_format if semantic is not None else None
