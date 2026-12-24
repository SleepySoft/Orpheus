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
#include "components/orpheus/builtin/changed/generated/component_state.h"
#include "components/orpheus/builtin/threshold_cross/generated/component_state.h"
#include "components/orpheus/builtin/trigger_counter/generated/component_state.h"
#include "components/orpheus/builtin/one_shot/generated/component_state.h"
#include "components/orpheus/builtin/logic_gate/generated/component_state.h"

int orpheus_builtin_edge_detect_algorithm(orpheus_builtin_edge_detect_State*,
    orpheus_builtin_edge_detect_IO*, const OrpheusProcessContext*);
int orpheus_builtin_edge_detect_reset(orpheus_builtin_edge_detect_State*);
int orpheus_builtin_timer_algorithm(orpheus_builtin_timer_State*,
    orpheus_builtin_timer_IO*, const OrpheusProcessContext*);
int orpheus_builtin_timer_reset(orpheus_builtin_timer_State*);
int orpheus_builtin_changed_algorithm(orpheus_builtin_changed_State*,
    orpheus_builtin_changed_IO*, const OrpheusProcessContext*);
int orpheus_builtin_changed_reset(orpheus_builtin_changed_State*);
int orpheus_builtin_threshold_cross_algorithm(orpheus_builtin_threshold_cross_State*,
    orpheus_builtin_threshold_cross_IO*, const OrpheusProcessContext*);
int orpheus_builtin_threshold_cross_reset(orpheus_builtin_threshold_cross_State*);
int orpheus_builtin_trigger_counter_algorithm(orpheus_builtin_trigger_counter_State*,
    orpheus_builtin_trigger_counter_IO*, const OrpheusProcessContext*);
int orpheus_builtin_trigger_counter_reset(orpheus_builtin_trigger_counter_State*);
int orpheus_builtin_one_shot_algorithm(orpheus_builtin_one_shot_State*,
    orpheus_builtin_one_shot_IO*, const OrpheusProcessContext*);
int orpheus_builtin_one_shot_reset(orpheus_builtin_one_shot_State*);
int orpheus_builtin_logic_gate_algorithm(orpheus_builtin_logic_gate_State*,
    orpheus_builtin_logic_gate_IO*, const OrpheusProcessContext*);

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

static int test_changed(void) {
    orpheus_builtin_changed_State s; memset(&s, 0, sizeof(s));
    orpheus_builtin_changed_reset(&s);
    OrpheusDelivery trig; memset(&trig, 0, sizeof(trig));
    uint32_t nan_a = 0x7FC00001u, nan_b = 0x7FC00002u;  /* 不同 NaN 载荷 */
    float vals[5]; memcpy(&vals[3], &nan_a, 4); memcpy(&vals[4], &nan_b, 4);
    vals[0] = 1.0f; vals[1] = 1.0f; vals[2] = 2.0f;
    int expect[5] = { 0, 0, 1, 1, 1 };  /* 首拍不报；值变报；NaN 载荷变报 */
    for (int i = 0; i < 5; ++i) {
        float v = vals[i];
        OrpheusBuffer buf = { &v, ORPHEUS_FORMAT_F32, 1, 1, 1, 1 };
        orpheus_builtin_changed_IO io; memset(&io, 0, sizeof(io));
        io.tick.delivery = &trig; io.in.buffer = &buf; io.in.samples = &v;
        io.out.active = 1; io.out.drive_port_no = 1;
        g_log.calls = 0;
        if (orpheus_builtin_changed_algorithm(&s, &io, &g_ctx)) return -100;
        if (check(g_log.calls == expect[i], "changed fire pattern")) return 1;
    }
    return 0;
}

