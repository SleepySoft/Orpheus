import copy
import json
import struct
import zlib

import pytest

from orpheus_core.tuning_package import (
    HEADER, MAGIC, TuningPackageError, compose_packages, decode_package,
    encode_binary, encode_json, parse_package, select_groups,
)


def specimen():
    types = [("f32", 0.1), ("i32", -2147483648), ("u32", 4294967295),
             ("f64", -0.0), ("i64", -9223372036854775808),
             ("u64", 18446744073709551615), ("bool", True)]
    return {
        "version": 1,
        "compatibility": {"graph_sha256": "ab" * 32, "plan_sha256": "cd" * 32,
                          "id_map_sha256": "ef" * 32},
        "groups": [{
            "id": "cabin", "name": "调音", "metadata": {"labels": ["test", {"v": 3}]},
            "entries": [
                {"instance_path": ["sub", "gain"], "slot": t, "dtype": t,
                 "shape": [], "value": v} for t, v in types
            ] + [{"instance_path": ["sub", "filter"], "slot": "coefficients",
                  "dtype": "f32", "shape": [3], "value": [0.5, -0.25, 0.125]}],
        }]
    }


def test_roundtrip_and_determinism():
    package = parse_package(specimen())
    assert decode_package(encode_json(package)) == package
    binary = encode_binary(package)
    assert decode_package(binary) == package
    assert encode_binary(decode_package(binary)) == binary
    assert encode_json(decode_package(binary)) == encode_json(package)
    assert package.groups[0].entries[0].value == struct.unpack("<f", struct.pack("<f", 0.1))[0]
    assert struct.pack("<d", package.groups[0].entries[3].value) == struct.pack("<d", -0.0)
    with pytest.raises(TypeError):
        package.groups[0].metadata["x"] = 1
    with pytest.raises(TypeError):
        package.groups[0].metadata["labels"][1]["v"] = 2


def test_golden_little_endian_fixture():
    obj = specimen()
    obj["compatibility"] = {"graph_sha256": "00" * 32}
    obj["groups"] = [{"id": "A", "name": "a", "metadata": {},
                      "entries": [{"instance_path": ["n"], "slot": "x",
                                   "dtype": "i32", "shape": [], "value": -2}]}]
    lp = lambda v: struct.pack("<I", len(v)) + v
    payload = (bytes(32) + b"\x00" + struct.pack("<I", 1)
               + lp(b"A") + lp(b"a") + lp(b"{}") + struct.pack("<I", 1)
               + struct.pack("<I", 1) + lp(b"n") + lp(b"x")
               + b"\x02\x00" + struct.pack("<i", -2))
    expected = struct.pack("<8sHHII", MAGIC, 1, 0, len(payload), zlib.crc32(payload)) + payload
    assert encode_binary(parse_package(obj)) == expected
    assert decode_package(expected).to_dict() == obj


def test_alternatives_and_composition():
    obj = specimen()
    alt = copy.deepcopy(obj["groups"][0])
    alt["id"] = "sport"
    alt["entries"][0]["value"] = 0.2
    one = parse_package(obj)
    two = parse_package({**obj, "groups": [alt]})
    combined = compose_packages([one, two])
    assert len(decode_package(encode_binary(combined)).groups) == 2
    assert select_groups(combined, ["sport"]) == two
    with pytest.raises(TuningPackageError, match="overlapping"):
        select_groups(combined)
    with pytest.raises(TuningPackageError):
        select_groups(combined, ["unknown"])
    with pytest.raises(TuningPackageError):
        compose_packages([one, one])
    mismatched = copy.deepcopy(obj)
    mismatched["compatibility"]["graph_sha256"] = "00" * 32
    with pytest.raises(TuningPackageError, match="compatibility"):
        compose_packages([one, parse_package(mismatched)])


@pytest.mark.parametrize("field,value", [
    ("dtype", "pointer"), ("value", float("nan")), ("value", 1e100),
    ("value", True), ("shape", [2]), ("shape", [0]), ("shape", [True]),
    ("shape", [1, 1]), ("slot", ""), ("slot", "x\x00y"),
    ("instance_path", []), ("instance_path", [""]),
])
def test_invalid_entries(field, value):
    obj = specimen()
    obj["groups"][0]["entries"][0][field] = value
    with pytest.raises(TuningPackageError):
        parse_package(obj)


def test_duplicate_target_keys():
    obj = specimen()
    obj["groups"][0]["entries"].append(copy.deepcopy(obj["groups"][0]["entries"][0]))
    with pytest.raises(TuningPackageError, match="duplicate target"):
        parse_package(obj)
    with pytest.raises(TuningPackageError, match="duplicate JSON key"):
        decode_package(b'{"version":1,"version":1}')


def test_numeric_integer_and_bool_strictness():
    obj = specimen()
    for ordinal, value in [(1, 2147483648), (2, -1), (4, 1.2), (5, 2**64), (6, 1)]:
        altered = copy.deepcopy(obj)
        altered["groups"][0]["entries"][ordinal]["value"] = value
        with pytest.raises(TuningPackageError):
            parse_package(altered)


def reframe(payload, version=1, flags=0):
    return HEADER.pack(MAGIC, version, flags, len(payload), zlib.crc32(payload)) + payload


def test_binary_fail_closed():
    payload = encode_binary(parse_package(specimen()))
    for invalid in (payload[:-1], payload + b"!", payload[:25] + bytes([payload[25] ^ 1]) + payload[26:],
                    reframe(payload[HEADER.size:], version=2), reframe(payload[HEADER.size:], flags=1),
                    reframe(payload[HEADER.size:] + b"\x00"), reframe(payload[HEADER.size:-1])):
        with pytest.raises(TuningPackageError):
            decode_package(invalid)


def test_binary_invalid_bool_even_with_valid_crc():
    obj = specimen()
    obj["groups"][0]["entries"] = [obj["groups"][0]["entries"][6]]
    raw = encode_binary(parse_package(obj))
    with pytest.raises(TuningPackageError, match="boolean"):
        decode_package(reframe(raw[HEADER.size:-1] + b"\x02"))


def test_json_rejects_nonfinite_and_unknown_fields():
    obj = specimen()
    obj["unknown"] = 1
    with pytest.raises(TuningPackageError):
        decode_package(json.dumps(obj).encode())
    with pytest.raises(TuningPackageError, match="non-finite"):
        decode_package(b'{"x":NaN}')
