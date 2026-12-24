"""Generated full-block embed/SPORT adapters; software replay, no hardware claims."""

from pathlib import Path
import subprocess

import pytest

from orpheus_core.compiler import GraphCompiler
from orpheus_core.generator import CodeGenerator
from orpheus_core.project import ProjectLoader
from orpheus_core.registry import Registry
from orpheus_core.subgraph import flatten_project
from test_generated_double_bank import _build
from test_sport_integration import _project_document

ROOT = Path(__file__).resolve().parents[2]


def _routed_document(sport):
    raw = _project_document() if sport else {
        "version": "0.1.0", "target": "dsp", "sample_rate": 48000, "block_size": 32,
        "graph": {"nodes": [
            {"id": "input", "component": "orpheus.builtin.embed_in", "params": {"channels": 2}},
            {"id": "output", "component": "orpheus.builtin.embed_out", "params": {"channels": 2}},
        ], "connections": [{"from": "input:out", "to": "output:in"}]},
    }
    node = "sport_in" if sport else "input"
    raw["flow_mode"] = "task_sequence"
    raw["graph"]["nodes"].append({"id": "analysis", "component": "sub:analysis"})
    raw["subcomponents"] = [{"id": "analysis", "task_entries": [{"id": "slow", "maps_to": "paced"}],
        "graph": {"nodes": [{"id": "paced", "component": "orpheus.builtin.task_source",
            "params": {"period_frames": 64}}], "connections": []}}]
    raw["task_release_routes"] = [{
        "id": "slow_release", "from": {"root_source_path": [node], "branch_path": []},
        "cadence": {"every": 2, "phase": 1}, "to": {"instance_path": ["analysis"], "entry": "slow"},
    }]
    return raw


COMMON = r"""
#include <assert.h>
#include <string.h>
static unsigned notices;
static void notified(void* context, const OrpheusTaskReleaseRoute* route, uint64_t epoch,
                     uint64_t beat, uint64_t frame) {
    assert(context == &notices);
    assert(strcmp(route->id, "slow_release") == 0);
    assert(route->source_frames == 32 && route->target_frames == 64);
    assert(epoch == 7 && beat == 1 && frame == 32);
    assert(route->target(route->target_frames) == ORPHEUS_OK);
    ++notices;
}
"""

EMBED = r"""
int main(void) {
    OrpheusEmbedReleaseState state = {0};
    float input[ORPHEUS_AUDIO_input_out_SAMPLES], output[ORPHEUS_AUDIO_output_in_SAMPLES];
    for (size_t i=0; i<sizeof input/sizeof *input; ++i) input[i] = .25f;
    assert(orpheus_graph_init(48000, 32) == ORPHEUS_OK);
    orpheus_embed_release_reset(&state, 7);
    assert(PROCESS(&state, NULL, ORPHEUS_AUDIO_input_out_SAMPLES, notified, &notices) != 0);
    assert(PROCESS(&state, input, ORPHEUS_AUDIO_input_out_SAMPLES-1, notified, &notices) != 0);
    assert(state.clock.next_beat == 0 && notices == 0);
    assert(PROCESS(&state, input, ORPHEUS_AUDIO_input_out_SAMPLES, notified, &notices) == 0);
    assert(state.clock.next_beat == 1 && notices == 0);
    assert(orpheus_audio_read("output", "in", output, ORPHEUS_AUDIO_output_in_SAMPLES) == 0);
    assert(output[0] == .25f && output[ORPHEUS_AUDIO_output_in_SAMPLES-1] == .25f);
    assert(PROCESS(&state, input, ORPHEUS_AUDIO_input_out_SAMPLES+1, notified, &notices) != 0);
    assert(state.clock.next_beat == 1);
    assert(PROCESS(&state, input, ORPHEUS_AUDIO_input_out_SAMPLES, notified, &notices) == 0);
    assert(state.clock.next_beat == 2 && notices == 1);
    orpheus_graph_teardown();
    return 0;
}
"""

