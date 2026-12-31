"""独立生成与环境无关的模型目录、具名 C 入口和最小调用示例。"""
import json

from .model_ports import isolated_model
from .generator import CodeGenerator


def _label(value):
    # 显示名来自工程，只能作为单行注释内容。
    return " ".join(str(value).split()).replace("*/", "* /").replace("??/", "? ?/")


def _model_header(model_id, ports, releases, declarations, output_tasks):
    lines = ['#pragma once', '#include "orpheus_resources.h"', '#include <stdint.h>']
    if releases:
        lines.append('#include "orpheus_graph.h"')
    lines += ['', '#ifdef __cplusplus', 'extern "C" {', '#endif', '',
              f'/* 模型 {_label(model_id)} | 单实例，串行调用，返回码 0 表示成功。',
              ' * 每个任务独立使用严格递增的 seq。同拍各输入与任务入口使用相同的 seq。',
              ' * 提交或入口预检失败可纠正后重试。执行失败须 teardown 后重新 init。',
              *([' * 音频为交错 f32，count 是整块样本数（通道数 × 每通道帧数）。']
                if any(p['type'] == 'audio' for p in ports.values()) else []),
              *([' * 状态为固定形状 f32（输入须 finite）：初始化使用声明的默认值，set 修改下次任务发布的 latest 状态。',
                 ' * count 必须精确等于 ELEMENTS；set/read 在任务外串行调用，不参与音频 seq/ready；非线程安全。',
                 ' * 状态输出首次发布后一直可读；published 报告最近所属任务新发布次数（可以为 0）。']
                if any(p['type'] == 'bulk' for p in ports.values()) else []),
              ' */', declarations['init'], declarations['teardown']]
    tasks = [p for p in ports.values() if "drive" in p]
    incoming = {r["target"]: r for r in releases}
    lines += ['', '/* 任务一览 | 驱动方式、时间规格、执行前按序发布的音频 */']
    for p in tasks:
        key, d = p["id"], p["drive"]
        mode = '主动型' if key not in incoming else '需触发型，来自 ' + incoming[key]['release']
        kind = '周期' if d['kind'] == 'periodic' else '事件，每次推进'
        inputs = ' -> '.join(p['requires']) or '无'
        lines.append(f"/* {key} ({_label(p['name'])}) | {mode} | {kind} {d['period_frames']} 帧"
                     f" @ {d['reference_rate']} Hz | 音频输入 {inputs} */")
    if releases:
        lines += ['', '/* 任务释放 | 初始化后、首次驱动前注册全部回调。回调在来源任务内同步调用。',
                  ' * 按值保存请求，接收成功返回 0。来源任务成功返回后再交付，不得重入。',
                  ' * 每个目标最多挂起一个请求。分频和快照由模型处理，以实际回调为准。',
                  ' * 不得混用图级处理器和具名回调。回调返回非零表示交付失败。',
                  ' */']
        for r in releases:
            target = r['target']
            lines.append(f'typedef struct {{ uint64_t epoch, sequence; }} OrpheusRequest_{target};')
        lines += ['', 'typedef struct {', '    void* user;']
        for r in releases:
            key, target = r['release'], r['target']
            steps = ' -> '.join(
                f"÷{s['every']} 相位 {s['phase']}" if 'every' in s else '选拍 ' + _label(s['pattern'])
                for s in r['steps'] if s.get('every') != 1)
            path = ' -> '.join(filter(None, [r['source'], steps, key, target]))
            snapshots = r.get('snapshots', {})
            lines.append(f"    /* {path} | {_label(ports[key]['name'])}")
            if 'request' in snapshots:
                lines.append("     * 请求快照就绪且序号更新才通知，预热期间可能跳过候选拍。")
            if 'response' in snapshots:
                lines.append("     * 含回传快照，接收方在序号更新时接收新结果。")
            lines += [f"     * on_{key} -> orpheus_model_run_{target}(request) */",
                      f"    int (*on_{key})(void* user, OrpheusRequest_{target} request);"]
        lines += ['} OrpheusModelCallbacks;', declarations['set_callbacks']]

    def audio(p):
        key = p['id']
        prefix = 'ORPHEUS_AUDIO_' + key
        lines.extend([f"/* {key} ({_label(p['name'])}) | {p['channels']} 通道 × {p['block_size']} 帧"
                      f" @ {p['sample_rate']} Hz | {p['sample_format']} | count = {p['samples']} */",
                      f"enum {{ {prefix}_CHANNELS = {p['channels']}, {prefix}_FRAMES = {p['block_size']},",
                      f"       {prefix}_RATE_HZ = {p['sample_rate']}, {prefix}_SAMPLES = {p['samples']} }};"])

    def state(p):
        key = p['id']
        count = p['channels'] * p['block_size']
        shape = p.get('shape')
        shape_text = 'scalar' if shape == [] else ' × '.join(map(str, shape or [count]))
        unit = (' | ' + _label(p['unit'])) if p.get('unit') else ''
        lines.extend([f"/* {key} ({_label(p['name'])}) | {shape_text} | f32{unit} | count = {count} */",
                      f"enum {{ ORPHEUS_STATE_{key}_ELEMENTS = {count} }};"])

    for p in tasks:
        key, d = p['id'], p['drive']
        lines += ['', f"/* 任务 {key} | {_label(p['name'])} */",
                  f"enum {{ ORPHEUS_TASK_{key}_FRAMES = {d['period_frames']},"
                  f" ORPHEUS_TASK_{key}_REFERENCE_HZ = {d['reference_rate']} }};"]
        for name in p['requires']:
            audio(ports[name])
            lines.append(declarations['submit_' + name])
        for name, port in ports.items():
            if port['type'] == 'bulk' and port['direction'] == 'input' and port['owner'] == key:
                state(port)
                lines.append(declarations['set_' + name])
        if key in incoming:
            lines += [f"/* 交付 on_{incoming[key]['release']} 的原始请求，输入使用 request.sequence。 */",
                      declarations['run_' + key], '/* 仅供旧图级处理器使用，具名回调模式下拒绝此入口。 */']
        lines.append(declarations['trigger_' + key])
    outputs = [p for p in ports.values() if p['direction'] == 'output']
    if outputs:
        lines += ['', '/* 输出 | published 返回所属任务最近一次执行的发布次数，非零时可读取音频。 */']
    for p in outputs:
        key = p['id']
        lines.append(f"/* 发布任务 {output_tasks[key]} */")
        if p['type'] == 'audio':
            audio(p)
        elif p['type'] == 'bulk':
            state(p)
        else:
            kind = '任务释放' if 'release' in p else '普通触发输出'
            lines.append(f"/* {kind} {key} ({_label(p['name'])}) */")
        lines.append(declarations['published_' + key])
        if p['type'] in ('audio', 'bulk'):
            lines.append(declarations['read_' + key])
    return [*lines, '', '#ifdef __cplusplus', '}', '#endif']


