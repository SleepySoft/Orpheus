"""控制组件试点（edge_detect / timer）的 C 级行为测试。

直接编译 user/algorithm.c，用桩 OrpheusContinuation 记录 orpheus_emit，
逐拍驱动算法函数断言触发时序——不经过 runtime/编译器，专注组件语义。
"""

from pathlib import Path
import subprocess

import pytest

from orpheus_core.builder import run_cmake_with_msvc_env

ROOT = Path(__file__).resolve().parents[2]

HARNESS_C = r"""
#include <stdio.h>
#include <string.h>
#include "orpheus_abi.h"
#include "components/orpheus/builtin/edge_detect/generated/component_state.h"
#include "components/orpheus/builtin/timer/generated/component_state.h"

int orpheus_builtin_edge_detect_algorithm(orpheus_builtin_edge_detect_State*,
    orpheus_builtin_edge_detect_IO*, const OrpheusProcessContext*);
int orpheus_builtin_edge_detect_reset(orpheus_builtin_edge_detect_State*);
int orpheus_builtin_timer_algorithm(orpheus_builtin_timer_State*,
    orpheus_builtin_timer_IO*, const OrpheusProcessContext*);
int orpheus_builtin_timer_reset(orpheus_builtin_timer_State*);

typedef struct { int calls; uint32_t ports[256]; } EmitLog;
static EmitLog g_log;
static int test_emit(void* user, uint32_t output_port, const OrpheusDelivery* delivery) {
    (void)delivery;
    EmitLog* log = (EmitLog*)user;
    log->ports[log->calls++] = output_port;
    return ORPHEUS_OK;
}
static OrpheusContinuation g_cont;
static OrpheusProcessContext g_ctx;

static int check(int cond, const char* what) {
    if (!cond) { printf("FAIL: %s\n", what); return 1; }
    return 0;
}

static int edge_run(int mode, const int32_t* seq, int n, int expect_fires) {
    orpheus_builtin_edge_detect_State s; memset(&s, 0, sizeof(s));
    s.mode = mode;
    orpheus_builtin_edge_detect_reset(&s);
    g_log.calls = 0;
    OrpheusDelivery trig; memset(&trig, 0, sizeof(trig));
    for (int i = 0; i < n; ++i) {
        int32_t v = seq[i];
        OrpheusBuffer buf = { &v, ORPHEUS_FORMAT_I32, 1, 1, 1, 1 };
        orpheus_builtin_edge_detect_IO io;
        memset(&io, 0, sizeof(io));
        io.tick.delivery = &trig;
        io.in.buffer = &buf;
        io.in.samples = &v;
        io.out.active = 1;
        io.out.drive_port_no = 1;
        if (orpheus_builtin_edge_detect_algorithm(&s, &io, &g_ctx)) return -100;
    }
    return g_log.calls == expect_fires ? 0 : g_log.calls;
}

static int timer_run(void) {
    orpheus_builtin_timer_State s; memset(&s, 0, sizeof(s));
    s.duration = 3;
    orpheus_builtin_timer_reset(&s);
    OrpheusDelivery trig; memset(&trig, 0, sizeof(trig));
    #define TIMER_STEP(do_start, do_reset, do_tick, expect_out) do { \
        orpheus_builtin_timer_IO io; memset(&io, 0, sizeof(io)); \
        if (do_start) io.start.delivery = &trig; \
        if (do_reset) io.reset.delivery = &trig; \
        if (do_tick) io.tick.delivery = &trig; \
        io.out.active = 1; io.out.drive_port_no = 1; \
        io.remaining.active = 1; io.remaining.drive_port_no = 2; \
        g_log.calls = 0; \
        if (orpheus_builtin_timer_algorithm(&s, &io, &g_ctx)) return -100; \
        int outs = 0; \
        for (int i = 0; i < g_log.calls; ++i) if (g_log.ports[i] == 1) outs++; \
        if (outs != (expect_out)) return __LINE__; \
    } while (0)
    TIMER_STEP(1, 0, 0, 0);          /* start：不立即发 */
    TIMER_STEP(0, 0, 1, 0);          /* 3 -> 2 */
    TIMER_STEP(0, 0, 1, 0);          /* 2 -> 1 */
    TIMER_STEP(0, 0, 1, 1);          /* 1 -> 0，发一次 */
    TIMER_STEP(0, 0, 1, 0);          /* 已停，不再发 */
    TIMER_STEP(0, 0, 1, 0);
    TIMER_STEP(1, 0, 0, 0);          /* 重启 */
    TIMER_STEP(0, 0, 1, 0);
    TIMER_STEP(0, 1, 1, 0);          /* reset 与 tick 同拍：reset 优先，中止 */
    TIMER_STEP(0, 0, 1, 0);          /* 不再计时 */
    s.duration = 1;
    TIMER_STEP(1, 0, 1, 1);          /* start+tick 同拍且时长 1：本拍即发 */
    #undef TIMER_STEP
    return 0;
}

int main(void) {
    memset(&g_log, 0, sizeof(g_log));
    g_cont.user = &g_cont; g_cont.user = &g_log;
    g_cont.emit = test_emit;
    memset(&g_ctx, 0, sizeof(g_ctx));
    g_ctx.frame_count = 1;
    g_ctx.continuation = &g_cont;

    int rc;
    const int32_t seq[] = { 0, 1, 1, 0, 0, 2 };
    rc = edge_run(0, seq, 6, 3);  /* 变化：1、3、5 三处 */
    if (rc || check(1, "edge mode0")) return 1;
    rc = edge_run(1, seq, 6, 2);  /* 上升：0->1、0->2 */
    if (rc || check(1, "edge mode1")) return 1;
    rc = edge_run(2, seq, 6, 1);  /* 下降：1->0 */
    if (rc || check(1, "edge mode2")) return 1;
    /* 首拍不报告：首值即变化的场景 */
    {
        orpheus_builtin_edge_detect_State s; memset(&s, 0, sizeof(s));
        s.mode = 1;
        orpheus_builtin_edge_detect_reset(&s);
        g_log.calls = 0;
        OrpheusDelivery trig; memset(&trig, 0, sizeof(trig));
        int32_t v = 5;
        OrpheusBuffer buf = { &v, ORPHEUS_FORMAT_I32, 1, 1, 1, 1 };
        orpheus_builtin_edge_detect_IO io; memset(&io, 0, sizeof(io));
        io.tick.delivery = &trig; io.in.buffer = &buf; io.in.samples = &v;
        io.out.active = 1; io.out.drive_port_no = 1;
        orpheus_builtin_edge_detect_algorithm(&s, &io, &g_ctx);
        if (check(g_log.calls == 0, "first tick never fires")) return 1;
    }
    rc = timer_run();
    if (rc) { printf("FAIL: timer line %d\n", rc); return 1; }
    printf("ALL PASS\n");
    return 0;
}
"""