SPORT = r"""
int main(void) {
    OrpheusSportReleaseState state = {0};
    int32_t rx[512], rx2[512], tx[512] = {0}, tx2[512] = {0};
    for (size_t i=0; i<512; ++i) { rx[i]=1073741824; rx2[i]=-1073741824; }
    SPORT_IO io = {.sport0a_rx=rx, .sport0a_rx_samples=512,
        .sport0b_rx=rx2, .sport0b_rx_samples=512, .sport2a_tx=tx, .sport2a_tx_samples=512,
        .sport2b_tx=tx2, .sport2b_tx_samples=512};
    OrpheusExternalTriggerContext trig = {.epoch=7, .frame_index=0, .sequence=41, .frames=32};
    assert(orpheus_graph_init(48000, 32) == ORPHEUS_OK);
    orpheus_sport_release_reset(&state, 7);
    io.sport0b_rx_samples=511;
    assert(PROCESS(&io, &trig, &state, notified, &notices) != 0);
    io.sport0b_rx_samples=512;
    io.sport2b_tx=NULL;
    assert(PROCESS(&io, &trig, &state, notified, &notices) != 0);
    io.sport2b_tx=tx2;
    assert(state.clock.next_beat == 0 && !state.seen && notices == 0 && tx[0] == 0);
    assert(PROCESS(&io, &trig, &state, notified, &notices) == 0);
    assert(tx[0] < 0 && tx2[511] > 0 && notices == 0);
    assert(PROCESS(&io, &trig, &state, notified, &notices) != 0); /* 重复 DMA。 */
    trig.frame_index=64; trig.sequence=43;
    assert(PROCESS(&io, &trig, &state, notified, &notices) != 0); /* 不重编号补缺拍。 */
    trig.frame_index=32; trig.sequence=42; trig.epoch=8;
    assert(PROCESS(&io, &trig, &state, notified, &notices) != 0); /* 需显式新建 epoch。 */
    trig.epoch=7; trig.frames=31;
    assert(PROCESS(&io, &trig, &state, notified, &notices) != 0);
    assert(state.clock.next_beat == 1 && notices == 0);
    trig.frames=32; trig.flags=ORPHEUS_TIMELINE_DISCONTINUITY;
    assert(PROCESS(&io, &trig, &state, notified, &notices) != 0);
    trig.flags=0;
    assert(PROCESS(&io, &trig, &state, notified, &notices) == 0);
    assert(state.clock.next_beat == 2 && notices == 1);
    orpheus_graph_teardown();
    return 0;
}
"""


@pytest.mark.parametrize("sport", [False, True], ids=["embed", "sport"])
def test_generated_complete_blocks_release_after_success(tmp_path, sport):
    reg = Registry([ROOT / "components"])
    reg.scan()
    raw = _routed_document(sport)
    project = ProjectLoader(reg).load_document(raw, tmp_path / "project.yaml")
    plan = GraphCompiler(reg).compile(flatten_project(project, reg))
    route, = plan.task_release_routes
    assert (route["source_frames"], route["target_frames"]) == (32, 64)
    generator = CodeGenerator(reg, ROOT)
    directory = tmp_path / "gen"
    generator.generate(plan, directory)
    sym = generator._sanitized_node_id(route["source_task"])
    adapter = "sport" if sport else "embed"
    header = "orpheus_sport.h" if sport else "orpheus_platform_io.h"
    code = f'#include "{header}"\n' + COMMON + (SPORT if sport else EMBED)
    code = code.replace("PROCESS", f"orpheus_graph_process_task_{sym}_{adapter}")
    code = code.replace("SPORT_IO", f"OrpheusSportIo_{sym}")
    (directory / "src" / "test_release_adapter.c").write_text(code, encoding="utf-8")
    with (directory / "CMakeLists.txt").open("a", encoding="utf-8") as output:
        output.write("\nadd_executable(test_release_adapter src/test_release_adapter.c)\n"
                     "target_link_libraries(test_release_adapter PRIVATE orpheus_graph)\n")
    _build(directory, tmp_path)
    executable = directory / "build" / "test_release_adapter.exe"
    if not executable.exists():
        executable = executable.with_suffix("")
    result = subprocess.run([str(executable)], capture_output=True, text=True, encoding="utf-8")
    assert result.returncode == 0, result.stdout + result.stderr