def _emit_callbacks(releases, code, function, demo):
    """用现有图回调交付具名请求，旧宿主仍可直接注册图级处理器。"""
    code += ['static uint64_t mp_epoch;', 'static int mp_notifying;',
             'static OrpheusModelCallbacks mp_callbacks;',
             'static int mp_bound;',
             'static int mp_notify(void* user, const char* port, const char* task, uint64_t seq) {',
             '    (void)user;', '    int rc = ORPHEUS_ERR_INVALID_ARG;',
             '    mp_notifying = 1;']
    checks = []
    for r in releases:
        key, target = r['release'], r['target']
        checks.append(f'!callbacks->on_{key}')
        task_id = r['target_task']
        code += [f'    if (!strcmp(port, "{key}") && !strcmp(task, "{task_id}")) {{',
                 f'        OrpheusRequest_{target} request = {{mp_epoch, seq}};',
                 f'        rc = mp_callbacks.on_{key}(mp_callbacks.user, request);',
                 '    }']
    code += ['    mp_notifying = 0;', '    return rc;', '}']
    function('int orpheus_model_set_callbacks(const OrpheusModelCallbacks* callbacks)', [
        'if (!mp_active || mp_notifying || mp_bound || g_release_handler) return ORPHEUS_ERR_PROCESSING;',
        'if (!callbacks || ' + ' || '.join(checks) + ') return ORPHEUS_ERR_INVALID_ARG;',
        'mp_callbacks = *callbacks;', 'mp_bound = 1;', 'orpheus_graph_set_release_handler(mp_notify, NULL);',
        'return ORPHEUS_OK;'])
    for r in releases:
        key, target = r['release'], r['target']
        demo += [f'static OrpheusRequest_{target} pending_{target};',
                 f'static int on_{key}(void* user, OrpheusRequest_{target} request) {{',
                 f'    (void)user; pending_{target} = request; return 0;', '}']


