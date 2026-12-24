"""Software-only capture/replay through both existing generated hardware adapters."""

from pathlib import Path
import subprocess

import pytest

from orpheus_core.compiler import GraphCompiler
from orpheus_core.generator import CodeGenerator
from orpheus_core.project import ProjectLoader
from orpheus_core.registry import Registry
from orpheus_core.subgraph import flatten_project
from test_embedded_release_adapters import COMMON, _routed_document
from test_generated_double_bank import _build

ROOT = Path(__file__).resolve().parents[2]

BOUNDARIES = r"""
static void check_boundaries(void) {
    unsigned char storage[8] = {0}, source[4] = {1,2,3,4}, dest[4] = {0};
    const size_t sizes[] = {sizeof source};
    const void* input[] = {source};
    void* output[] = {dest};
    OrpheusHardwareCapture c;
    OrpheusHardwareReplay replay;
    OrpheusCaptureStamp meta[2], s = {3, 0, 9, 32, 0}, observed;

    assert(!orpheus_capture_init(&c, meta, 2, storage, 3, sizes, 1));
    assert(orpheus_capture_init(&c, meta, 2, storage, sizeof storage, sizes, 1));
    assert(!orpheus_capture_replay_begin(&replay, &c, 3));
    assert(orpheus_capture_stage(&c, s, input, sizes, 1));
    assert(!orpheus_capture_freeze(&c));
    assert(!orpheus_capture_finish(&c, ORPHEUS_ERR_PROCESSING) && c.count == 0);
    assert(c.status == ORPHEUS_CAPTURE_REJECTED && orpheus_capture_freeze(&c));
    assert(!orpheus_capture_replay_begin(&replay, &c, 3));

    assert(orpheus_capture_init(&c, meta, 2, storage, sizeof storage, sizes, 1));
    assert(orpheus_capture_stage(&c, s, input, sizes, 1) && orpheus_capture_finish(&c, ORPHEUS_OK));
    s.frame_index += 64; s.sequence += 2;
    assert(!orpheus_capture_stage(&c, s, input, sizes, 1) && c.status == ORPHEUS_CAPTURE_GAP);
    assert(c.count == 1 && orpheus_capture_freeze(&c));
    assert(!orpheus_capture_replay_begin(&replay, &c, 4));
    assert(orpheus_capture_replay_begin(&replay, &c, 3));
    assert(orpheus_capture_replay_next(&replay, &observed, output, sizes, 1));
    assert(!memcmp(dest, source, sizeof source) && observed.sequence == 9);
    assert(!orpheus_capture_replay_next(&replay, &observed, output, sizes, 1));
    assert(!orpheus_capture_replay_finish(&replay, ORPHEUS_ERR_PROCESSING));
    assert(!orpheus_capture_replay_next(&replay, &observed, output, sizes, 1));

    assert(orpheus_capture_init(&c, meta, 2, storage, sizeof storage, sizes, 1));
    assert(orpheus_capture_stage(&c, s, input, sizes, 1) && orpheus_capture_finish(&c, ORPHEUS_OK));
    assert(orpheus_capture_freeze(&c));
    assert(!orpheus_capture_replay_begin(&replay, &c, 3)); /* no prehistory */
}
"""

