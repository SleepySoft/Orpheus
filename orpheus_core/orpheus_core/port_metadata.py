"""Optional logical shapes/units on fixed numerical BULK payloads.

The existing ABI transport remains an interleaved channels × frames buffer.
Metadata describes that same flattened element sequence; it allocates no
additional memory or scheduling edges. A matrix has row-major logical order.
"""
from __future__ import annotations

import math
import re
from fractions import Fraction
from typing import Any, Callable

PORT_METADATA = ("semantic", "shape", "unit")
SEMANTIC_RANK = {"scalar": 0, "vector": 1, "matrix": 2}
MAX_DIMENSION = 4294967294
_DIMENSION = re.compile(r"(?:param:[A-Za-z][A-Za-z0-9_]*|[1-9][0-9]*)(?:\*(?:param:[A-Za-z][A-Za-z0-9_]*|[1-9][0-9]*))*")


def validate_port_metadata(port: dict[str, Any]) -> None:
    if not any(key in port for key in PORT_METADATA):
        return
    if port.get("type") != "bulk":
        raise ValueError("semantic/shape/unit are only supported on BULK ports")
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
    metadata = {key: port[key] for key in ("semantic", "unit") if key in port}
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
    if payload_count is not None and math.prod(shape) != payload_count:
        raise ValueError(f"shape {shape} contains {math.prod(shape)} elements but BULK payload contains {payload_count}")
    metadata["shape"] = shape
    return metadata
