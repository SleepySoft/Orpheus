"""Regression: writable DSL readback and real EHC paced Bridge control.

The native integration test is opt-in: ORPHEUS_EHC_LIVE_TEST=1.
It builds a fresh public-only checkout under pytest tmp_path and leaves the
developer's running server, workspace and normal build untouched.
"""
import copy
import json
import math
import os
import shutil
import statistics
import time
from pathlib import Path

import pytest
import yaml

from editor_client import EditorClient
from orpheus_core.component_codegen import check_generated
from orpheus_core.component_definition import normalize_component_definition
from orpheus_core.compiler import GraphCompiler
from orpheus_core.parameter_catalog import kind_of, id_kind_of
from orpheus_core.project import ProjectLoader
from orpheus_core.registry import Registry
from orpheus_core.server.app import create_app
from orpheus_core.subgraph import flatten_project

ROOT = Path(__file__).resolve().parents[2]
EXAMPLE = ROOT / "examples/19_ehc_learning"


def test_declarative_readback_is_not_readonly():
    raw = yaml.safe_load((ROOT / "components/orpheus/builtin/scalar_source/component.yaml").read_text(encoding="utf8"))
    entry = raw["interfaces"]["value"]
    assert entry["readback"] is True and "kind" not in entry
    normalized = normalize_component_definition(raw)["parameters"][0]
    assert normalized["kind"] == "setting"
    assert id_kind_of(normalized) == "RTC"
    # The existing legacy, non-DSL parameters inference is intentionally unchanged.
    assert kind_of({"type": "float", "readback": True}) == "probe"
    assert id_kind_of({"type": "float", "readback": True}) == "PROBE"
    for access in ({"kind": "probe", "access": "read", "persistent": False},
                   {"access": "read"}, {"readonly": True}):
        readonly = copy.deepcopy(raw)
        readonly["interfaces"]["value"].update(access)
        p = normalize_component_definition(readonly)["parameters"][0]
        assert kind_of(p) == "probe"
    for patch in ({"persistent": True}, {"kind": "setting"}, {"access": "read_write"}):
        explicitly_writable = copy.deepcopy(raw)
        explicitly_writable["interfaces"]["value"].update(patch)
        p = normalize_component_definition(explicitly_writable)["parameters"][0]
        assert id_kind_of(p) == "RTC"
    restart = copy.deepcopy(raw)
    restart["interfaces"]["value"]["update_policy"] = "restart_required"
    p = normalize_component_definition(restart)["parameters"][0]
    assert id_kind_of(p) == "TUNE"


def _live_doc():
    d = yaml.safe_load((EXAMPLE / "project.yaml").read_text(encoding="utf8"))
    d["active_environment"] = next(name for name, path in d["environment_files"].items()
                                   if path.endswith("realtime_850.yaml"))
    return d


def test_ehc_live_control_ids_match_shell_registration():
    registry = Registry([ROOT / "components"]); registry.scan()
    project = ProjectLoader(registry).load_document(_live_doc(), EXAMPLE / "project.yaml")
    plan = GraphCompiler(project.registry or registry).compile(flatten_project(project), backend="dynamic")
    ids = {(e["node"], e["key"]): e for e in plan.id_map}
    for node, key in (("anc__weights", "learning_enabled"), ("anc__weights", "step_size"),
                      ("rpm", "value"), ("secondary_gain", "gain"), ("anc__demod", "cutoff_hz")):
        assert ids[node, key]["kind"] == "RTC"
        assert ids[node, key]["id"] >> 28 == 0
    learning = ids["anc__weights", "learning_enabled"]
    alias = next(a for a in plan.parameter_aliases if (a["node"], a["key"]) == ("anc", "learning"))
    assert alias == {"node": "anc", "key": "learning", "target_node": "anc__weights",
                     "target_key": "learning_enabled", "id": learning["id"], "writable": True}
    assert ("anc", "learning") not in ids
    assert ids["anc__weights", "weight_norm"]["kind"] == "PROBE"
    assert ids["mic_waveform", "waveform"]["kind"] == "PROBE"
    from orpheus_core.tuning_import import inspect_model
    binding = inspect_model(project, project.registry or registry, backend="dynamic", compiled_plan=plan)
    original_identity = dict(plan.bridge_identity)
    plan.execution_environment = "Renamed display environment"
    plan.execution_project_revision = '"test-revision"'
    renamed = inspect_model(project, project.registry or registry, backend="dynamic", compiled_plan=plan)
    assert renamed.compatibility == binding.compatibility
    assert plan.bridge_identity == original_identity
    for cname in ("scalar_source", "harmonic_weight_lms", "linear_gain", "iq_demodulator",
                  "projected_nlms_weights", "white_noise"):
        check_generated(registry.get("orpheus.builtin." + cname).manifest_path)


