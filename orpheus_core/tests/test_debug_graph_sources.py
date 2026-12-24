"""Original-graph source adapters execute native components without opening devices."""
import math
import os
from pathlib import Path
import shutil
import time

from fastapi import HTTPException
import pytest

from orpheus_core.project import ProjectLoader
from orpheus_core.registry import Registry
from orpheus_core.server.debug_session import _compile, _Host
from orpheus_core.server.debug_workspace import native_source, workspace_debug_source_kind


ROOT = Path(__file__).resolve().parents[2]
CASES = {
    "constant_source": ({"channels": 2, "value": -0.125}, "native_generator"),
    "sweep_gen": ({"channels": 2, "duration_s": 0.1}, "native_generator"),
    "buffer_source": ({"channels": 2}, "synthetic_injection"),
    "mp3_in": ({"channels": 2, "file_path": "input.mp3"}, "file"),
}


def _fixture(tmp_path, component, *, invalid_file=False):
    component_root = tmp_path / "components/orpheus/builtin"
    for name in (component, "null_sink"):
        shutil.copytree(ROOT / "components/orpheus/builtin" / name, component_root / name)
    workspace = tmp_path / "workspace/debug_sources_input"
    workspace.mkdir(parents=True)
    registry = Registry([tmp_path / "components"])
    registry.scan()
    params, _ = CASES[component]
    if component == "mp3_in":
        shutil.copyfile(ROOT / "examples/test_input.mp3",
                        (tmp_path if invalid_file else workspace) / "input.mp3")
        if invalid_file:
            params = {**params, "file_path": str(tmp_path / "input.mp3")}
    project = ProjectLoader(registry, package_root=tmp_path / "workspace").load_document({
        "version": "0.1.0", "metadata": {"name": "source debug fixture"}, "sample_rate": 48000,
        "block_size": 31, "flow_mode": "task_sequence",
        "graph": {
            "nodes": [
                {"id": "source", "component": "orpheus.builtin." + component, "params": params},
                {"id": "sink", "component": "orpheus.builtin.null_sink", "params": {"channels": 2}},
            ],
            "connections": [{"from": "source:out", "to": "sink:in"}],
        },
    }, workspace / "project.yaml")
    return project, registry


@pytest.mark.parametrize("component", CASES)
def test_workspace_source_plan_and_mode(tmp_path, component):
    project, registry = _fixture(tmp_path, component)
    plan, layout, paths = _compile(tmp_path, project, registry, 1, "graph")
    assert not layout and list(paths["source"]) == ["source"] and native_source(plan) == "workspace-graph"
    assert plan.entry_nodes == ["source"]
    assert workspace_debug_source_kind(plan.node_configs["source"]["component"]) == CASES[component][1]


def test_workspace_mp3_asset_cannot_escape_project(tmp_path):
    project, registry = _fixture(tmp_path, "mp3_in", invalid_file=True)
    with pytest.raises(HTTPException) as exc:
        _compile(tmp_path, project, registry, 1, "graph")
    assert exc.value.status_code == 400 and "MP3" in exc.value.detail


@pytest.mark.skipif(os.environ.get("ORPHEUS_TEST_DEBUG_SOURCES") != "1",
                    reason="configure and build the native debug_host + built-in source libraries first")
@pytest.mark.parametrize("component", CASES)
def test_native_workspace_source_keeps_original_node_and_steps(tmp_path, component):
    project, registry = _fixture(tmp_path, component)
    plan, _, _ = _compile(tmp_path, project, registry, 1, "graph")
    suffix = ".exe" if os.name == "nt" else ""
    host = _Host(ROOT / "build" / ("orpheus_debug_host" + suffix), ROOT / "build/components",
                 plan, "workspace-graph", 1, False)
    try:
        opened = host.request({"op": "status"})
        assert opened["state"] == "READY_PAUSED" and opened["source"] == "graph"
        assert host.request({"op": "watch", "node": "source", "port": "out"})["ok"]
        assert host.request({"op": "breakpoint", "node": "source", "kind": "PUBLISH", "port": "out"})["ok"]
        assert host.request({"op": "start"})["ok"]

        def until(predicate):
            start = time.monotonic()
            while time.monotonic() - start < 8:
                status = host.request({"op": "status"})
                if predicate(status):
                    return status
                time.sleep(0.01)
            pytest.fail(str(status))

        seen = 0
        for beginning in (0, 31):
            published = until(lambda s: s["state"] == "PAUSED" and s["pause_id"] != seen
                              and s["current"]["node"] == "source" and s["current"]["kind"] == "PUBLISH")
            seen = published["pause_id"]
            assert not published["terminal"] and published["next_source_frame"] == beginning + 31
            event = published["current"]
            point = next(p for p in event["inspection"]["outputs"] if p["port"] == "out")
            data = host.request({"op": "snapshot", "snapshot_id": point["snapshot_id"], "run_id": published["run_id"]})["snapshot"]
            assert data["status"] == "ok" and data["channels"] == 2 and data["valid_frames"] == 31
            assert all(math.isfinite(x) for x in data["samples"])
            if component == "buffer_source":
                assert data["samples"] == [(f + 17*c - 512) / 1024
                                           for f in range(beginning, beginning + 31) for c in range(2)]
            if component == "constant_source":
                assert data["samples"] == [-0.125] * 62
            if component == "sweep_gen":
                assert any(data["samples"])
            if not beginning:
                assert host.request({"op": "continue", "run_id": published["run_id"], "pause_id": seen})["ok"]
        if component == "mp3_in":
            assert opened["decoded_source_frames"] == 96000
            assert opened["source_window_frames"] == 95976 and opened["decoded_short_tail_frames"] == 24
        if component == "sweep_gen":
            assert 4700 <= opened["source_window_frames"] <= 4800
        assert host.request({"op": "breakpoint", "node": "", "kind": "", "port": ""})["ok"]
        assert host.request({"op": "continue", "run_id": published["run_id"], "pause_id": seen})["ok"]
        finish = until(lambda s: s["terminal"])
        assert finish["reason"] == "END" and finish["next_source_frame"] == opened["source_window_frames"]
        assert host.request({"op": "stop"})["state"] == "STOPPED"
    finally:
        host.dispose(graceful=False)
