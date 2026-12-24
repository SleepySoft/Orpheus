"""Independent acceptance checks for compile conditions and portable tuning.

Use the real crossover project schema and compiler rather than test-only
mock plans. The unfiltered source always keeps both alternative branches.
"""
from copy import deepcopy
from pathlib import Path
import pytest
import yaml

from orpheus_core.compiler import CompileError, GraphCompiler
from orpheus_core.project import ProjectLoader
from orpheus_core.registry import Registry
from orpheus_core.tuning_import import inspect_model, preflight, startup_plan, bind_package
from orpheus_core.tuning_package import parse_package, encode_binary, decode_package
from orpheus_core.subgraph import flatten_project_with_sources

ROOT = Path(__file__).resolve().parents[2]
SAMPLE = ROOT / "examples/04_speaker_management/recipe_crossover_lr4.yaml"


def _slot(binding, node, name):
    return next(row for row in binding.slots
                if row["instance_path"] == [node] and row["slot"] == name)


def _entry(binding, node, name, value):
    slot = _slot(binding, node, name)
    return dict(instance_path=[node], slot=name, value=value,
                dtype=slot["dtype"], shape=slot["shape"])


@pytest.fixture
def conditional_project(tmp_path):
    registry = Registry([ROOT / "components"])
    registry.scan()
    document = yaml.safe_load(SAMPLE.read_text(encoding="utf-8"))
    document.update(
        compile_macros={"TEST": {}},
        compile_configs={
            "production": {"defines": []},
            "bench": {"defines": ["TEST"]},
        },
        active_compile_config="production",
    )
    nodes = document["graph"]["nodes"]
    original = next(node for node in nodes if node["id"] == "peq")
    alternate = deepcopy(original)
    original["compile_condition"] = "!TEST"
    alternate.update(id="peq_test", compile_condition="TEST")
    nodes[2:2] = [
        {"id": "test_gain", "component": "orpheus.builtin.gain",
         "compile_condition": "TEST",
         "params": {"channels": 2, "gain_mode": 1, "gain_linear": 1.0}},
        alternate,
    ]
    document["graph"]["connections"].extend([
        {"from": "source:out", "to": "test_gain:in"},
        {"from": "test_gain:out", "to": "peq_test:in"},
        {"from": "peq_test:out", "to": "split:in"},
    ])
    path = tmp_path / "project.yaml"

    def load(config="production", *, graph=None):
        candidate = deepcopy(document if graph is None else graph)
        candidate["active_compile_config"] = config
        path.write_text(yaml.safe_dump(candidate, allow_unicode=True), encoding="utf-8")
        return ProjectLoader(registry).load(path), path.read_bytes()

    return registry, document, load, path


def test_compile_selection_preserves_ordinary_graph_and_matches_original(conditional_project):
    registry, source, load, path = conditional_project
    baseline = inspect_model(ProjectLoader(registry).load(SAMPLE), registry)
    production, source_bytes = load()
    compiled = inspect_model(production, registry)
    assert compiled.plan.execution_order == baseline.plan.execution_order
    assert compiled.plan.id_map == baseline.plan.id_map
    assert getattr(baseline.plan, "compile_selection", None) is None
    assert compiled.plan.compile_selection["name"] == "production"
    assert compiled.plan.compile_selection["defines"] == []
    assert {"test_gain", "peq_test"} <= production.graph.nodes.keys()
    assert "test_gain" not in compiled.plan.node_configs and "peq_test" not in compiled.plan.node_configs
    assert path.read_bytes() == source_bytes

    # Both backends must filter the same original graph before allocating IDs.
    bench, source_bytes = load("bench")
    dynamic = inspect_model(bench, registry, backend="dynamic")
    generated = inspect_model(bench, registry, backend="generated")
    assert dynamic.plan.compile_selection["defines"] == ["TEST"]
    assert dynamic.plan.execution_order == generated.plan.execution_order
    assert set(dynamic.plan.node_configs) == set(generated.plan.node_configs)
    assert "peq" not in dynamic.plan.node_configs
    assert "peq" not in {row["node"] for row in dynamic.plan.id_map}
    assert "peq" not in {row["node"] for row in generated.plan.id_map}
    assert {"test_gain", "peq_test", "lr4"} <= dynamic.plan.node_configs.keys()
    assert "peq" in bench.graph.nodes and "peq_test" in bench.graph.nodes
    assert path.read_bytes() == source_bytes