@pytest.fixture(scope="module")
def harness(tmp_path_factory):
    exe = tmp_path_factory.mktemp("control_components") / "harness.exe"
    src = exe.with_suffix(".c")
    src.write_text(HARNESS_C, encoding="utf-8")
    objects = []
    for name in ("edge_detect", "timer"):
        base = ROOT / "components" / "orpheus" / "builtin" / name
        obj = exe.parent / f"{name}.obj"
        compile_args = [
            "cl", "/nologo", "/utf-8", "/std:c11", "/c",
            "/I", str(ROOT / "orpheus_abi" / "include"),
            "/I", str(base / "generated"),
            str(base / "user" / "algorithm.c"),
            f"/Fo{obj}",
        ]
        result = run_cmake_with_msvc_env(compile_args, ROOT, ROOT / "build")
        assert result.returncode == 0, result.stderr + result.stdout
        objects.append(obj)
    link_args = [
        "cl", "/nologo", "/utf-8", "/std:c11",
        "/I", str(ROOT / "orpheus_abi" / "include"),
        "/I", str(ROOT),
        str(src), *[str(o) for o in objects], f"/Fe{exe}",
    ]
    result = run_cmake_with_msvc_env(link_args, ROOT, ROOT / "build")
    assert result.returncode == 0, result.stderr + result.stdout
    return exe


def test_edge_detect_and_timer_behavior(harness):
    result = subprocess.run(
        [str(harness)], capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "ALL PASS" in result.stdout