EMBED = r"""
int main(void) {
    check_boundaries();
    OrpheusEmbedReleaseState state = {0};
    OrpheusHardwareCapture capture;
    OrpheusHardwareReplay replay;
    OrpheusCaptureStamp meta[2], stamp;
    float rx[ORPHEUS_AUDIO_input_out_SAMPLES], restored[ORPHEUS_AUDIO_input_out_SAMPLES];
    float tx[ORPHEUS_AUDIO_output_in_SAMPLES];
    const size_t sizes[] = {sizeof rx};
    unsigned char samples[2*sizeof rx];
    const void* inputs[] = {rx};
    void* scratch[] = {restored};
    assert(orpheus_capture_init(&capture, meta, 2, samples, sizeof samples, sizes, 1));
    assert(orpheus_graph_init(48000, 32) == ORPHEUS_OK);
    orpheus_embed_release_reset(&state, 7);
    for (unsigned i=0; i<3; ++i) {
        for (size_t j=0; j<sizeof rx/sizeof *rx; ++j) rx[j] = j ? .25f * (float)i : -0.0f;
        stamp = (OrpheusCaptureStamp){state.clock.epoch, state.clock.next_frame, state.clock.next_beat, 32, 0};
        const bool staged = orpheus_capture_stage(&capture, stamp, inputs, sizes, 1);
        const int rc = PROCESS(&state, rx, ORPHEUS_AUDIO_input_out_SAMPLES, notified, &notices);
        assert(!rc && staged == (i < 2));
        if (staged) assert(orpheus_capture_finish(&capture, rc));
    }
    assert(notices == 1 && state.clock.next_beat == 3);
    assert(capture.count == 2 && capture.status == ORPHEUS_CAPTURE_FULL && orpheus_capture_freeze(&capture));
    orpheus_graph_teardown();
    notices = 0;
    assert(orpheus_graph_init(48000, 32) == ORPHEUS_OK);
    orpheus_embed_release_reset(&state, 7);
    assert(orpheus_capture_replay_begin(&replay, &capture, 7));
    for (unsigned i=0; i<2; ++i) {
        assert(orpheus_capture_replay_next(&replay, &stamp, scratch, sizes, 1));
        assert(stamp.frame_index == state.clock.next_frame && stamp.sequence == state.clock.next_beat);
        assert(stamp.frames == 32 && stamp.epoch == 7 && restored[1] == .25f * (float)i);
        float minuszero = -0.0f;
        assert(!memcmp(restored, &minuszero, sizeof minuszero));
        assert(orpheus_capture_replay_finish(&replay,
            PROCESS(&state, restored, ORPHEUS_AUDIO_input_out_SAMPLES, notified, &notices)));
        assert(!orpheus_audio_read("output", "in", tx, ORPHEUS_AUDIO_output_in_SAMPLES));
        assert(tx[1] == restored[1]);
    }
    assert(notices == 1 && !orpheus_capture_replay_next(&replay, &stamp, scratch, sizes, 1));
    orpheus_graph_teardown();
    return 0;
}
"""