def test_portable_fragment_across_macro_selection_rebinds_surviving_id(conditional_project):
    registry, source, load, path = conditional_project
    production, _ = load()
    before = inspect_model(production, registry)
    package = parse_package(dict(version=1, compatibility=before.compatibility, groups=[
        dict(id="partial", name="Partial across macros", metadata={}, entries=[
            _entry(before, "peq", "processing_enabled", 0),
            _entry(before, "lr4", "processing_enabled", 0),
        ])
    ]))
    portable = encode_binary(package)

    bench, original = load("bench")
    after = inspect_model(bench, registry)
    assert before.compatibility != after.compatibility
    assert _slot(before, "lr4", "processing_enabled")["data_id"] != _slot(after, "lr4", "processing_enabled")["data_id"]

    report = preflight(after, portable)
    assert report["match"]["file_only"] == 1
    assert report["match"]["matched"] == 1
    assert report["match"]["incompatible"] == 0
    (operation,) = report["operations"]
    assert operation["node"] == "lr4"
    assert operation["data_id"] == _slot(after, "lr4", "processing_enabled")["data_id"]
    rebound = bind_package(package, report)
    (entry,) = rebound.groups[0].entries
    assert entry.instance_path == ("lr4",)
    assert entry.value == 0
    applied = startup_plan(after, report)
    assert applied.compile_selection == after.plan.compile_selection
    assert applied.node_configs["lr4"]["params"]["processing_enabled"] == 0
    assert applied.node_configs["peq_test"]["params"]["processing_enabled"] == 1
    assert after.plan.node_configs["lr4"]["params"]["processing_enabled"] == 1
    assert encode_binary(package) == portable and len(decode_package(portable).groups[0].entries) == 2
    assert path.read_bytes() == original


def test_same_macro_selecting_two_writers_is_rejected_at_compile(conditional_project):
    registry, document, load, _ = conditional_project
    for node in document["graph"]["nodes"]:
        if node["id"] == "peq":
            node["compile_condition"] = "TEST"
    # Now both PEQ variants attempt to drive split:in in the bench configuration.
    with pytest.raises((CompileError, ValueError)):
        project, _ = load("bench", graph=document)
        flat, _ = flatten_project_with_sources(project, registry)
        GraphCompiler(registry).compile(flat)



def test_observation_targets_follow_effective_macro_graph_and_reject_stale_selection(conditional_project):
    from orpheus_core.server.observation import observation_identity, observation_targets, validate_observation

    registry, source, load, _ = conditional_project
    production, _ = load()
    before = inspect_model(production, registry)
    bench, _ = load("bench")
    after = inspect_model(bench, registry)

    def published(plan):
        return {(row["node"], row["kind"], row["name"])
                for row in observation_targets(plan)}

    old = published(before.plan)
    new = published(after.plan)
    assert ("peq", "output", "out") in old and ("peq", "output", "out") not in new
    assert ("peq_test", "output", "out") in new and ("peq_test", "output", "out") not in old

    request = {
        "schema": 1,
        "revision": "same-editor-revision",
        "duration_seconds": 60,
        "tracks": [{"node": "lr4", "kind": "output", "name": "out",
                    "mode": "publication", "every": 8}],
    }
    accepted = validate_observation(after.plan, request, revision="same-editor-revision")
    assert accepted["duration_frames"] == 60 * after.plan.sample_rate
    assert accepted["tracks"][0] == request["tracks"][0]

    with pytest.raises(ValueError, match="Unknown or incompatible"):
        validate_observation(after.plan, {**request, "tracks": [
            {"node": "peq", "kind": "output", "name": "out", "mode": "publication"}
        ]}, revision="same-editor-revision")

    with pytest.raises(ValueError, match="Unknown or incompatible"):
        validate_observation(after.plan, {**request, "tracks": [
            {"node": "lr4", "kind": "output", "name": "does_not_exist", "mode": "publication"}
        ]}, revision="same-editor-revision")

    assert before.plan.bridge_identity != after.plan.bridge_identity
    with pytest.raises(ValueError, match="Compiled model changed"):
        validate_observation(after.plan, {**request, "plan_identity": observation_identity(before.plan)},
                             revision="same-editor-revision")