def export_model(project, model_id, output, root, target="auto"):
    from .generated_output import generated_output
    with generated_output(output) as stage:
        return _export_model(project, model_id, stage, root, target)


def _export_model(project, model_id, output, root, target):
    plan, ports = isolated_model(project, model_id, target)
    generator = CodeGenerator(project.registry, root)
    generator._generate(plan, output)
    public = [{k: v for k, v in port.items() if k != "endpoint"} for port in ports.values()]
    (output / "model_ports.json").write_text(json.dumps(
        {"version": 1, "model": model_id, "ports": public}, indent=2, ensure_ascii=False) + "\n", encoding="utf8")
    releases = getattr(plan, 'model_releases', [])
    declarations = {}
    output_tasks = {}
    code = ['\n#include "orpheus_model.h"', 'static int mp_active;']
    if any(p['type'] == 'bulk' for p in ports.values()):
        code += ['#include <math.h>', '#include "orpheus_control.h"']
    reset = []
    demo = ['#include "orpheus_model.h"']
    deferred = {}

    def function(declaration, body):
        name = declaration.split('(', 1)[0].split('orpheus_model_', 1)[1]
        declarations[name] = declaration + ";"
        code.extend([declaration + " {", *["    " + line for line in body], "}"])

    if releases:
        _emit_callbacks(releases, code, function, demo)
        reset += ['if (!rc) ++mp_epoch;', 'mp_bound = 0;', 'orpheus_graph_set_release_handler(NULL, NULL);']
    demo += ['int main(void) {', '    if (orpheus_model_init()) return 1;']
    if releases:
        demo.append('    OrpheusModelCallbacks callbacks = {0};')
        for r in releases:
            demo.append(f"    callbacks.on_{r['release']} = on_{r['release']};")
        demo.append('    if (orpheus_model_set_callbacks(&callbacks)) return 2;')

    for key, port in ports.items():
        if port["direction"] == "output":
            code.append(f"static uint64_t mp_published_{key};")
            reset.append(f"mp_published_{key} = 0;")
            function(f"uint64_t orpheus_model_published_{key}(void)", [f"return mp_active ? mp_published_{key} : 0;"])
            if port["type"] == "audio":
                function(f"int orpheus_model_read_{key}(float* samples, uint32_t count)", [
                    *(["if (mp_notifying) return ORPHEUS_ERR_PROCESSING;"] if releases else []),
                    f"if (!mp_active || !mp_published_{key}) return ORPHEUS_ERR_PROCESSING;",
                    f'return orpheus_audio_read("capture_{key}", "out", samples, count);'])
            elif port["type"] == "bulk":
                count = port["channels"] * port["block_size"]
                code.append(f"static int mp_has_state_{key};")
                reset.append(f"mp_has_state_{key} = 0;")
                function(f"int orpheus_model_read_{key}(float* values, uint32_t count)", [
                    *(["if (mp_notifying) return ORPHEUS_ERR_PROCESSING;"] if releases else []),
                    f"if (!mp_active || !mp_has_state_{key}) return ORPHEUS_ERR_PROCESSING;",
                    f"if (!values || count != {count}u) return ORPHEUS_ERR_INVALID_ARG;",
                    f'return orpheus_control_get_bulk("capture_{key}", "values", values, count);'])
        elif port["type"] == "bulk":
            count = port["channels"] * port["block_size"]
            write = [f'return orpheus_control_write_bulk("supply_{key}", "values", values, count);']
            if port.get("semantic") == "scalar" or port.get("shape") == []:
                write = ["OrpheusValue v = {0};", "v.type = ORPHEUS_VALUE_FLOAT;", "v.value.f32 = values[0];",
                         f'return orpheus_control_set_value("supply_{key}", "value", v);']
            function(f"int orpheus_model_set_{key}(const float* values, uint32_t count)", [
                *(["if (mp_notifying) return ORPHEUS_ERR_PROCESSING;"] if releases else []),
                "if (!mp_active) return ORPHEUS_ERR_PROCESSING;",
                f"if (!values || count != {count}u) return ORPHEUS_ERR_INVALID_ARG;",
                "for (uint32_t i = 0; i < count; ++i)",
                "    if (!isfinite(values[i])) return ORPHEUS_ERR_INVALID_ARG;", *write])

    for key, tick in ports.items():
        if "drive" not in tick:
            continue
        task = next(t for t in plan.tasks if f"drive_{key}" in t["nodes"])
        sym = generator._sanitized_node_id(task["id"])
        # 一个驱动共享一个待提交序号。首路确定序号，后续错误提交可原地修正。
        code.extend([f"static uint64_t mp_seq_{key};", f"static int mp_started_{key}, mp_pending_{key};"])
        reset.append(f"mp_started_{key} = mp_pending_{key} = 0;")
        accept = [f"if (!mp_active || (mp_pending_{key} ? seq != mp_seq_{key} :",
                  f"        (mp_started_{key} && seq <= mp_seq_{key}))) return ORPHEUS_ERR_PROCESSING;"]
        if releases:
            accept.insert(0, 'if (mp_notifying) return ORPHEUS_ERR_PROCESSING;')
        triggered = tick["drive"]["mode"] == "triggered"
        if triggered:
            accept.append(f"if (mp_bound && (!pending_{sym} || seq != sequence_{sym}))"
                          " return ORPHEUS_ERR_PROCESSING;")
        trigger = accept.copy()
        if releases:
            trigger += ['if (!g_release_handler) return ORPHEUS_ERR_UNSUPPORTED;',
                        'if (mp_bound && g_release_handler != mp_notify) return ORPHEUS_ERR_PROCESSING;']
        submits = []
        demo_seq = f'pending_{key}.sequence' if triggered else '0'
        if triggered:
            trigger.append(f"if (!pending_{sym}) return ORPHEUS_ERR_PROCESSING;")
        for audio in tick["requires"]:
            code.append(f"static int mp_has_{audio};")
            reset.append(f"mp_has_{audio} = 0;")
            function(f"int orpheus_model_submit_{audio}(uint64_t seq, const float* samples, uint32_t count)", [
                *accept, f"if (mp_has_{audio}) return ORPHEUS_ERR_PROCESSING;",
                f'int rc = orpheus_audio_submit("supply_{audio}", "in", samples, count);',
                "if (rc) return rc;", f"mp_seq_{key} = seq;", f"mp_pending_{key} = mp_has_{audio} = 1;",
                "return ORPHEUS_OK;"])
            trigger.append(f"if (!mp_has_{audio}) return ORPHEUS_ERR_PROCESSING;")
            samples = f"ORPHEUS_AUDIO_{audio}_SAMPLES"
            submits += [f"    static float block_{audio}[{samples}];",
                        f"    if (orpheus_model_submit_{audio}({demo_seq}, block_{audio}, {samples})) return 2;"]
        for audio in tick["requires"]:
            trigger.append(f"mp_has_{audio} = 0;")
        trigger.extend([f"mp_started_{key} = 1;", f"mp_pending_{key} = 0;", f"mp_seq_{key} = seq;"])
        published = []
        for out, port in ports.items():
            if port["direction"] == "output" and f"capture_{out}" in task["nodes"]:
                output_tasks[out] = key
                calls = f"g_chain_task_{sym}_capture_{out}.calls"
                if "release" in port:
                    target = plan.node_configs["capture_" + out]["release_task"]
                    calls = "sequence_" + generator._sanitized_node_id(target)
                trigger.extend([f"mp_published_{out} = 0;", f"uint64_t before_{out} = {calls};"])
                published.append(f"mp_published_{out} = {calls} - before_{out};")
                if port["type"] == "bulk":
                    published.append(f"if (mp_published_{out}) mp_has_state_{out} = 1;")
        trigger += [f'int rc = orpheus_graph_process_task_{sym}({task["block_size"]}u);',
                    "if (rc) { mp_active = 0; return rc; }", *published, "return ORPHEUS_OK;"]
        entry = f"int orpheus_model_trigger_{key}(uint64_t seq)"
        if triggered:
            # 具名和旧入口共用执行逻辑，禁止在具名模式下走仅凭序号的入口。
            code.extend([f"static int mp_trigger_{key}(uint64_t seq) {{",
                         *["    " + line for line in trigger], "}"])
            function(entry, ["if (mp_bound) return ORPHEUS_ERR_PROCESSING;",
                             f"return mp_trigger_{key}(seq);"])
            function(f"int orpheus_model_run_{key}(OrpheusRequest_{key} request)", [
                f"if (!mp_bound || request.epoch != mp_epoch || request.sequence != sequence_{sym})",
                "    return ORPHEUS_ERR_PROCESSING;",
                f"return mp_trigger_{key}(request.sequence);"])
            deferred[key] = submits
        else:
            function(entry, trigger)
            demo.extend(submits)
            demo.append(f"    if (orpheus_model_trigger_{key}(0)) return 3;")

    function("int orpheus_model_init(void)", [
        *(["if (mp_notifying) return ORPHEUS_ERR_PROCESSING;"] if releases else []),
        "int rc = orpheus_graph_init(ORPHEUS_GRAPH_SAMPLE_RATE, ORPHEUS_GRAPH_BLOCK_SIZE);",
        "mp_active = !rc;", *reset, "return rc;"])
    function("void orpheus_model_teardown(void)", [
        *(["if (mp_notifying) return;"] if releases else []),
        "mp_active = 0;", "orpheus_graph_teardown();"])
    if deferred:
        demo += ['    /* 串行交付，处理目标任务继续释放的请求。 */', '    for (;;) {']
        for key, submits in deferred.items():
            demo += [f'        if (pending_{key}.sequence) {{', *['        ' + line for line in submits],
                     f'            if (orpheus_model_run_{key}(pending_{key})) return 4;',
                     f'            pending_{key}.sequence = 0;', '            continue;', '        }']
        demo += ['        break;', '    }']
    demo.extend(["    orpheus_model_teardown();", "    return 0;", "}"])
    header = _model_header(model_id, ports, releases, declarations, output_tasks)
    for path, lines, mode in (("include/orpheus_model.h", header, "w"), ("src/main.c", demo, "w"),
                              ("src/orpheus_graph.c", code, "a")):
        with (output / path).open(mode, encoding="utf8", newline="\n") as file:
            file.write("\n".join(lines) + "\n")
    return plan
