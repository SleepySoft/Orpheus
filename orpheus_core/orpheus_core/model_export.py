"""独立生成与环境无关的模型目录、具名 C 入口和最小调用示例。"""
import json

from .model_ports import isolated_model
from .generator import CodeGenerator


def export_model(project, model_id, output, root, target="auto"):
    plan, ports = isolated_model(project, model_id, target)
    generator = CodeGenerator(project.registry, root)
    generator.generate(plan, output)
    public = [{k: v for k, v in port.items() if k != "endpoint"} for port in ports.values()]
    (output / "model_ports.json").write_text(json.dumps(
        {"version": 1, "model": model_id, "ports": public}, indent=2, ensure_ascii=False) + "\n", encoding="utf8")
    header = ['#pragma once', '#include <stdint.h>', '#ifdef __cplusplus', 'extern "C" {', '#endif',
              '/* 同一实例串行调用。每个驱动独立使用严格递增的块序号。 */']
    code = ['\n#include "orpheus_model.h"', 'static int mp_active;']
    reset = []
    demo = ['#include "orpheus_model.h"', 'int main(void) {', '    if (orpheus_model_init()) return 1;']

    if getattr(plan, "model_releases", None):
        header.insert(1, '#include "orpheus_graph.h"')
        demo[1:1] = [
            '/* 最小示例只记录请求。实际适配器在返回后调用对应 trigger 入口。 */',
            'static int notify(void* user, const char* endpoint, const char* task, uint64_t seq) {',
            '    (void)user; (void)endpoint; (void)task; (void)seq; return 0;',
            '}',
        ]
        demo.append('    orpheus_graph_set_release_handler(notify, 0);')

    def function(declaration, body):
        header.append(declaration + ";")
        code.extend([declaration + " {", *["    " + line for line in body], "}"])

    for key, port in ports.items():
        if port["direction"] == "output":
            code.append(f"static uint64_t mp_published_{key};")
            reset.append(f"mp_published_{key} = 0;")
            function(f"uint64_t orpheus_model_published_{key}(void)", [f"return mp_active ? mp_published_{key} : 0;"])
            if port["type"] == "audio":
                header.append(f"/* {port['samples']} 个交错 f32 样本，本次发布后可读。 */")
                function(f"int orpheus_model_read_{key}(float* samples, uint32_t count)", [
                    f"if (!mp_active || !mp_published_{key}) return ORPHEUS_ERR_PROCESSING;",
                    f'return orpheus_audio_read("capture_{key}", "out", samples, count);'])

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
        trigger = accept.copy()
        demo_start = len(demo)
        if tick["drive"]["mode"] == "triggered":
            trigger.append(f"if (!pending_{sym}) return ORPHEUS_ERR_PROCESSING;")
        for audio in tick["requires"]:
            count = ports[audio]["samples"]
            code.append(f"static int mp_has_{audio};")
            reset.append(f"mp_has_{audio} = 0;")
            header.append(f"/* 准备 {count} 个交错 f32 样本，成功后调用 trigger_{key}。 */")
            function(f"int orpheus_model_submit_{audio}(uint64_t seq, const float* samples, uint32_t count)", [
                *accept, f"if (mp_has_{audio}) return ORPHEUS_ERR_PROCESSING;",
                f'int rc = orpheus_audio_submit("supply_{audio}", "in", samples, count);',
                "if (rc) return rc;", f"mp_seq_{key} = seq;", f"mp_pending_{key} = mp_has_{audio} = 1;",
                "return ORPHEUS_OK;"])
            trigger.append(f"if (!mp_has_{audio}) return ORPHEUS_ERR_PROCESSING;")
            demo.extend([f"    static float block_{audio}[{count}];",
                         f"    if (orpheus_model_submit_{audio}(0, block_{audio}, {count})) return 2;"])
        for audio in tick["requires"]:
            trigger.append(f"mp_has_{audio} = 0;")
        trigger.extend([f"mp_started_{key} = 1;", f"mp_pending_{key} = 0;", f"mp_seq_{key} = seq;"])
        published = []
        for out, port in ports.items():
            if port["direction"] == "output" and f"capture_{out}" in task["nodes"]:
                calls = f"g_chain_task_{sym}_capture_{out}.calls"
                if "release" in port:
                    target = plan.node_configs["capture_" + out]["release_task"]
                    calls = "sequence_" + generator._sanitized_node_id(target)
                trigger.extend([f"mp_published_{out} = 0;", f"uint64_t before_{out} = {calls};"])
                published.append(f"mp_published_{out} = {calls} - before_{out};")
        trigger += [f'int rc = orpheus_graph_process_task_{sym}({task["block_size"]}u);',
                    "if (rc) { mp_active = 0; return rc; }", *published, "return ORPHEUS_OK;"]
        function(f"int orpheus_model_trigger_{key}(uint64_t seq)", trigger)
        if tick["drive"]["mode"] == "triggered":
            del demo[demo_start:]
        else:
            demo.append(f"    if (orpheus_model_trigger_{key}(0)) return 3;")

    function("int orpheus_model_init(void)", [
        "int rc = orpheus_graph_init(ORPHEUS_GRAPH_SAMPLE_RATE, ORPHEUS_GRAPH_BLOCK_SIZE);",
        "mp_active = !rc;", *reset, "return rc;"])
    function("void orpheus_model_teardown(void)", ["mp_active = 0;", "orpheus_graph_teardown();"])
    demo.extend(["    orpheus_model_teardown();", "    return 0;", "}"])
    header.extend(['#ifdef __cplusplus', '}', '#endif'])
    for path, lines, mode in (("include/orpheus_model.h", header, "w"), ("src/main.c", demo, "w"),
                              ("src/orpheus_graph.c", code, "a")):
        with (output / path).open(mode, encoding="utf8", newline="\n") as file:
            file.write("\n".join(lines) + "\n")
    return plan