GENERATED_SOURCE = r"""
#include "orpheus_generated_source_release.h"
#include <assert.h>
#include <string.h>

static unsigned notices;
static void notified(void* context, const OrpheusTaskReleaseRoute* route, uint64_t epoch,
                     uint64_t beat, uint64_t frame) {
    assert(context == &notices && epoch == 19 && beat == 1 + notices * 2);
    assert(frame == beat * 32 && route->source_frames == 32 && route->target_frames == 64);
    assert(strcmp(route->source_kind, SOURCE_KIND) == 0);
    assert(route->target(route->target_frames) == ORPHEUS_OK);
    ++notices;
}
int main(void) {
    OrpheusGeneratedSourceReleaseState state = {0};
    uint32_t accepted;
    float samples[ORPHEUS_AUDIO_output_in_SAMPLES];
    assert(orpheus_graph_init(48000, 32) == ORPHEUS_OK);
    orpheus_generated_source_release_reset(&state, 19);
    accepted = 9;
    assert(PROCESS(&state, NULL, &notices, &accepted) == ORPHEUS_ERR_INVALID_ARG);
    assert(accepted == 0 && state.clock.next_frame == 0);
    for (size_t i = 0; i < BLOCK_COUNT; ++i) {
        assert(PROCESS(&state, notified, &notices, &accepted) == ORPHEUS_OK && accepted == 1);
        assert(orpheus_audio_read("output", "in", samples, ORPHEUS_AUDIO_output_in_SAMPLES) == ORPHEUS_OK);
        if (!IS_SWEEP) {
            for (size_t j = 0; j < ORPHEUS_AUDIO_output_in_SAMPLES; ++j) assert(samples[j] == 0.f);
        } else {
            bool nonzero = false;
            for (size_t j = 0; j < ORPHEUS_AUDIO_output_in_SAMPLES; ++j) nonzero |= samples[j] != 0.f;
            assert(nonzero);
        }
    }
    assert(notices == BLOCK_COUNT / 2 && state.clock.next_frame == BLOCK_COUNT * 32);
    if (IS_SWEEP) for (unsigned i = 0; i < 3; ++i) {
        assert(PROCESS(&state, notified, &notices, &accepted) == ORPHEUS_OK);
        assert(accepted == 0 && notices == BLOCK_COUNT / 2);
        assert(state.clock.next_beat == BLOCK_COUNT && state.clock.next_frame == BLOCK_COUNT * 32);
    }
    orpheus_graph_teardown();
    return 0;
}
"""


@pytest.mark.parametrize(("component", "kind", "blocks"), [
    ("sweep_gen", "sweep_delivery", 150), ("constant_source", "constant_delivery", 4),
])
def test_generated_signal_source_pull_sweep_ends_without_silence(tmp_path, component, kind, blocks):
    reg = Registry([ROOT / "components"])
    reg.scan()
    raw = _routed_document(False)
    node = raw["graph"]["nodes"][0]
    node["component"] = "orpheus.builtin." + component
    sweep = component == "sweep_gen"
    node["params"].update({"duration_s": .1001, "start_freq": 100., "end_freq": 200.} if sweep else {"value": .0})
    project = ProjectLoader(reg).load_document(raw, tmp_path / "project.yaml")
    plan = GraphCompiler(reg).compile(flatten_project(project, reg))
    route, = plan.task_release_routes
    assert route["source_release_contract"]["kind"] == kind
    generator = CodeGenerator(reg, ROOT)
    directory = tmp_path / "generated"
    generator.generate(plan, directory)
    name = generator._sanitized_node_id(route["source_task"])
    code = GENERATED_SOURCE.replace("PROCESS", f"orpheus_graph_process_task_{name}_source_next")
    code = code.replace("SOURCE_KIND", '"' + kind + '"').replace("BLOCK_COUNT", str(blocks)).replace("IS_SWEEP", str(int(sweep)))
    (directory / "src" / "test_source_release.c").write_text(code, encoding="utf-8")
    with (directory / "CMakeLists.txt").open("a", encoding="utf-8") as output:
        output.write("\nadd_executable(test_source_release src/test_source_release.c)\n"
                     "target_link_libraries(test_source_release PRIVATE orpheus_graph)\n")
    _build(directory, tmp_path)
    executable = directory / "build" / "test_source_release.exe"
    if not executable.exists():
        executable = executable.with_suffix("")
    result = subprocess.run([str(executable)], capture_output=True, text=True, encoding="utf-8")
    assert result.returncode == 0, result.stdout + result.stderr
