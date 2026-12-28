"""ADR-0026 模型资源字典和静态内存布局。"""
import json
import shutil
from pathlib import Path

from .model_resources import KINDS


def generate_resources(generator, plan, include, src):
    layout = plan.resources or dict(entries=[], fingerprint="", tune_bytes=0)
    entries = layout["entries"]
    (src.parent / "model_resources.json").write_text(
        json.dumps(layout, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
    shutil.copyfile(generator.project_root / "orpheus_abi/include/orpheus_resource.h",
                    include / "orpheus_resource.h")
    templates = Path(__file__).parent / "templates"
    shutil.copyfile(templates / "orpheus_resources.h", include / "orpheus_resources.h")
    for kind in KINDS:
        lines = ["#pragma once", "#include <stdint.h>", ""]
        for e in entries:
            if e["kind"] == kind:
                lines.append(f'#define {e["symbol"]} UINT32_C(0x{e["id"]:08X})')
        (include / f"orpheus_{kind.lower()}_ids.h").write_text("\n".join(lines) + "\n", encoding="utf8")
    lines = [
        '#include "orpheus_resources.h"',
        f'static const size_t resource_count = {len(entries)}u;',
        f'static OrpheusResourceBinding resource_bindings[{max(1, len(entries))}];',
        f'static uint32_t tune_words[{max(1, (layout["tune_bytes"] + 3)//4)}];',
        f'const char* orpheus_resource_fingerprint(void) {{ return "{layout["fingerprint"]}"; }}',
        'static const OrpheusResource resource_items[] = {',
    ]
    init = ['static int resource_init(void) {', '    int rc;',
            '    memset(tune_words, 0, sizeof(tune_words));']
    for i, e in enumerate(entries):
        node = e["node"]
        key = e.get("target", e["key"])
        fields = [e["id"], e["size"], e.get("offset", 0), e.get("count", 0),
                  ("slot", "memory", "slice", "port").index(e["source"]),
                  ("float", "int", "bool", "string", "bytes").index(e["type"]),
                  {"read": 1, "write": 2, "read_write": 3}[e["access"]], int(e.get("bulk", False))]
        lines.append('    { ' + ', '.join(f'{x}u' for x in fields) +
                     f', "{generator._c_escape(node)}", "{generator._c_escape(key)}" }},')
        base, length = "tune_words", "sizeof(tune_words)"
        if e["source"] in ("memory", "slice"):
            sym = generator._sanitized_node_id(node)
            base, length = f"g_state_{sym}", f"g_iface_{sym}->get_descriptor()->state_size"
        elif e["source"] == "port":
            init.append(f'    static uint8_t port_{i}[{e["size"] * e["blocks"]}];')
            init.append(f'    static OrpheusProbeBlock records_{i}[{e["blocks"]}];')
            base, length = f"port_{i}", f"sizeof(port_{i})"
        init.extend([f'    rc = resource_bind_item({i}, {base}, {length});', '    if (rc) return rc;'])
        if e["source"] == "port":
            init.extend([f'    memset(records_{i}, 0, sizeof(records_{i}));',
                         f'    resource_bindings[{i}].history = records_{i};',
                         f'    resource_bindings[{i}].blocks = {e["blocks"]}u;'])
    if not entries:
        lines.append("    {0},")
    lines += ['};', (templates / "resources.inc").read_text("utf8"), *init, '    return ORPHEUS_OK;', '}']
    (src / "orpheus_resources.inc").write_text("\n".join(lines) + "\n", encoding="utf8")