static int test_threshold_cross(void) {
    orpheus_builtin_threshold_cross_State s; memset(&s, 0, sizeof(s));
    s.threshold = 0.5f; s.hysteresis = 0.1f; s.mode = 2;
    orpheus_builtin_threshold_cross_reset(&s);
    OrpheusDelivery trig; memset(&trig, 0, sizeof(trig));
    const float seq[5] = { 0.2f, 0.6f, 0.55f, 0.45f, 0.3f };
    const int expect_fire[5] = { 0, 1, 0, 0, 1 };  /* 升/滞回保持/带内保持/降 */
    const int expect_level[5] = { 0, 1, 1, 1, 0 };
    for (int i = 0; i < 5; ++i) {
        float v = seq[i];
        int32_t lv = -7;
        OrpheusBuffer ibuf = { &v, ORPHEUS_FORMAT_F32, 1, 1, 1, 1 };
        OrpheusBuffer obuf = { &lv, ORPHEUS_FORMAT_I32, 1, 1, 1, 1 };
        orpheus_builtin_threshold_cross_IO io; memset(&io, 0, sizeof(io));
        io.tick.delivery = &trig; io.in.buffer = &ibuf; io.in.samples = &v;
        io.out.active = 1; io.out.drive_port_no = 1;
        io.level.active = 1; io.level.drive_port_no = 2; io.level.buffer = &obuf; io.level.samples = &lv;
        io.level.delivery.buffer = &obuf;
        g_log.calls = 0;
        if (orpheus_builtin_threshold_cross_algorithm(&s, &io, &g_ctx)) return -100;
        int outs = 0;
        for (int j = 0; j < g_log.calls; ++j) if (g_log.ports[j] == 1) outs++;
        if (check(outs == expect_fire[i], "cross fire pattern")) return 1;
        if (check(lv == expect_level[i], "cross level output")) return 1;
    }
    return 0;
}

static int test_trigger_counter(void) {
    orpheus_builtin_trigger_counter_State s; memset(&s, 0, sizeof(s));
    orpheus_builtin_trigger_counter_reset(&s);
    OrpheusDelivery trig; memset(&trig, 0, sizeof(trig));
    #define CNT_STEP(wrap_on, do_reset, expect_out) do { \
        s.wrap = wrap_on; \
        orpheus_builtin_trigger_counter_IO io; memset(&io, 0, sizeof(io)); \
        io.tick.delivery = &trig; \
        if (do_reset) io.reset.delivery = &trig; \
        io.out.active = 1; io.out.drive_port_no = 1; \
        io.count.active = 1; io.count.drive_port_no = 2; \
        g_log.calls = 0; \
        if (orpheus_builtin_trigger_counter_algorithm(&s, &io, &g_ctx)) return -100; \
        int outs = 0; \
        for (int i = 0; i < g_log.calls; ++i) if (g_log.ports[i] == 1) outs++; \
        if (outs != (expect_out)) return __LINE__; \
    } while (0)
    s.target = 3;
    CNT_STEP(1, 0, 0); CNT_STEP(1, 0, 0); CNT_STEP(1, 0, 1);  /* 第 3 拍发并回卷 */
    CNT_STEP(1, 0, 0); CNT_STEP(1, 0, 0); CNT_STEP(1, 0, 1);
    CNT_STEP(0, 0, 0); CNT_STEP(0, 0, 0); CNT_STEP(0, 1, 0);  /* 不回卷：停在目标 */
    CNT_STEP(0, 0, 0);
    #undef CNT_STEP
    return 0;
}

