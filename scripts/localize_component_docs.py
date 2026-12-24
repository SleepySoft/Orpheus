"""生成内置组件的多语言参考文档（README.<lang>.md）。

- 元数据来自 component.yaml，并用同目录的 component.<lang>.yaml 覆盖显示字段。
- README.<lang>.md 中存在 <!-- ORPHEUS_LOCALIZED_REFERENCE --> 标记时，只重写标记之后的内容，
  保留标记之前人工维护的说明文字；不存在标记时整篇按声明生成。
- 用法：python scripts/localize_component_docs.py --lang en [--write]
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "orpheus_core"))

from orpheus_core.i18n import apply_component_locale, localized_component_sidecar, normalize_language  # noqa: E402
from orpheus_core.registry import Registry  # noqa: E402

BUILTINS = ROOT / "components" / "orpheus" / "builtin"
MARKER = "<!-- ORPHEUS_LOCALIZED_REFERENCE -->"

LABELS = {
    "en": {
        "id": "Component ID",
        "overview": "Overview",
        "ports": "Ports",
        "port": "Port", "direction": "Direction & payload", "channels": "Channels / per-call size", "trigger": "Trigger & conditions",
        "parameters": "Parameters",
        "parameter": "Parameter", "meaning": "Meaning & type", "default": "Default", "range_label": "Range or shape", "access": "Update & access",
        "files": "Source and declaration",
        "files_note": "The canonical declaration is `component.yaml`; this document is generated from the declaration and `{sidecar}`.",
        "follow_input": "follows valid input/config",
        "direction": "Direction", "payload": "Payload", "output": "output", "input": "input",
        "triggers": "Triggers processing when data arrives",
        "delivers": "Delivered on outlet #{0}",
        "latest": "Latest-value input (does not drive processing)",
        "optional": "Optional",
        "unit": "unit {0}",
        "range": "range [{0}, {1}]",
        "no_range": "per declaration and algorithm validation",
        "pol_policy": {
            "immediate": "Immediate update",
            "block_boundary": "Block-boundary update",
            "smoothed": "Smoothed update per implementation",
            "transactional": "Transactional update",
            "restart_required": "Takes effect after restart/re-prepare",
        },
        "readable": "readable", "writable": "writable", "bindable": "bindable control target", "control_source": "control source",
        "signature": "changes port signature", "array": "array resource", "readonly": "read-only",
        "ports_unknown": "No explicit ports declared.",
    },
}


def fmt_value(value):
    if isinstance(value, float):
        return repr(value)
    if isinstance(value, bool):
        return "true" if value else "false"
    if value == "":
        return '""'
    return str(value)


def port_rows(manifest, text):
    rows = []
    for port in manifest.get("ports", []):
        direction = port.get("direction", "")
        kind = port.get("type", "")
        payload_parts = [direction, kind]
        if port.get("sample_format"):
            payload_parts.append(str(port["sample_format"]))
        payload = " / ".join(part for part in payload_parts if part)
        channels = port.get("channels", 1)
        size_parts = [f"{channels} ch"]
        if "block_size" in port:
            size_parts.append(f"block_size {port['block_size']}")
        else:
            size_parts.append(text["follow_input"])
        if port.get("count"):
            size_parts.append(f"count {port['count']}")
        if port.get("timing") == "latest":
            trigger = text["latest"]
        elif port.get("process"):
            trigger = text["triggers"]
        elif "drive_port_no" in port:
            trigger = text["delivers"].format(port["drive_port_no"])
            if port.get("drive_divide"):
                trigger += f" (divide {port['drive_divide']})"
        elif direction == "input":
            trigger = text["input"]
        else:
            trigger = text["output"]
        flags = []
        if port.get("optional"):
            flags.append(text["optional"])
        if flags:
            trigger += "; " + ", ".join(flags)
        name = port.get("name") or port.get("id")
        rows.append(f"| `{port.get('id')}` | {payload} | {' × '.join(size_parts)} | {trigger} |")
    return rows


def parameter_rows(manifest, text):
    rows = []
    for param in manifest.get("parameters", []):
        name = param.get("name") or param.get("id")
        meaning = f"{name} / {param.get('type', '')}"
        if param.get("description"):
            meaning += f". {param['description']}"
        default = fmt_value(param.get("default"))
        bounds = []
        if "range" in param and isinstance(param["range"], list) and len(param["range"]) == 2:
            bounds.append(text["range"].format(fmt_value(param["range"][0]), fmt_value(param["range"][1])))
        shape = param.get("shape")
        if shape:
            bounds.append("shape " + str(shape).replace("'", ""))
        if param.get("count"):
            bounds.append(f"count {param['count']}")
        if not bounds:
            bounds.append(text["no_range"])
        if param.get("unit"):
            bounds.insert(0, text["unit"].format(param["unit"]))
        policy = text["pol_policy"].get(param.get("update_policy"), param.get("update_policy") or "")
        access = [policy]
        if param.get("bindable"):
            access.append(text["bindable"])
        if param.get("control_source"):
            access.append(text["control_source"])
        if param.get("affects_signature"):
            access.append(text["signature"])
        if param.get("kind") == "bulk" or param.get("bulk"):
            access.append(text["array"])
        if param.get("readonly") or param.get("access") == "read":
            access.append(text["readonly"])
        rows.append(
            f"| `{param.get('id')}` | {meaning} | {default} | {'; '.join(bounds)} | {'; '.join(a for a in access if a)} |")
    return rows


def render_reference(info, lang, text, sidecar_name):
    manifest = info.manifest
    display = {"name": manifest.get("name", info.id), "category": manifest.get("category", ""),
               "description": manifest.get("description", "")}
    overlay = {}
    sidecar = localized_component_sidecar(info.root_dir, lang)
    if sidecar is not None:
        try:
            import yaml
            loaded = yaml.safe_load(sidecar.read_text(encoding="utf-8")) or {}
            overlay = loaded if isinstance(loaded, dict) else {}
        except Exception:
            overlay = {}
    if overlay:
        for key in ("name", "category", "description"):
            if isinstance(overlay.get(key), str) and overlay[key].strip():
                display[key] = overlay[key]
        merged = {**manifest, "ports": [dict(p) for p in manifest.get("ports", [])],
                  "parameters": [dict(p) for p in manifest.get("parameters", [])]}
        apply_component_locale(merged, overlay)
        manifest_view = merged
    else:
        manifest_view = manifest
    lines = [
        f"# {display['name']}",
        "",
        f"{text['id']}: `{info.id}`.",
        "",
        f"## {text['overview']}",
        "",
        display["description"],
        "",
        f"## {text['ports']}",
        "",
        f"| {text['port']} | {text['direction']} | {text['channels']} | {text['trigger']} |",
        "|---|---|---|---|",
        *port_rows(manifest_view, text),
        "",
        f"## {text['parameters']}",
        "",
        f"| {text['parameter']} | {text['meaning']} | {text['default']} | {text['range_label']} | {text['access']} |",
        "|---|---|---|---|---|",
        *parameter_rows(manifest_view, text),
        "",
        f"## {text['files']}",
        "",
        text["files_note"].format(sidecar=sidecar_name),
        "",
    ]
    return "\n".join(lines) + "\n"


def build(lang: str, write: bool = False) -> list[Path]:
    lang = normalize_language(lang)
    base = lang.split("-")[0].lower() if lang else "en"
    text = LABELS.get(base) or LABELS["en"]
    registry = Registry()
    changed = []
    for manifest in sorted(BUILTINS.glob("*/component.yaml")) + sorted(BUILTINS.glob("*/*.component.yaml")):
        info = registry.add_manifest(manifest)
        if not info.id.startswith("orpheus.builtin."):
            continue
        sidecar = localized_component_sidecar(info.root_dir, lang)
        sidecar_name = sidecar.name if sidecar is not None else f"component.{lang}.yaml"
        reference = render_reference(info, lang, text, sidecar_name)
        target = info.root_dir / f"README.{lang}.md"
        if target.is_file():
            existing = target.read_text(encoding="utf-8")
            if MARKER in existing:
                content = existing.split(MARKER, 1)[0] + MARKER + "\n\n" + reference
            else:
                content = reference
        else:
            content = reference
        if write:
            if not target.is_file() or target.read_text(encoding="utf-8") != content:
                target.write_text(content, encoding="utf-8", newline="\n")
                changed.append(target)
        else:
            changed.append(target)
    return changed


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="生成内置组件的多语言参考文档")
    parser.add_argument("--lang", default="en", help="语言代码（例如 en、en-US）")
    parser.add_argument("--write", action="store_true", help="写入 README.<lang>.md；缺省只预览")
    args = parser.parse_args(argv)
    changed = build(args.lang, args.write)
    print(f"{'已写入' if args.write else '待更新'} {len(changed)} 份 README.{normalize_language(args.lang)}.md")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())