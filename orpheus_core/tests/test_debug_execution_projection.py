"""Planned dispatch is compact, ordered, and not a runtime promise."""

import json
from types import SimpleNamespace

from orpheus_core.server.debug_session import _execution_projection


def test_dispatch_keeps_order_ports_cadence_and_fallback_without_private_fields():
    plan = SimpleNamespace(entry_nodes=["source"], execution_order=[],
                           node_configs={"source": {}, "z": {}, "a": {}, "fixed": {}},
                           call_graph={"source": [
                               dict(node="z", source_interface="control", target_interface="value",
                                    output_port=2, input_port=0, every=1, phase=0,
                                    file_path="example.private"),
                               dict(node="a", every=2, phase=1),
                               dict(node="fixed", every=1, phase=0),
                           ], "z": []})
    result = _execution_projection(plan)
    assert result["entry_nodes"] == ["source"]
    assert result["execution_order"] == ["source", "z", "a", "fixed"]
    arcs = result["call_graph"]["source"]
    assert [arc["node"] for arc in arcs] == ["z", "a", "fixed"]
    assert arcs[0] == dict(node="z", source_interface="control", target_interface="value",
                           output_port=2, input_port=0, every=1, phase=0, conditional=True)
    assert (arcs[1]["every"], arcs[1]["phase"], arcs[1]["conditional"]) == (2, 1, True)
    assert arcs[2]["conditional"] is False and arcs[2]["source_interface"] is None
    assert "z" not in result["call_graph"] and result["truncated"] is False
    assert "example.private" not in json.dumps(result)


def test_explicit_order_and_metadata_limit_do_not_rename_nodes():
    oversized = "x" * 256
    long_port = "界" * 80
    edges = [dict(node="end", every=1, phase=0, source_interface=long_port,
                  target_interface=long_port, output_port=1, input_port=0)] * 5000
    plan = SimpleNamespace(entry_nodes=["start"], execution_order=["end", oversized, "start"],
                           node_configs={}, call_graph={"start": edges})
    result = _execution_projection(plan)
    assert result["execution_order"] == ["end", "start"]
    assert result["truncated"] is True
    assert len(json.dumps(result, ensure_ascii=False, separators=(",", ":")).encode("utf-8")) <= 512 * 1024
    assert 0 < len(result["call_graph"]["start"]) < len(edges)