static int test_one_shot(void) {
    orpheus_builtin_one_shot_State s; memset(&s, 0, sizeof(s));
    orpheus_builtin_one_shot_reset(&s);
    OrpheusDelivery trig; memset(&trig, 0, sizeof(trig));
    #define OS_STEP(dly, rep, do_start, do_reset, do_tick, expect_out) do { \
        s.delay = dly; s.repeat = rep; \
        orpheus_builtin_one_shot_IO io; memset(&io, 0, sizeof(io)); \
        if (do_start) io.start.delivery = &trig; \
        if (do_reset) io.reset.delivery = &trig; \
        if (do_tick) io.tick.delivery = &trig; \
        io.out.active = 1; io.out.drive_port_no = 1; \
        g_log.calls = 0; \
        if (orpheus_builtin_one_shot_algorithm(&s, &io, &g_ctx)) return -100; \
        int outs = 0; \
        for (int i = 0; i < g_log.calls; ++i) if (g_log.ports[i] == 1) outs++; \
        if (outs != (expect_out)) return __LINE__; \
    } while (0)
    OS_STEP(2, 0, 1, 0, 0, 0);  /* start：剩余 2 */
    OS_STEP(2, 0, 1, 0, 1, 0);  /* 计时中再 start 被忽略；剩余 1 */
    OS_STEP(2, 0, 0, 0, 1, 1);  /* 剩余 0，发 */
    OS_STEP(2, 0, 0, 0, 1, 0);  /* 已停，不再发 */
    OS_STEP(2, 0, 0, 1, 1, 0);  /* reset 取消 */
    OS_STEP(0, 0, 1, 0, 0, 1);  /* delay=0 同拍即发 */
    OS_STEP(1, 1, 1, 0, 0, 0);  /* repeat：start */
    OS_STEP(1, 1, 0, 0, 1, 1);  /* 下一拍发并自动重装 */
    OS_STEP(1, 1, 0, 0, 1, 1);  /* 周期单发 */
    #undef OS_STEP
    return 0;
}

static int test_logic_gate(void) {
    orpheus_builtin_logic_gate_State s; memset(&s, 0, sizeof(s));
    s.operation = 0;
    int32_t a = 1, b = 1, out = -1;
    OrpheusBuffer abuf = { &a, ORPHEUS_FORMAT_I32, 1, 1, 1, 1 };
    OrpheusBuffer bbuf = { &b, ORPHEUS_FORMAT_I32, 1, 1, 1, 1 };
    OrpheusBuffer obuf = { &out, ORPHEUS_FORMAT_I32, 1, 1, 1, 1 };
    orpheus_builtin_logic_gate_IO io; memset(&io, 0, sizeof(io));
    io.a.buffer = &abuf; io.a.samples = &a;
    io.b.buffer = &bbuf; io.b.samples = &b;
    io.out.active = 1; io.out.drive_port_no = 1; io.out.buffer = &obuf; io.out.samples = &out;
    io.out.delivery.buffer = &obuf;
    if (orpheus_builtin_logic_gate_algorithm(&s, &io, &g_ctx)) return -100;
    if (check(out == 1, "AND 1,1")) return 1;
    b = 0;
    if (orpheus_builtin_logic_gate_algorithm(&s, &io, &g_ctx)) return -100;
    if (check(out == 0, "AND 1,0")) return 1;
    s.operation = 5;
    a = 7; b = 1;
    if (orpheus_builtin_logic_gate_algorithm(&s, &io, &g_ctx)) return -100;
    if (check(out == 0, "NOT 7")) return 1;
    a = 0;
    if (orpheus_builtin_logic_gate_algorithm(&s, &io, &g_ctx)) return -100;
    if (check(out == 1, "NOT 0")) return 1;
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
    rc = test_changed(); if (rc) { printf("FAIL: changed %d\n", rc); return 1; }
    rc = test_threshold_cross(); if (rc) { printf("FAIL: threshold_cross %d\n", rc); return 1; }
    rc = test_trigger_counter(); if (rc) { printf("FAIL: trigger_counter line %d\n", rc); return 1; }
    rc = test_one_shot(); if (rc) { printf("FAIL: one_shot line %d\n", rc); return 1; }
    rc = test_logic_gate(); if (rc) { printf("FAIL: logic_gate %d\n", rc); return 1; }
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
    for name in ("edge_detect", "timer", "changed", "threshold_cross",
                 "trigger_counter", "one_shot", "logic_gate"):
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