def test_server_compile_reports_selected_environment_not_native_identity(tmp_path):
    # Public examples, isolated manager/project files. No native build needed.
    dest = tmp_path / "public"
    shutil.copytree(ROOT / "components", dest / "components",
                    ignore=shutil.ignore_patterns("build", "__pycache__"))
    example = dest / "examples/19_ehc_learning"
    shutil.copytree(EXAMPLE, example, ignore=shutil.ignore_patterns("*.plan.json", "__pycache__"))

    def ok(response):
        assert response.is_success, response.text
        return response.json()

    doc = yaml.safe_load((EXAMPLE / "project.yaml").read_text(encoding="utf8"))
    matched = next(n for n, p in doc["environment_files"].items() if p.endswith("matched_3000.yaml"))
    realtime = next(n for n, p in doc["environment_files"].items() if p.endswith("realtime_850.yaml"))
    with EditorClient(create_app(dest)) as client:
        for i, (name, seconds) in enumerate(((matched, 6), (realtime, 300))):
            (example / "project.yaml").write_text(
                yaml.safe_dump({**doc, "active_environment": name}, allow_unicode=True, sort_keys=False),
                encoding="utf8",
            )
            project = f"environment_{i}"
            ok(client.post("/api/projects", json={"name": project, "from_example": "19_ehc_learning"}))
            assert ok(client.get(f"/api/projects/{project}"))["active_environment"] == name
            for backend in ("dynamic", "generated"):
                response = ok(client.post(f"/api/projects/{project}/compile", params={"backend": backend}))
                plan = json.loads(Path(response["plan_path"]).read_text(encoding="utf8"))
                assert response["execution_environment"] == plan["execution_environment"] == name
                assert response["execution_project_revision"] == plan["execution_project_revision"] == client.get(f"/api/projects/{project}").headers["ETag"]
                assert plan["duration_frames"] == seconds * 48000

        # Legacy graph without Environment must report null rather than invent
        # a display name. Create directly in this isolated root.
        legacy = dest / "workspace/legacy"
        legacy.mkdir()
        (legacy / "project.yaml").write_text(yaml.safe_dump({
            "version": "0.1.0", "sample_rate": 48000, "block_size": 24,
            "flow_mode": "task_sequence",
            "graph": {"nodes": [
                {"id": "source", "component": "orpheus.builtin.signal_gen", "params": {"channels": 1}},
                {"id": "sink", "component": "orpheus.builtin.null_sink", "params": {"channels": 1}},
            ], "connections": [{"from": "source:out", "to": "sink:in"}]},
        }), encoding="utf8")
        response = ok(client.post("/api/projects/legacy/compile", params={"backend": "dynamic"}))
        assert response["execution_environment"] is None
        assert json.loads(Path(response["plan_path"]).read_text(encoding="utf8"))["execution_environment"] is None


@pytest.mark.skipif(os.environ.get("ORPHEUS_EHC_LIVE_TEST") != "1",
                    reason="opt-in fresh native build and wall-clock paced run")
