"""Generated releases expose named entrances without auto-running a target."""

import os
from pathlib import Path
import subprocess
import sys

import pytest

from orpheus_core.compiler import GraphCompiler
from orpheus_core.generator import CodeGenerator
from orpheus_core.project import ProjectLoader
from orpheus_core.registry import Registry
from orpheus_core.subgraph import flatten_project

ROOT = Path(__file__).resolve().parents[2]
EXAMPLE = ROOT / "examples/11_host_multitask/task_release/project.yaml"


@pytest.mark.parametrize("bound", [True, False])
def test_generated_release_entrance_requires_a_user_owned_host(tmp_path, bound):
    registry = Registry([ROOT / "components"])
    registry.scan()
    original = ProjectLoader(registry).load(EXAMPLE)
    if not bound:
        original.task_release_routes = []
    flattened = flatten_project(original, original.registry)
    plan = GraphCompiler(flattened.registry).compile(flattened, backend="generated")
    CodeGenerator(flattened.registry, ROOT).generate(plan, tmp_path)
    assert bool(plan.task_release_routes) == bound
    assert len(plan.task_release_targets) == 1
    route_header = tmp_path / "include/orpheus_task_release.h"
    assert route_header.exists() == bound
    assert (tmp_path / "include/orpheus_task_release_host.h").exists() == bound
    assert "process:release_adapter_required" in (tmp_path / "src/orpheus_graph.c").read_text(encoding="utf-8")
    assert "require a platform adapter" in (tmp_path / "src/host_cli.c").read_text(encoding="utf-8")
    if bound:
        route, = plan.task_release_routes
        code = route_header.read_text(encoding="utf-8")
        assert '"analysis_release"' in code and '8u, 7u, 48000u, 24u, 192u' in code
        for side in ("source_task", "target_task"):
            assert f"orpheus_generated_process_task_{route[side]}" in code


def test_generated_proof_runner_preserves_existing_output(tmp_path):
    owned = tmp_path / "src"
    owned.mkdir()
    saved = owned / "host.c"
    saved.write_bytes(b"// User platform adapter")
    runner = ROOT / "scripts/run_example_task_release.py"
    occupied = subprocess.run([sys.executable, str(runner), "--output", str(tmp_path)],
                              cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
    assert occupied.returncode != 0 and "new or an empty directory" in occupied.stderr
    assert saved.read_bytes() == b"// User platform adapter"
    reserved = ROOT / "workspace" / "never_create_this_fixture"
    refused = subprocess.run([sys.executable, str(runner), "--output", str(reserved)],
                             cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
    assert refused.returncode != 0 and "workspace/examples" in refused.stderr
    assert not reserved.exists()


@pytest.mark.skipif(sys.platform != "win32" or os.environ.get("ORPHEUS_TEST_GENERATED_RELEASE") != "1",
                    reason="requires configured Windows MSVC/Ninja generated-example toolchain")
def test_generated_release_private_adapters_native(tmp_path):
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts/run_example_task_release.py"), "--output", str(tmp_path)],
        cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "distinct Windows worker" in result.stdout
    assert "one graph, two adapters, matching digest" in result.stdout


@pytest.mark.skipif(sys.platform != "win32" or os.environ.get("ORPHEUS_TEST_GENERATED_RELEASE") != "1",
                    reason="requires configured Windows MSVC/Ninja generated-example toolchain")
def test_generated_file_and_device_input_release_native():
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts/run_task_release_capture.py")], cwd=ROOT,
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "WAV: 3 full blocks, 7 real tail frames held" in result.stdout
    assert "device exact callback reblocking: 3 full blocks, 5 pending" in result.stdout
    assert "MP3:" in result.stdout