SPORT = r"""
int main(void) {
    check_boundaries();
    OrpheusSportReleaseState state = {0};
    OrpheusHardwareCapture capture;
    OrpheusHardwareReplay replay;
    OrpheusCaptureStamp meta[2], stamp;
    int32_t rx[512], rx2[512], tx[512], tx2[512], restored[512], restored2[512];
    int32_t expected[2][2][512];
    const size_t sizes[] = {sizeof rx, sizeof rx2};
    unsigned char samples[2*(sizeof rx + sizeof rx2)];
    const void* inputs[] = {rx, rx2};
    void* scratch[] = {restored, restored2};
    SPORT_IO io = {.sport0a_rx=rx, .sport0a_rx_samples=512,
        .sport0b_rx=rx2, .sport0b_rx_samples=512, .sport2a_tx=tx, .sport2a_tx_samples=512,
        .sport2b_tx=tx2, .sport2b_tx_samples=512};
    assert(orpheus_capture_init(&capture, meta, 2, samples, sizeof samples, sizes, 2));
    assert(orpheus_graph_init(48000, 32) == ORPHEUS_OK);
    orpheus_sport_release_reset(&state, 7);
    for (unsigned i=0; i<2; ++i) {
        for (size_t j=0; j<512; ++j) {
            rx[j] = (int32_t)(0x20000000u | (i << 12) | j);
            rx2[j] = -(int32_t)(0x10000000u | (i << 12) | j);
        }
        OrpheusExternalTriggerContext trig = {7, 32u*i, 41u+i, 32, i ? 0 : ORPHEUS_TIMELINE_DISCONTINUITY};
        stamp = (OrpheusCaptureStamp){trig.epoch, trig.frame_index, trig.sequence, trig.frames, trig.flags};
        assert(orpheus_capture_stage(&capture, stamp, inputs, sizes, 2));
        assert(orpheus_capture_finish(&capture, PROCESS(&io, &trig, &state, notified, &notices)));
        memcpy(expected[i][0], tx, sizeof tx);
        memcpy(expected[i][1], tx2, sizeof tx2);
    }
    memset(rx, 0, sizeof rx);
    memset(rx2, 0, sizeof rx2);
    assert(notices == 1 && capture.count == 2 && capture.status == ORPHEUS_CAPTURE_FULL);
    assert(orpheus_capture_freeze(&capture));
    orpheus_graph_teardown();
    notices = 0;
    assert(orpheus_graph_init(48000, 32) == ORPHEUS_OK);
    orpheus_sport_release_reset(&state, 7);
    assert(orpheus_capture_replay_begin(&replay, &capture, 7));
    io.sport0a_rx = restored;
    io.sport0b_rx = restored2;
    for (unsigned i=0; i<2; ++i) {
        assert(orpheus_capture_replay_next(&replay, &stamp, scratch, sizes, 2));
        assert(stamp.frame_index == 32u*i && stamp.sequence == 41u+i && stamp.epoch == 7);
        assert(stamp.flags == (i ? 0u : ORPHEUS_TIMELINE_DISCONTINUITY));
        for (size_t j=0; j<512; ++j) {
            assert(restored[j] == (int32_t)(0x20000000u | (i << 12) | j));
            assert(restored2[j] == -(int32_t)(0x10000000u | (i << 12) | j));
        }
        OrpheusExternalTriggerContext trig = {stamp.epoch, stamp.frame_index, stamp.sequence, stamp.frames, stamp.flags};
        assert(orpheus_capture_replay_finish(&replay, PROCESS(&io, &trig, &state, notified, &notices)));
        assert(!memcmp(expected[i][0], tx, sizeof tx) && !memcmp(expected[i][1], tx2, sizeof tx2));
    }
    assert(notices == 1 && !orpheus_capture_replay_next(&replay, &stamp, scratch, sizes, 2));
    orpheus_graph_teardown();
    return 0;
}
"""


@pytest.mark.parametrize("sport", [False, True], ids=["embed", "sport"])
def test_bounded_capture_replays_generated_adapter(tmp_path, sport):
    registry = Registry([ROOT / "components"])
    registry.scan()
    project = ProjectLoader(registry).load_document(_routed_document(sport), tmp_path / "project.yaml")
    plan = GraphCompiler(registry).compile(flatten_project(project, registry))
    route, = plan.task_release_routes
    generator = CodeGenerator(registry, ROOT)
    out = tmp_path / "generated"
    generator.generate(plan, out)
    sym = generator._sanitized_node_id(route["source_task"])
    adapter, header = ("sport", "orpheus_sport.h") if sport else ("embed", "orpheus_platform_io.h")
    code = f'#include "{header}"\n#include "orpheus_hardware_capture.h"\n#undef NDEBUG\n'
    code += COMMON + BOUNDARIES + (SPORT if sport else EMBED)
    code = code.replace("PROCESS(", f"orpheus_graph_process_task_{sym}_{adapter}(")
    code = code.replace("SPORT_IO", f"OrpheusSportIo_{sym}")
    (out / "src" / "test_hardware_capture.c").write_text(code, encoding="utf-8")
    with (out / "CMakeLists.txt").open("a", encoding="utf-8") as cmake:
        cmake.write("\nadd_executable(test_hardware_capture src/test_hardware_capture.c)\n"
                    "target_link_libraries(test_hardware_capture PRIVATE orpheus_graph)\n")
    _build(out, tmp_path)
    exe = out / "build" / "test_hardware_capture.exe"
    result = subprocess.run([exe if exe.exists() else exe.with_suffix("")], capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