def test_ehc_real_paced_live_api(tmp_path):
    # A fresh source checkout and native build, not prewired fixture host mocks.
    dest = tmp_path / "public"
    dest.mkdir()
    shutil.copy2(ROOT / "CMakeLists.txt", dest)
    for folder in ("cmake", "orpheus_abi", "orpheus_runtime", "components", "third_party", "tests"):
        shutil.copytree(ROOT / folder, dest / folder,
                        ignore=shutil.ignore_patterns("build", "__pycache__"))
    shutil.copytree(ROOT / "orpheus_core/orpheus_core", dest / "orpheus_core/orpheus_core",
                    ignore=shutil.ignore_patterns("__pycache__"))
    example = dest / "examples/19_ehc_learning"
    shutil.copytree(EXAMPLE, example, ignore=shutil.ignore_patterns("build", "*.plan.json", "__pycache__"))
    (example / "project.yaml").write_text(yaml.safe_dump(_live_doc(), allow_unicode=True, sort_keys=False),
                                          encoding="utf8")

    def ok(response):
        assert response.is_success, response.text
        return response.json()

    def rms(a):
        return math.sqrt(statistics.fmean(x*x for x in a))

    def chronology_error(values, freq):
        # Numerical recurrence of a continuous sampled sinusoid (cos/sin
        # mixture of arbitrary phase), verifies ordering within each 85ms window.
        a = 2 * math.cos(2 * math.pi * freq / 12000)
        return max(abs(values[i] - a*values[i-1] + values[i-2]) for i in range(2, len(values)))

    with EditorClient(create_app(dest)) as client:
        base = "/api/projects/live"
        ok(client.post("/api/projects", json={"name": "live", "from_example": "19_ehc_learning"}))
        compiled = ok(client.post(base + "/compile", params={"backend": "dynamic"}))
        plan = json.loads(Path(compiled["plan_path"]).read_text(encoding="utf8"))
        assert plan["duration_frames"] == 14_400_000
        for node in ("dry_waveform", "mic_waveform", "spk_waveform"):
            assert plan["node_configs"][node]["port_signatures"]["in"]["sample_rate"] == 12000
        keys = [("anc__weights", "learning_enabled"), ("anc__weights", "step_size"), ("rpm", "value")]
        ids = {(e["node"], e["key"]): e["id"] for e in plan["id_map"] if e["kind"] == "RTC"}
        initial = ok(client.post(base + "/run", params={"pace": True}))
        assert initial["mode"] == "offline_live"
        execution = initial["execution"]
        active = _live_doc()["active_environment"]
        assert compiled["execution_environment"] == plan["execution_environment"] == active
        assert execution["environment"] == active
        assert execution["project_revision"] == compiled["execution_project_revision"]
        assert execution["mode"] == "offline_live" and execution["planned_frames"] == 14_400_000
        assert execution["sample_rate"] == 48000 and execution["planned_seconds"] == 300
        assert execution["duration_source"] == "plan" and execution["time_cap_seconds"] == 300.5
        assert execution["ended_at"] is None and execution["stop_reason"] is None
        started = time.monotonic()
        print("actual paced PID", initial["pid"], flush=True)

        def status():
            s = ok(client.get(base + "/rt/status"))
            assert s["running"] and s["bridge_ready"], (s["exit_code"], s["logs"][-10:])
            assert s["log_end_seq"] - s["log_start_seq"] == len(s["logs"])
            assert s["execution"]["environment"] == active
            assert s["execution"]["planned_seconds"] == 300
            assert s["execution"]["elapsed_seconds"] >= 0 and s["execution"]["ended_at"] is None
            return s

        live_session_id = status()["session_id"]
        outer_learning = ("anc", "learning")
        ids[outer_learning] = ids[("anc__weights", "learning_enabled")]

        def read(key):
            reply = ok(client.post(base + "/rt/parameters/read", json={
                "session_id": live_session_id, "targets": [{"node": key[0], "key": key[1]}]}))
            entry = reply["entries"][0]
            assert reply["session_id"] == live_session_id and entry["id"] == ids[key]
            assert "error" not in entry
            return entry["value"]

        def read_learning_pair(value):
            reply = ok(client.post(base + "/rt/parameters/read", json={
                "session_id": live_session_id, "targets": [
                    {"node": "anc", "key": "learning"},
                    {"node": "anc__weights", "key": "learning_enabled"}]}))
            assert len(reply["entries"]) == 2
            for entry in reply["entries"]:
                assert entry["id"] == ids[outer_learning] and entry["value"] is value
                assert (entry["canonical_node"], entry["canonical_key"]) == ("anc__weights", "learning_enabled")
            print("same Data ID", ids[outer_learning], "outer and inner", value, flush=True)

        def write(key, value):
            # Name-based UI route, not direct Runtime setter or mock.
            s = status()
            ok(client.post(base + "/rt/param", json={"node": key[0], "param": key[1],
                                                       "value": value, "session_id": s["session_id"]}))
            deadline = time.monotonic() + 4
            while time.monotonic() < deadline:
                actual = read(key)
                if math.isclose(actual, value, abs_tol=1e-6):
                    print("hot readback", key, actual, flush=True)
                    return
                time.sleep(.1)
            pytest.fail(f"write not visible: {key} wanted {value} actual {actual}")

        def capture(label, seconds, until=None):
            deadline = time.monotonic() + seconds
            last = None
            while time.monotonic() < deadline:
                probes = status()["probes"]
                windows = [probes.get(n, {}).get("waveform", []) for n in
                           ("dry_waveform", "mic_waveform", "spk_waveform")]
                if all(len(w) == 1023 for w in windows):
                    weight = probes.get("anc__weights", {})
                    if all(key in weight for key in ("weight_norm", "updates", "effective_mu")):
                        row = (time.monotonic() - started, *map(rms, windows),
                               weight["weight_norm"], weight["updates"], weight["effective_mu"],
                               probes.get("anc__reference", {}).get("frequency_hz"))
                        last = (row, probes, windows)
                        if until and until(row):
                            print(label, row, flush=True)
                            return last
                time.sleep(.3)
            assert last is not None, f"missing native scope data: {label}"
            print(label, last[0], flush=True)
            return last

        learn, step, rpm = keys
        try:
            # Live PID already adopted. A same-project duplicate launch must
            # be rejected before touching its actual host plan or outputs.
            running = status()
            assert running["execution"]["project_revision"] == compiled["execution_project_revision"]
            for operation in ("run", "run-generated", "rt-start", "debug-open"):
                conflict = client.post(base + "/jobs", json={"operation": operation, "pace": True})
                assert conflict.status_code == 409, conflict.text
            assert client.post(base + "/run", params={"pace": True}).status_code == 409
            response = client.get(base)
            wrong_environment = ok(response)
            wrong_environment["active_environment"] = "not-the-running-environment"
            conflict = client.put(base, headers={"If-Match": response.headers["ETag"]},
                                  json=wrong_environment)
            assert conflict.status_code == 409, conflict.text
            assert client.delete(base).status_code == 409
            assert status()["pid"] == initial["pid"]
            assert client.post(base + "/rt/parameters/read", json={
                "session_id": "stale", "targets": [{"node": learn[0], "key": learn[1]}]}).status_code == 409
            assert read(learn) is False
            read_learning_pair(False)
            assert math.isclose(read(step), .002, abs_tol=1e-6) and read(rpm) == 850
            off, probes, waves = capture("disabled startup", 3)
            assert off[1] > .07 and abs(off[1] - off[2]) < .008 and off[3] < 1e-6
            assert off[5] == 0
            assert chronology_error(waves[0], 850*2/60) < 5e-5
            assert len(probes["mic_spectrum"]["spectrum"]) == 1023

            write(outer_learning, True)
            read_learning_pair(True)
            write(learn, False)
            read_learning_pair(False)
            write(outer_learning, True)
            read_learning_pair(True)
            learned, _, _ = capture("live convergence", 18,
                                     lambda r: r[2] < r[1]*.23 and r[5] > 200)
            assert learned[2] < learned[1]*.23 and learned[5] > 200
            assert learned[4] > .15 and learned[3] > .1

            write(step, 0)
            frozen, _, _ = capture("frozen 1", 2)
            frozen2, _, _ = capture("frozen 2", 2)
            assert frozen[5] == frozen2[5] and abs(frozen[4] - frozen2[4]) < 1e-7

            write(rpm, 1200)
            # UI persists an ordinary hot parameter while running. Save the
            # same selected Environment; do not conflate its new design
            # revision with the original native session launch revision.
            response = client.get(base)
            saved = ok(response)
            next(n for n in saved["graph"]["nodes"] if n["id"] == "rpm")["params"]["value"] = 1200
            updated = ok(client.put(base, headers={"If-Match": response.headers["ETag"]}, json=saved))
            assert updated["revision"] != compiled["execution_project_revision"]
            assert status()["execution"]["project_revision"] == compiled["execution_project_revision"]
            assert read(rpm) == 1200
            shifted, _, waves = capture("live RPM 1200", 3)
            assert abs(shifted[7] - 40) < 1e-3 and chronology_error(waves[0], 40) < 5e-5
            write(step, .004)
            relearn, probes, _ = capture("relearn", 12,
                                           lambda r: r[5] > frozen2[5] + 100 and r[2] < r[1]*.25)
            assert relearn[5] > frozen2[5] + 100 and relearn[2] < relearn[1]*.25
            counts = {n: {k: probes[n][k] for k in ("underflows", "overflows")}
                      for n in ("dry_observe_rate", "mic_observe_rate", "spk_observe_rate")}
            assert all(v == 0 for c in counts.values() for v in c.values()), counts
            print("attenuation dB", 20*math.log10(learned[2]/off[2]), "resampling", counts, flush=True)
        finally:
            stopped = ok(client.post(base + "/rt/stop"))
            assert stopped["exit_code"] == 0 and not stopped["running"]
            assert not ok(client.get(base + "/rt/status"))["running"]
            ended = stopped["execution"]
            assert ended["stop_requested"] == ended["stop_reason"] == "user_stop"
            assert ended["ended_at"] >= ended["started_at"] and ended["elapsed_seconds"] > 5
            print("cleanly stopped PID", stopped["pid"], flush=True)

        # Short planned recording completes in the native loop, which stays
        # available until the existing server watchdog asks it to stop. The
        # reported reason must be time_cap, not inferred natural process exit.
        response = client.get(base)
        doc = ok(response)
        clock = next(n for n in doc["graph"]["nodes"] if n["id"] == "clock")
        clock["params"]["duration_s"] = 1
        # Explicit Stop releases the environment guard, so the user may
        # rename the selected environment and launch it again.
        doc["active_environment"] = "short-restart-after-stop"
        ok(client.put(base, headers={"If-Match": response.headers["ETag"]}, json=doc))
        launch = ok(client.post(base + "/run", params={"pace": True}))
        assert launch["execution"]["environment"] == "short-restart-after-stop"
        assert launch["execution"]["planned_frames"] == 48000
        assert launch["execution"]["time_cap_seconds"] == 1.5
        deadline = time.monotonic() + 5
        while True:
            final = ok(client.get(base + "/rt/status"))
            if not final["running"]:
                break
            assert time.monotonic() < deadline
            time.sleep(.1)
        assert final["exit_code"] == 0
        ending = final["execution"]
        assert ending["stop_reason"] == ending["stop_requested"] == "time_cap"
        assert 1 <= ending["elapsed_seconds"] < 6
        assert ending["ended_at"] is not None

        # A second named Environment compiled/launched in the same public
        # isolated server must report its own selection, not the previous
        # session's name. This also covers the legacy WAV-recording graph.
        matched_doc = _live_doc()
        matched = next(name for name, path in matched_doc["environment_files"].items()
                       if path.endswith("matched_3000.yaml"))
        matched_doc["active_environment"] = matched
        (example / "project.yaml").write_text(yaml.safe_dump(matched_doc, allow_unicode=True, sort_keys=False),
                                              encoding="utf8")
        ok(client.post("/api/projects", json={"name": "matched", "from_example": "19_ehc_learning"}))
        base = "/api/projects/matched"
        job = ok(client.post(base + "/jobs", json={"operation": "run", "pace": True}))["job_id"]
        deadline = time.monotonic() + 180
        while True:
            state = ok(client.get("/api/jobs/" + job))
            if state["state"] != "running":
                break
            assert time.monotonic() < deadline
            time.sleep(.25)
        assert state["state"] == "done", state
        other = state["result"]["execution"]
        try:
            assert other["environment"] == matched and other["planned_seconds"] == 6
            live = ok(client.get(base + "/rt/status"))
            assert live["running"] and live["execution"]["environment"] == matched
        finally:
            stop = ok(client.post(base + "/rt/stop"))
            assert stop["exit_code"] == 0 and stop["execution"]["environment"] == matched
        print("matched actual JOB environment", other["environment"], flush=True)


        # Two nested mapping levels, two instances, actual native host.
        fixture = dest / "examples/alias_fixture"
        fixture.mkdir()
        tick = lambda target: {"id": "tick", "direction": "input", "type": "trigger", "maps_to": target}
        param = lambda key, target, **extra: {"id": key, "direction": "input", "type": "float",
                                               "maps_to": target, **extra}
        spec = {
            "version": "0.1.0",
            "metadata": {"name": "alias isolation"},
            "sample_rate": 48000, "block_size": 24, "flow_mode": "task_sequence",
            "graph": {"nodes": [
                {"id": "clock", "component": "orpheus.builtin.task_source",
                 "params": {"period_frames": 24, "duration_s": 10}},
                {"id": "left", "component": "sub:outer", "params": {"outer_value": -1}},
                {"id": "right", "component": "sub:outer", "params": {"outer_value": 7}}],
                "connections": [{"from": "clock:out", "to": f"{i}:tick"} for i in ("left", "right")]},
            "subcomponents": [
                {"id": "inner", "ports": [tick("source:tick")], "public_parameters": [
                    param("inner_value", "source:value"),
                    {**param("observe", "source:value"), "direction": "output"},
                    param("startup", "source:value", update_policy="restart_required")],
                 "graph": {"nodes": [{"id": "source", "component": "orpheus.builtin.scalar_source",
                                      "params": {"value": 0}}], "connections": []}},
                {"id": "outer", "ports": [tick("child:tick")], "public_parameters": [
                    param("outer_value", "child:inner_value", default=2),
                    {**param("observe", "child:observe"), "direction": "output"},
                    param("startup", "child:startup")],
                 "graph": {"nodes": [{"id": "child", "component": "sub:inner"}], "connections": []}},
            ]}
        (fixture / "project.yaml").write_text(yaml.safe_dump(spec, allow_unicode=True), encoding="utf8")
        ok(client.post("/api/projects", json={"name": "alias_test", "from_example": "alias_fixture"}))
        base = "/api/projects/alias_test"
        compiled = ok(client.post(base + "/compile", params={"backend": "dynamic"}))
        frozen = json.loads(Path(compiled["plan_path"]).read_text(encoding="utf8"))
        # Names never appear as extra native data points.
        assert not any(e["key"] in ("outer_value", "inner_value", "observe", "startup")
                       for e in frozen["id_map"])
        ok(client.post(base + "/run", params={"pace": True}))
        session_id = ok(client.get(base + "/rt/status"))["session_id"]
        def aliased_read(instance, expected):
            targets = [{"node": instance, "key": "outer_value"},
                       {"node": instance + "__child", "key": "inner_value"},
                       {"node": instance + "__child__source", "key": "value"},
                       {"node": instance, "key": "observe"},
                       {"node": instance, "key": "startup"}]
            reply = ok(client.post(base + "/rt/parameters/read", json={
                "session_id": session_id, "targets": targets}))
            entries = reply["entries"]
            assert len(entries) == 5
            ids = {e["id"] for e in entries}
            assert len(ids) == 1
            assert all(e["value"] == expected and e["canonical_node"] == instance + "__child__source"
                       and e["canonical_key"] == "value" for e in entries), entries
            return next(iter(ids))
        def alter(node, param, value):
            return client.post(base + "/rt/param", json={"node": node, "param": param,
                                                         "value": value, "session_id": session_id})
        try:
            left_id, right_id = aliased_read("left", -1), aliased_read("right", 7)
            assert left_id != right_id
            for blocked in ("observe", "startup"):
                assert alter("left", blocked, 99).status_code == 400
            assert aliased_read("left", -1) == left_id
            ok(alter("left", "outer_value", 3))
            time.sleep(.1)
            assert aliased_read("left", 3) == left_id and aliased_read("right", 7) == right_id
            ok(alter("left__child__source", "value", 5))
            time.sleep(.1)
            assert aliased_read("left", 5) == left_id
            ok(alter("right__child", "inner_value", 9))
            time.sleep(.1)
            assert aliased_read("right", 9) == right_id and aliased_read("left", 5) == left_id
            print("two-level aliases, independent native ids", left_id, right_id, flush=True)
        finally:
            stop = ok(client.post(base + "/rt/stop"))
            assert stop["exit_code"] == 0
