"""Code generator: produce a standalone C/C++ project from an Execution Plan."""

from __future__ import annotations

import json
import re
import shutil
from fractions import Fraction
from pathlib import Path
from typing import Any

from orpheus_core.compiler import CompileError, ExecutionPlan
from orpheus_core.generated_output import GeneratedChanges, generated_output
from orpheus_core.parameter_catalog import ID_SLOT_MODULE, id_value
from orpheus_core.project import Project
from orpheus_core.registry import Registry
from orpheus_core.bridge.identity import wire_map_entries


_C_CPP_KEYWORDS = frozenset("""
alignas alignof and and_eq asm auto bitand bitor bool break case catch char
char16_t char32_t class compl const constexpr const_cast continue decltype default
delete do double dynamic_cast else enum explicit export extern false float for
friend goto if inline int long mutable namespace new noexcept not not_eq nullptr
operator or or_eq private protected public register reinterpret_cast restrict
return short signed sizeof static static_assert static_cast struct switch template
this thread_local throw true try typedef typeid typename union unsigned using
virtual void volatile wchar_t while xor xor_eq
_Alignas _Alignof _Atomic _Bool _Complex _Generic _Imaginary _Noreturn
_Static_assert _Thread_local
""".split())


class CodeGenerator:
    def __init__(self, registry: Registry, project_root: Path):
        self.registry = registry
        self.project_root = project_root

    def _component_target_name(self, component_id: str) -> str:
        return component_id.replace(".", "_")

    def _component_headers(self, component_id: str) -> list[str]:
        info = self.registry.get(component_id)
        headers = info.manifest.get("headers") if info else None
        if headers:
            if info is not None and "interfaces" in info.manifest:
                target = self._component_target_name(component_id)
                return [f'{target}/{str(header).replace(chr(92), "/")}' for header in headers]
            return [str(header).replace("\\", "/").removeprefix("include/") for header in headers]
        if info is not None and info.package_type == "binary":
            return []
        return [f'orpheus_{component_id.replace("orpheus.builtin.", "")}.h']

    def _sanitized_node_id(self, node_id: str) -> str:
        # 带前缀的符号片段保持稳定，裸成员名另行转义关键字。
        return re.sub(r"[^A-Za-z0-9_]", "_", node_id)

    def _arena_member_id(self, node_id: str) -> str:
        identifier = self._sanitized_node_id(node_id)
        # 同时转义保留前缀，避免 inline 与用户原有 orpheus_id_inline 撞名。
        if (not identifier or identifier[0].isdigit() or identifier in _C_CPP_KEYWORDS
                or identifier.startswith("orpheus_id_")):
            return "orpheus_id_" + identifier
        return identifier

    @staticmethod
    def _c_escape(value: str) -> str:
        escapes = {
            "\\": "\\\\", '"': '\\"', "\n": "\\n", "\r": "\\r",
            "\t": "\\t", "\b": "\\b", "\f": "\\f",
        }
        output: list[str] = []
        for char in value:
            if char in escapes:
                output.append(escapes[char])
            elif ord(char) < 32 or ord(char) == 127:
                output.append(f"\\{ord(char):03o}")
            else:
                output.append(char)
        return "".join(output)

    @classmethod
    def _c_string_literal(cls, value: str, chunk_size: int = 1024) -> str:
        """Return one or more adjacent C string literals with bounded token size."""
        text = str(value)
        if not text:
            return '""'
        chunks = [text[index:index + chunk_size] for index in range(0, len(text), chunk_size)]
        return "\n        ".join(f'"{cls._c_escape(chunk)}"' for chunk in chunks)

    @staticmethod
    def _schedule_tick(plan: ExecutionPlan) -> int:
        """静态调度主步长（图速率帧）；旧 plan 无 schedule 时回退 plan.block_size。"""
        schedule = getattr(plan, "schedule", None) or {}
        return int(schedule.get("tick", 0) or plan.block_size)

    @staticmethod
    def _host_audio_nodes(plan: ExecutionPlan) -> list[tuple[str, bool]]:
        return [
            (nid, binding["access"] == "write")
            for nid in plan.execution_order
            if (cfg := plan.node_configs[nid])["component"] in (
                "orpheus.builtin.host_audio", "orpheus.builtin.buffer_source",
                "orpheus.builtin.embed_in", "orpheus.builtin.embed_out",
                "orpheus.builtin.sport_tdm_in", "orpheus.builtin.sport_tdm_out",
            )
            for binding in cfg.get("host_ports", [])
        ]

    @staticmethod
    def _host_audio_ports(plan: ExecutionPlan) -> list[tuple[str, dict]]:
        return [(nid, port) for nid in plan.execution_order
                for port in plan.node_configs[nid].get("host_ports", [])]

    @staticmethod
    def _signal_type(sample_format: str) -> tuple[str, str]:
        if sample_format == "f32":
            return "float", "ORPHEUS_FORMAT_F32"
        if sample_format == "i32":
            return "int32_t", "ORPHEUS_FORMAT_I32"
        raise ValueError(f"不支持的信号缓冲格式：{sample_format}")

    # ------------------------------------------------------------ ID / 模块布局辅助

    def _state_type(self, node_id: str, plan: ExecutionPlan) -> str | None:
        info = self.registry.get(plan.node_configs[node_id]["component"])
        return info.manifest.get("state_type") if info else None

    def _arena_member_chain(self, node_id: str) -> str:
        """叶子在嵌套 arena 中的成员链（模块段.叶子段），如 front.eq_bank.bq。"""
        return ".".join(self._arena_member_id(seg) for seg in node_id.split("__"))

    def _state_ref(self, node_id: str, plan: ExecutionPlan) -> str | None:
        """叶子状态表达式：&g_arena.<成员链>；无公开状态结构体时返回 None。"""
        if self._state_type(node_id, plan) is None:
            return None
        return "&g_arena." + self._arena_member_chain(node_id)

    def _camel(self, s: str) -> str:
        """任意分隔名 → CamelCase 标识符（模块/参数宏名用）。"""
        return "".join(p[:1].upper() + p[1:] for p in re.split(r"[^A-Za-z0-9]+", s) if p)

    def _module_children(self, modules: dict[str, dict], path: str) -> list[str]:
        prefix = path + "__" if path else ""
        return sorted(
            q for q in modules
            if q != path and q.startswith(prefix) and "__" not in q[len(prefix):]
        )

    def _module_type_name(self, path: str) -> str:
        return "OrpheusArena" if not path else "OrpheusMod_" + self._camel(path)

    def _module_member(self, path: str) -> str:
        return self._arena_member_id(path.split("__")[-1])

    def _ctype_of(self, ptype: str) -> str:
        return {"float": "float", "int": "int32_t", "bool": "bool",
                "string": "const char*"}.get(ptype, "float")

    def _value_type_of(self, ptype: str) -> str:
        return {"float": "ORPHEUS_VALUE_FLOAT", "int": "ORPHEUS_VALUE_INT",
                "bool": "ORPHEUS_VALUE_BOOL",
                "string": "ORPHEUS_VALUE_STRING"}.get(ptype, "ORPHEUS_VALUE_FLOAT")

    def _bytes_of(self, ctype: str) -> int:
        return {"float": 4, "int32_t": 4, "bool": 1, "const char*": 8}.get(ctype, 4)

    def _id_map_by_module(self, plan: ExecutionPlan) -> dict[int, list[dict]]:
        """plan.id_map 按模块 id 分组（保持 id_map 顺序 = 模块内槽顺序）。"""
        by_module: dict[int, list[dict]] = {}
        for entry in plan.id_map:
            by_module.setdefault((entry["id"] >> 16) & 0xFF, []).append(entry)
        return by_module

    def _point_macro_name(self, module: dict, p: dict) -> str:
        """数据点宏名：模块Camel + (叶子Camel，仅模块多叶子时) + 参数Camel。
        单叶子模块（如 front__eq_bank）得到公司风格的 模块+参数 命名。"""
        mod_camel = self._camel(module["path"])
        param_camel = self._camel(p["id"])
        include_node = len(module.get("leaves", [])) > 1
        if include_node:
            node_camel = self._camel(p["node"].split("__")[-1])
            return f"{mod_camel}{node_camel}{param_camel}"
        return f"{mod_camel}{param_camel}"

    def generate(self, plan: ExecutionPlan, output_dir: Path) -> GeneratedChanges:
        """Render a complete project and report actually changed output paths."""
        changes = GeneratedChanges()
        with generated_output(output_dir, changes) as stage:
            self._generate(plan, stage)
        return changes

    def _generate(self, plan: ExecutionPlan, output_dir: Path) -> None:
        """Generate into a clean, unpublished output tree."""
        if plan.graph_parameter_slots and plan.flow_mode != "task_sequence":
            raise CompileError("代码生成的图参数槽需要显式 Task")
        from orpheus_core.component_codegen import check_generated
        from orpheus_core.resolve import resolve_implementations

        node_components = {node: cfg["component"] for node, cfg in plan.node_configs.items()}
        for node, component_id in node_components.items():
            info = self.registry.get(component_id)
            if info and info.manifest.get("test_fixture"):
                raise CompileError(f"节点 {node} 使用测试夹具 {component_id}，不能生成代码")
        implementations = plan.implementations if plan.backend == "generated" else resolve_implementations(
            self.registry, node_components, plan.target, "generated")
        for component_id, implementation in implementations.items():
            info = self.registry.get(component_id)
            if implementation["kind"] == "source" and info is not None and "interfaces" in info.manifest:
                check_generated(info.manifest_path)
        output_dir = Path(output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)

        components_dir = output_dir / "components"
        src_dir = output_dir / "src"
        include_dir = output_dir / "include"
        for d in [components_dir, src_dir, include_dir]:
            d.mkdir(parents=True, exist_ok=True)

        # win 实时宿主模式：图含设备组件（device_in/device_out）时，生成 miniaudio
        # 设备时钟宿主（模板 host_win.c 原样复制，协议与 rt_host 一致）；否则保持
        # 文件时钟/嵌入骨架。平台解析（resolve.py）已保证设备组件只在 win 下出现。
        device_in_nodes = [
            nid for nid in plan.execution_order
            if plan.node_configs[nid]["component"] == "orpheus.builtin.device_in"
        ]
        device_out_nodes = [
            nid for nid in plan.execution_order
            if plan.node_configs[nid]["component"] == "orpheus.builtin.device_out"
        ]
        win_host = bool(device_in_nodes or device_out_nodes)

        # The generated project must be self-contained: vendor the ABI header.
        abi_header = self.project_root / "orpheus_abi" / "include" / "orpheus_abi.h"
        shutil.copy2(abi_header, include_dir / "orpheus_abi.h")
        shutil.copy2(abi_header.with_name("orpheus_chain.h"), include_dir / "orpheus_chain.h")
        shutil.copy2(abi_header.with_name("orpheus_fault.h"), include_dir / "orpheus_fault.h")
        for header in ("orpheus_audio_output.h", "orpheus_process_gate.h"):
            shutil.copy2(abi_header.with_name(header), include_dir / header)
        shutil.copy2(abi_header.with_name("orpheus_gain_array.h"), include_dir / "orpheus_gain_array.h")
        if plan.target == "adsp21593":
            generated_abi = include_dir / "orpheus_abi.h"
            generated_abi.write_text(
                "#ifndef ORPHEUS_API\n#define ORPHEUS_API\n#endif\n" +
                generated_abi.read_text(encoding="utf-8"),
                encoding="utf-8",
            )

        # Collect unique components
        component_ids = sorted(set(node_components.values()))

        # Copy component sources (plan 组件 + 依赖闭包)
        for cid, implementation in sorted(implementations.items()):
            info = self.registry.get(cid)
            comp_target = self._component_target_name(cid)
            comp_out = components_dir / comp_target
            comp_out.mkdir(parents=True, exist_ok=True)
            if (info.root_dir / "include").is_dir():
                shutil.copytree(info.root_dir / "include", comp_out / "include", dirs_exist_ok=True)
            if implementation["kind"] == "binary":
                artifact = Path(implementation["artifact"])
                shutil.copy2(artifact, comp_out / ("prebuilt" + artifact.suffix.lower()))
                for header in info.manifest.get("headers", []):
                    target = comp_out / header
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(info.root_dir / header, target)
            else:
                for folder in ("src", "generated", "user"):
                    if (info.root_dir / folder).is_dir():
                        shutil.copytree(info.root_dir / folder, comp_out / folder, dirs_exist_ok=True)
                entry_name = self._component_target_name(cid) + "_get_interface"
                for source in implementation["sources"]:
                    source_path = comp_out / source
                    if Path(source).parts[0] not in ("src", "generated", "user"):
                        source_path.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(info.root_dir / source, source_path)
                    if source_path.suffix.lower() not in (".c", ".cc", ".cpp"):
                        continue
                    source_text = source_path.read_text(encoding="utf-8")
                    if "ORPHEUS_ENTRY_NAME" not in source_text:
                        continue
                    source_path.write_text(
                        f"#define ORPHEUS_ENTRY_NAME {entry_name}\n" + source_text,
                        encoding="utf-8",
                    )
            # Third-party deps declared in the manifest are copied into the
            # component include dir so generated projects stay self-contained.
            if "miniaudio" in info.manifest.get("deps", []):
                ma_header = self.project_root / "third_party" / "miniaudio.h"
                (comp_out / "include").mkdir(exist_ok=True)
                shutil.copy2(ma_header, comp_out / "include" / "miniaudio.h")

        # 图实现与宿主解耦：orpheus_graph.c 只放状态/初始化链/调用链；main.c 是最小
        # 集成示例，复杂命令行验证能力独立放在 host_cli.c。
        link_nodes = self.uart_bridges(plan)
        self._generate_graph_c(plan, component_ids, src_dir / "orpheus_graph.c",
                               link_nodes, win_host=win_host,
                               device_in_nodes=device_in_nodes,
                               device_out_nodes=device_out_nodes)
        self._generate_minimal_main_c(plan, src_dir / "main.c")
        if not win_host and plan.target != "adsp21593":
            self._generate_host_cli_c(plan, link_nodes, src_dir / "host_cli.c")
        task_decls: list[str] = []
        if any(c.get("release_policy") == "external" for c in plan.node_configs.values()):
            task_decls.extend([
                '/* 只通知宿主，返回成功后由宿主串行调用目标入口。 */',
                'typedef int (*OrpheusReleaseHandler)(void*, const char*, const char*, uint64_t);',
                'void orpheus_graph_set_release_handler(OrpheusReleaseHandler handler, void* user);',
            ])
        if any(task.get("trigger_group") for task in getattr(plan, "tasks", [])):
            task_decls.extend([
                'typedef struct OrpheusExternalTriggerContext {',
                '    uint64_t epoch;',
                '    uint64_t frame_index;',
                '    uint64_t sequence;',
                '    uint32_t frames;',
                '    uint32_t flags;',
                '} OrpheusExternalTriggerContext;',
                'typedef struct OrpheusTriggerStats {',
                '    uint64_t calls;',
                '    uint64_t sequence_errors;',
                '    uint64_t frame_errors;',
                '} OrpheusTriggerStats;',
            ])
        for task in getattr(plan, "tasks", []):
            task_sym = self._sanitized_node_id(task["id"])
            task_decls.append(
                f'int orpheus_generated_process_task_{task_sym}(uint32_t frame_count);'
            )
            if task.get("trigger_group"):
                task_decls.extend([
                    f'int orpheus_generated_process_task_{task_sym}_at(',
                    '    uint32_t frame_count, const OrpheusExternalTriggerContext* trigger);',
                    f'const OrpheusTriggerStats* orpheus_generated_trigger_stats_{task_sym}(void);',
                ])
        gen_h = [
            '#ifndef ORPHEUS_GRAPH_H',
            '#define ORPHEUS_GRAPH_H',
            '#include "orpheus_fault.h"',
            'void orpheus_generated_quiesce(void);',
            'bool orpheus_generated_quiesced(void);',
            'size_t orpheus_generated_fault_count(void);',
            'const char* orpheus_generated_fault_name(size_t index);',
            'int orpheus_generated_fault_get(size_t index, OrpheusFaultRecord* out);',
            'int orpheus_generated_fault_clear(size_t index, uint32_t generation, uint32_t mask);',
            '#include "orpheus_abi.h"',
            '/* 图模块唯一公开接口；可从用户 main、音频回调或中断调度器调用。 */',
            'typedef struct OrpheusGraphError {',
            '    const char* operation;',
            '    const char* node;',
            '    const char* component;',
            '    int code;',
            '} OrpheusGraphError;',
            f'#define ORPHEUS_GRAPH_SAMPLE_RATE {plan.sample_rate}u',
            f'#define ORPHEUS_GRAPH_BLOCK_SIZE {plan.block_size}u',
            f'#define ORPHEUS_GRAPH_TICK {self._schedule_tick(plan)}u',
            'int orpheus_generated_init(uint32_t sample_rate, uint32_t block_size);',
            '/* 每次调用推进一个编译期调度 tick；设备回调帧数不同时由宿主分块。 */',
            'int orpheus_generated_process(uint32_t frame_count);',
            *task_decls,
            'void orpheus_generated_teardown(void);',
            'void* orpheus_arena_base(void);',
            'const OrpheusGraphError* orpheus_graph_last_error(void);',
            '/* 推荐名称；orpheus_generated_* 保留为二进制兼容入口。 */',
            '#define orpheus_graph_init orpheus_generated_init',
            '#define orpheus_graph_process orpheus_generated_process',
            '#define orpheus_graph_teardown orpheus_generated_teardown',
            *[
                f'#define orpheus_graph_process_task_{self._sanitized_node_id(task["id"])} '
                f'orpheus_generated_process_task_{self._sanitized_node_id(task["id"])}'
                for task in getattr(plan, "tasks", [])
            ],
        ]
        gen_h.extend([
            '/* 按节点/端口访问声明的宿主音频接口；样本数必须等于该端口有效尺寸。',
            ' * 只交付/读取，不触发组件；与所属Task串行，已接上游输入禁止宿主写入。 */',
            'int orpheus_audio_submit(const char* node, const char* port, const float* samples, uint32_t sample_count);',
            'int orpheus_audio_read(const char* node, const char* port, float* samples, uint32_t sample_count);',
        ])
        audio_macros: set[str] = set()
        for nid, port in self._host_audio_ports(plan):
            macro = f'ORPHEUS_AUDIO_{self._sanitized_node_id(nid)}_{self._sanitized_node_id(port["port"])}_SAMPLES'
            if macro in audio_macros:
                raise ValueError(f"宿主音频端口的生成符号重复：{nid}:{port['port']}")
            audio_macros.add(macro)
            gen_h.append(f'#define {macro} {port["channels"] * port["frames"]}u')
        if self._host_audio_nodes(plan):
            gen_h.append(
                '/* 宿主PCM缓冲：交错f32，数量单位为样本；只提交/读取，不触发组件。'
                '必须与所属Task串行调用，禁止并发访问或重复覆盖未消费的输入。 */'
            )
        for nid, is_input in self._host_audio_nodes(plan):
            sym = self._sanitized_node_id(nid)
            cfg = plan.node_configs[nid]
            frames = int(cfg.get("frames") or plan.block_size)
            channels = int(cfg.get("params", {}).get("channels", 2))
            gen_h.append(f'#define ORPHEUS_HOST_AUDIO_{sym}_SAMPLES {frames * channels}u')
            gen_h.append(
                f'int orpheus_host_audio_{"submit" if is_input else "read"}_{sym}'
                f'({"const " if is_input else ""}float* samples, uint32_t sample_count);'
            )
        if win_host:
            gen_h.append('bool orpheus_host_device_out_valid(void);')
            gen_h.append('void orpheus_host_device_out_invalidate(void);')
            self._generate_host_config(plan, device_in_nodes, device_out_nodes,
                                       include_dir / "orpheus_host_config.h")
            gen_h.extend([
                '/* 设备 buffer：宿主在 process 前填 device_in 输出、process 后取 device_out 输入。 */',
                'OrpheusBuffer* orpheus_host_device_in_buffer(void);   /* 未连接返回 NULL */',
                'OrpheusBuffer* orpheus_host_device_out_buffer(void);  /* 未连接返回 NULL */',
            ])
            # 宿主模板：仓库内真实 C 文件（单一事实来源），原样复制进生成工程
            template = Path(__file__).parent / "templates" / "host_win.c"
            shutil.copy2(template, src_dir / "host_win.c")
            shutil.copy2(self.project_root / "orpheus_runtime" / "include" / "orpheus_host_audio.h",
                         include_dir / "orpheus_host_audio.h")
            ma_header = self.project_root / "third_party" / "miniaudio.h"
            shutil.copy2(ma_header, include_dir / "miniaudio.h")
        gen_h.append('#endif /* ORPHEUS_GRAPH_H */')
        (include_dir / "orpheus_graph.h").write_text(
            "\n".join(gen_h) + "\n", encoding="utf-8")
        (include_dir / "orpheus_generated.h").write_text(
            '#ifndef ORPHEUS_GENERATED_H\n#define ORPHEUS_GENERATED_H\n'
            '#include "orpheus_graph.h"\n'
            '#endif /* ORPHEUS_GENERATED_H */\n',
            encoding="utf-8",
        )
        if getattr(plan, "task_release_routes", []):
            self._generate_task_release_contract(plan, include_dir / "orpheus_task_release.h")
            shutil.copy2(Path(__file__).parent / "templates" / "orpheus_task_release_host.h",
                         include_dir / "orpheus_task_release_host.h")
            if any(c["component"] in {"orpheus.builtin.embed_in", "orpheus.builtin.sport_tdm_in"}
                   for c in plan.node_configs.values()):
                shutil.copy2(Path(__file__).parent / "templates" / "orpheus_hardware_capture.h",
                             include_dir / "orpheus_hardware_capture.h")
        self._generate_generated_source_release(plan, include_dir / "orpheus_generated_source_release.h")
        if getattr(plan, "sport_bindings", []):
            self._generate_sport_adapter(
                plan, include_dir / "orpheus_sport.h", src_dir / "orpheus_sport.c"
            )

        # 嵌入 I/O 适配模板：存在 embed_in/embed_out 节点时生成，用户按硬件填充
        embed_nodes = [
            nid for nid in plan.execution_order
            if plan.node_configs[nid]["component"]
            in ("orpheus.builtin.embed_in", "orpheus.builtin.embed_out")
        ]
        if embed_nodes:
            self._generate_platform_io(plan, src_dir / "platform_io.c")

        # 声明式平台节点（execution.none）：按 codegen_template 分发代码生成模板
        if plan.declarations:
            self._generate_declarations(plan, src_dir, include_dir)
        if self.uart_bridges(plan):
            self._generate_uart_link(plan, src_dir, include_dir)

        # 数据 ID（32 位宏）+ ID map + 内存布局（模块嵌套 arena 定义在 include/orpheus_arena.h）
        self._generate_ids(plan, include_dir, src_dir, output_dir)

        # 生成路径控制 API + BULK 双 bank（可选：仅工程 double_bank 生效的槽产出影子）
        self._generate_control(plan, include_dir, src_dir)
        from .resource_codegen import generate_resources
        generate_resources(self, plan, include_dir, src_dir)

        # Generate CMakeLists.txt
        self._generate_bridge_backend(plan, include_dir, src_dir, output_dir)
        self._generate_cmake(plan, implementations, output_dir)

    def _generate_bridge_backend(
        self, plan: ExecutionPlan, include_dir: Path, src_dir: Path,
        output_dir: Path,
    ) -> None:
        abi_dir = self.project_root / "orpheus_abi"
        bare_target = plan.target == "adsp21593"
        shutil.copy2(
            abi_dir / "include" / "orpheus_bridge_endpoint.h",
            include_dir / "orpheus_bridge_endpoint.h",
        )
        shutil.copy2(
            abi_dir / "src" / "bridge_endpoint.c",
            src_dir / "bridge_endpoint.c",
        )
        shutil.copy2(abi_dir / "include" / "orpheus_bridge_bulk.h",
                     include_dir / "orpheus_bridge_bulk.h")
        shutil.copy2(abi_dir / "src" / "bridge_bulk.c", src_dir / "bridge_bulk.c")
        if not bare_target:
            shutil.copy2(
                abi_dir / "include" / "orpheus_bridge_stdio.h",
                include_dir / "orpheus_bridge_stdio.h",
            )
            shutil.copy2(
                abi_dir / "include" / "orpheus_bridge_transport.h",
                include_dir / "orpheus_bridge_transport.h",
            )
            shutil.copy2(
                abi_dir / "src" / "bridge_stdio.c",
                src_dir / "bridge_stdio.c",
            )
            for source_name in (
                "bridge_transport.c", "bridge_pipe.c", "bridge_tcp.c", "bridge_serve.c"
            ):
                shutil.copy2(abi_dir / "src" / source_name, src_dir / source_name)
        graph_hash = plan.bridge_identity["graph_hash"]
        plan_hash = plan.bridge_identity["plan_hash"]
        id_map_hash = plan.bridge_identity["id_map_hash"]
        wire_map = wire_map_entries(plan.id_map)
        endpoint_kind = (
            "ORPHEUS_BRIDGE_KIND_GENERATED_DSP"
            if plan.target in ("dsp", "sharc", "adsp21593")
            else "ORPHEUS_BRIDGE_KIND_GENERATED_APP"
        )
        full_duplex = any(
            bridge.get("enabled", True)
            and str((bridge.get("params") or {}).get("duplex", "half")) == "full"
            for bridge in plan.bridges
        )
        header = [
            "#ifndef ORPHEUS_BRIDGE_GENERATED_H",
            "#define ORPHEUS_BRIDGE_GENERATED_H",
            '#include "orpheus_bridge_endpoint.h"',
            "void orpheus_generated_bridge_init(void);",
            "void orpheus_generated_bridge_mark_complete(void);",
            "void orpheus_generated_bridge_init_diagnostics(void);",
            "void orpheus_generated_bridge_destroy(void);",
            "void orpheus_generated_bridge_boundary(const char* task);",
            "int orpheus_generated_bridge_process(const uint8_t* request, size_t request_len,",
            "    uint8_t* response, size_t response_cap, size_t* response_len);",
            "bool orpheus_generated_bridge_should_stop(void);",
            "typedef void (*OrpheusGeneratedStopFn)(void* context);",
            "void orpheus_generated_bridge_set_stop_handler(OrpheusGeneratedStopFn fn, void* context);",
        ]
        if not bare_target:
            header.extend([
                '#include "orpheus_bridge_transport.h"',
                "int orpheus_generated_bridge_serve_stdio(void);",
                "typedef struct {",
                "    OrpheusBridgeTransport transport;",
                "    const char* pipe_name;",
                "    const char* host;",
                "    uint16_t port;",
                "    const char* endpoint_file;",
                "} OrpheusGeneratedBridgeConfig;",
                "int orpheus_generated_bridge_serve(",
                "    const OrpheusGeneratedBridgeConfig* config,",
                "    char* endpoint_output, size_t endpoint_cap);",
            ])
        header.append("#endif /* ORPHEUS_BRIDGE_GENERATED_H */")
        (include_dir / "orpheus_bridge_generated.h").write_text(
            "\n".join(header) + "\n", encoding="utf-8")
        source = [
            '#include "orpheus_bridge_generated.h"',
            '#include "orpheus_control.h"',
            '#include "orpheus_graph.h"',
            '#include "orpheus_id_map.h"',
            '#include "orpheus_resources.h"',
            "",
            "static OrpheusBridgeEndpoint g_endpoint;",
            "static OrpheusFaultAtomic g_execution_state;",
            "static OrpheusGeneratedStopFn g_stop_handler;",
            "static void* g_stop_context;",
            "static const OrpheusBridgeMapEntry g_bridge_map[] = {",
        ]
        source.extend(
            "    { " + ", ".join(f"{value}u" for value in entry) + " },"
            for entry in wire_map
        )
        if not wire_map:
            source.append("    { 0u, 0u, 0u, 0u, 0u, 0u, 0u, 0u },")
        source += [
            "};",
            "static int backend_dispatch(void* context, const uint8_t* request, size_t request_len,",
            "    uint8_t* response, size_t response_cap, size_t* response_len) {",
            "    (void)context;",
            "    return orpheus_control_message(request, request_len, response, response_cap, response_len);",
            "}",
            "static int backend_resource(void* c, uint32_t id, uint32_t offset, uint32_t size, int write, void* data) {",
            "    (void)c; return write ? orpheus_resource_write(id, offset, size, data)",
            "                         : orpheus_resource_read(id, offset, size, data);",
            "}",
            "static size_t backend_map_count(void* context) {",
            f"    (void)context; return {len(wire_map)}u;",
            "}",
            "static int backend_map_get(void* context, size_t index, OrpheusBridgeMapEntry* output) {",
            f"    (void)context; if (output == NULL || index >= {len(wire_map)}u) return ORPHEUS_ERR_NOT_FOUND;",
            "    *output = g_bridge_map[index];",
            "    return ORPHEUS_OK;",
            "}",
            "static uint32_t backend_execution_state(void* c) { (void)c; return orpheus_generated_quiesced()?3:orpheus_fault_load(&g_execution_state); }",
            "static void backend_quiesce(void* c) { (void)c; orpheus_generated_quiesce(); }",
            "void orpheus_generated_bridge_mark_complete(void) { orpheus_fault_store(&g_execution_state,1); }",
            "static const char* backend_fault_name(void* c,size_t i) { (void)c; return orpheus_generated_fault_name(i); }",
            "static size_t backend_fault_count(void* c) { (void)c; return orpheus_generated_fault_count(); }",
            "static int backend_fault_get(void* c,size_t i,OrpheusFaultRecord* r) { (void)c; return orpheus_generated_fault_get(i,r); }",
            "static int backend_fault_clear(void* c,size_t i,uint32_t g,uint32_t m) { (void)c; return orpheus_generated_fault_clear(i,g,m); }",
            "static void backend_request_stop(void* context) {",
            "    (void)context; if (g_stop_handler != NULL) g_stop_handler(g_stop_context);",
            "}",
            "static int backend_bulk_target(void* context, uint32_t id, OrpheusBridgeBulkTarget* target) {",
            "    (void)context; return orpheus_control_bridge_target(id, target);",
            "}",
            "void orpheus_generated_bridge_destroy(void) {",
            "    orpheus_bridge_endpoint_destroy(&g_endpoint);",
            "}",
            "void orpheus_generated_bridge_boundary(const char* task) {",
            "    orpheus_bridge_bulk_service(g_endpoint.bulk, task);",
            "}",
            "void orpheus_generated_bridge_init(void) {",
            "    orpheus_generated_bridge_destroy();",
            "    orpheus_fault_store(&g_execution_state,0);",
            "    OrpheusBridgeBackend backend = {0};",
            "    OrpheusBridgeHello hello = {0};",
            "    OrpheusBridgeIdentity identity = {0};",
            "    backend.execution_state = backend_execution_state;",
            "    backend.request_quiesce = backend_quiesce;",
            "    backend.fault_name = backend_fault_name;",
            "    backend.fault_count = backend_fault_count;",
            "    backend.fault_get = backend_fault_get;",
            "    backend.fault_clear = backend_fault_clear;",
            "    backend.dispatch = backend_dispatch;",
            "    backend.resource = backend_resource;",
            "    backend.resource_fingerprint = orpheus_resource_fingerprint();",
            "    backend.map_count = backend_map_count; backend.map_get = backend_map_get;",
            "    backend.request_stop = backend_request_stop;",
            "    backend.bulk_target = backend_bulk_target;",
            f"    hello.endpoint_kind = {endpoint_kind};",
                        *(["    hello.capabilities = ORPHEUS_BRIDGE_CAP_FULL_DUPLEX | "
                             "ORPHEUS_BRIDGE_CAP_UNSOLICITED | ORPHEUS_BRIDGE_CAP_PIPELINED_CALLS;"]
                            if full_duplex else []),
            f"    identity.graph_hash = UINT64_C(0x{graph_hash:016X});",
            f"    identity.plan_hash = UINT64_C(0x{plan_hash:016X});",
            f"    identity.id_map_hash = UINT64_C(0x{id_map_hash:016X});",
            f"    identity.sample_rate = {int(plan.sample_rate)}u;",
            f"    identity.block_size = {self._schedule_tick(plan)}u;",
            "    identity.flags = ORPHEUS_BRIDGE_IDENTITY_FLAG_WRITABLE;",
            "    g_stop_handler = NULL; g_stop_context = NULL;",
            "    orpheus_bridge_endpoint_init(&g_endpoint, &backend, &hello, &identity);",
            "}",
            "void orpheus_generated_bridge_init_diagnostics(void) {",
            "    orpheus_generated_bridge_init();",
            "    g_endpoint.identity.flags = ORPHEUS_BRIDGE_IDENTITY_FLAG_FAULTED;",
            "    orpheus_fault_store(&g_execution_state,2);",
            "    g_endpoint.backend.dispatch = NULL; g_endpoint.backend.fault_clear = NULL;",
            "    orpheus_bridge_bulk_destroy(g_endpoint.bulk); g_endpoint.bulk = NULL;",
            "    g_endpoint.hello.capabilities &= ~ORPHEUS_BRIDGE_CAP_BULK_FRAGMENT;",
            "}",
            "int orpheus_generated_bridge_process(const uint8_t* request, size_t request_len,",
            "    uint8_t* response, size_t response_cap, size_t* response_len) {",
            "    return orpheus_bridge_endpoint_process(&g_endpoint, request, request_len,",
            "        response, response_cap, response_len);",
            "}",
            "bool orpheus_generated_bridge_should_stop(void) {",
            "    return orpheus_bridge_endpoint_should_stop(&g_endpoint);",
            "}",
            "void orpheus_generated_bridge_set_stop_handler(OrpheusGeneratedStopFn fn, void* context) {",
            "    g_stop_handler = fn; g_stop_context = context;",
            "}",
        ]
        if not bare_target:
            source[1:1] = ['#include "orpheus_bridge_stdio.h"', '#include <string.h>']
            source.extend([
                "int orpheus_generated_bridge_serve_stdio(void) {",
                "    return orpheus_bridge_stdio_serve(&g_endpoint, stdin, stdout);",
                "}",
                "int orpheus_generated_bridge_serve(",
                "    const OrpheusGeneratedBridgeConfig* config,",
                "    char* endpoint_output, size_t endpoint_cap) {",
                "    OrpheusBridgeServeConfig serve;",
                "    memset(&serve, 0, sizeof(serve));",
                "    serve.transport = config ? config->transport : ORPHEUS_BRIDGE_TRANSPORT_STDIO;",
                "    serve.pipe_name = config ? config->pipe_name : NULL;",
                "    serve.host = config ? config->host : NULL;",
                "    serve.port = config ? config->port : 0u;",
                "    serve.endpoint_file = config ? config->endpoint_file : NULL;",
                "    return orpheus_bridge_serve(",
                "        &g_endpoint, &serve, endpoint_output, endpoint_cap);",
                "}",
            ])
        (src_dir / "orpheus_bridge_generated.c").write_text(
            "\n".join(source) + "\n", encoding="utf-8")
        manifest = {
            "protocol": "orpheus-bridge/1",
            **({"compile_selection": plan.compile_selection} if hasattr(plan, "compile_selection") else {}),
            "kind": "generated-dsp" if plan.target == "dsp" else "pc-generated-app",
            "graph_hash": f"{graph_hash:016x}",
            "plan_hash": f"{plan_hash:016x}",
            "id_map_hash": f"{id_map_hash:016x}",
            "sample_rate": int(plan.sample_rate),
            "block_size": self._schedule_tick(plan),
            "id_count": len(plan.id_map),
            "transports": [] if bare_target else (
                ["stdio", "pipe", "tcp"] if plan.target != "dsp" else ["stdio"]
            ),
            "id_map": plan.id_map,
            "resources": plan.resources,
            "clock_domains": getattr(plan, "clock_domains", []),
            "trigger_groups": getattr(plan, "trigger_groups", []),
            "sport_bindings": getattr(plan, "sport_bindings", []),
        }
        (output_dir / "orpheus_app_manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

    def _generate_host_config(
        self,
        plan: ExecutionPlan,
        device_in_nodes: list[str],
        device_out_nodes: list[str],
        path: Path,
    ) -> None:
        """生成 win 宿主的设备配置宏头（orpheus_host_config.h）。

        host_win.c 模板不感知图细节，全部设备参数经此头注入；
        多 device_in/device_out 时取第一个（与 rt_host 一致）。
        """
        def params_of(nodes: list[str]) -> dict[str, Any]:
            if not nodes:
                return {}
            return plan.node_configs[nodes[0]].get("params", {})

        in_params = params_of(device_in_nodes)
        out_params = params_of(device_out_nodes)

        def as_int(v: Any, default: int) -> int:
            try:
                return int(float(v))
            except (TypeError, ValueError):
                return default

        in_ch = as_int(in_params.get("channels", 2), 2)
        out_ch = as_int(out_params.get("channels", 2), 2)
        in_device = str(in_params.get("device", "") or "")
        out_device = str(out_params.get("device", "") or "")
        loopback = str(in_params.get("source", "microphone") or "microphone") == "loopback"

        lines = [
            '#ifndef ORPHEUS_HOST_CONFIG_H',
            '#define ORPHEUS_HOST_CONFIG_H',
            '/* orpheus_host_config.h —— win 实时宿主设备配置（自动生成，勿手改）。',
            ' * host_win.c 模板的全部图相关参数由此注入。 */',
            f'#define ORPHEUS_HOST_REQUIRES_RELEASE_ADAPTER '
            f'{int(bool(plan.task_release_routes or plan.task_release_targets))}',
            f'#define ORPHEUS_HOST_HAS_IN {1 if device_in_nodes else 0}',
            f'#define ORPHEUS_HOST_HAS_OUT {1 if device_out_nodes else 0}',
            f'#define ORPHEUS_HOST_LOOPBACK {1 if loopback else 0}',
            f'#define ORPHEUS_HOST_IN_DEVICE "{self._c_escape(in_device)}"  /* 设备名称子串（大小写不敏感），空=默认 */',
            f'#define ORPHEUS_HOST_OUT_DEVICE "{self._c_escape(out_device)}"',
            f'#define ORPHEUS_HOST_IN_CHANNELS {in_ch}u',
            f'#define ORPHEUS_HOST_OUT_CHANNELS {out_ch}u',
            f'#define ORPHEUS_HOST_SAMPLE_RATE {int(plan.sample_rate)}u',
            f'#define ORPHEUS_HOST_BLOCK_SIZE {self._schedule_tick(plan)}u  /* 静态调度主步长（图速率帧） */',
            f'#define ORPHEUS_HOST_BUFFER_FRAMES {int(plan.buffer_size)}u  /* 异步桥环形缓冲容量（帧），0=自动 采样率/10 */',
            '#endif /* ORPHEUS_HOST_CONFIG_H */',
        ]
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    def _generate_task_release_contract(self, plan: ExecutionPlan, path: Path) -> None:
        """Only export immutable route metadata and existing named Task entrances.

        Host code owns timing admission, capture, notification and execution
        policy. Generating a contract never installs a scheduler.
        """
        task_ids = {task["id"] for task in plan.tasks}
        entries = []
        declarations = set()
        for route in plan.task_release_routes:
            source, target = route["source_task"], route["target_task"]
            if source not in task_ids or target not in task_ids:
                raise ValueError(f"Task release route refers to an unknown Task: {route['id']}")
            source_sym, target_sym = map(self._sanitized_node_id, (source, target))
            text = ", ".join(
                f'"{self._c_escape(value)}"'
                for value in (route["id"], source, target, route["entry"])
            )
            numbers = ", ".join(str(route[key]) + "u" for key in (
                "every", "phase", "sample_rate", "source_frames", "target_frames",
            ))
            source_node = route["source_node"]
            source_cfg = plan.node_configs[source_node]
            kind = route.get("source_release_contract", {}).get("kind", "host_task")
            remaining = "NULL"
            wave_remaining = "NULL"
            if source_cfg["component"] in {"orpheus.builtin.wav_in", "orpheus.builtin.mp3_in"}:
                src_sym = self._sanitized_node_id(source_node)
                is_wave = source_cfg["component"] == "orpheus.builtin.wav_in"
                remaining = f"orpheus_generated_{'wave' if is_wave else 'mp3'}_remaining_{src_sym}"
                if is_wave:
                    wave_remaining = remaining
                declarations.add(f"int {remaining}(uint32_t* frames);")
            entries.append(
                f"        {{{text}, {numbers}, "
                f"orpheus_generated_process_task_{source_sym}, "
                f'orpheus_generated_process_task_{target_sym}, "{self._c_escape(kind)}", {wave_remaining}, {remaining}}},'
            )
        lines = [
            "#ifndef ORPHEUS_TASK_RELEASE_H",
            "#define ORPHEUS_TASK_RELEASE_H",
            '#include "orpheus_graph.h"',
            "#include <stddef.h>",
            "/* Static route contract. The platform owns capture and dispatch. */",
            "typedef struct OrpheusTaskReleaseRoute {",
            "    const char* id;",
            "    const char* source_task;",
            "    const char* target_task;",
            "    const char* entry;",
            "    uint32_t every, phase, sample_rate, source_frames, target_frames;",
            "    int (*source)(uint32_t frames);",
            "    int (*target)(uint32_t frames);",
            "    const char* source_kind;",
            "    int (*wave_remaining)(uint32_t* frames); /* WAV-only compatibility alias */",
            "    int (*file_remaining)(uint32_t* frames); /* Decoded frames; WAV or MP3 */",
            "} OrpheusTaskReleaseRoute;",
            *sorted(declarations),
            "static inline const OrpheusTaskReleaseRoute* orpheus_task_release_routes(size_t* count) {",
            "    static const OrpheusTaskReleaseRoute entries[] = {",
            *entries,
            "    };",
            "    if (count) *count = sizeof entries / sizeof entries[0];",
            "    return entries;",
            "}",
            "#endif /* ORPHEUS_TASK_RELEASE_H */",
        ]
        path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")

    def _generate_graph_c(self, plan: ExecutionPlan, component_ids: list[str], path: Path,
                          link_nodes: list[dict[str, Any]] | None = None,
                          win_host: bool = False,
                          device_in_nodes: list[str] | None = None,
                          device_out_nodes: list[str] | None = None) -> None:
        link_nodes = link_nodes or []
        device_in_nodes = device_in_nodes or []
        device_out_nodes = device_out_nodes or []
        lines: list[str] = []
        lines.append('#include <string.h>')
        lines.append('#include "orpheus_abi.h"')
        lines.append('#include "orpheus_chain.h"')
        lines.append('static void orpheus_chain_reset(void);')
        has_task_bridges = any(buf.get("task_bridge") for buf in plan.buffers.values())
        if has_task_bridges:
            lines.append('#ifdef _MSC_VER')
            lines.append('#include <windows.h>')
            lines.append('typedef volatile LONG64 OrpheusAtomicU64;')
            lines.append('#define ORPHEUS_ATOMIC_LOAD(p) ((uint64_t)InterlockedCompareExchange64((p), 0, 0))')
            lines.append('#define ORPHEUS_ATOMIC_STORE(p, v) ((void)InterlockedExchange64((p), (LONG64)(v)))')
            lines.append('#else')
            lines.append('#include <stdatomic.h>')
            lines.append('typedef _Atomic uint64_t OrpheusAtomicU64;')
            lines.append('#define ORPHEUS_ATOMIC_LOAD(p) atomic_load_explicit((p), memory_order_acquire)')
            lines.append('#define ORPHEUS_ATOMIC_STORE(p, v) atomic_store_explicit((p), (v), memory_order_release)')
            lines.append('#endif')
        lines.append('#include "orpheus_graph.h"')
        lines.extend(['#include "orpheus_process_gate.h"',
            'static OrpheusProcessGate g_process_gate;',
            'void orpheus_generated_quiesce(void) { orpheus_process_quiesce(&g_process_gate); }',
            'bool orpheus_generated_quiesced(void) { return orpheus_process_quiesced(&g_process_gate); }'])
        lines.append('#include "orpheus_bridge_generated.h"')
        lines.append("")

        # Include component headers
        for cid in component_ids:
            for header_name in self._component_headers(cid):
                lines.append(f'#include "{header_name}"')
        if any(self._state_type(nid, plan) for nid in plan.execution_order):
            lines.append('#include "orpheus_arena.h"')
        lines.append('#include "orpheus_control.h"')
        if link_nodes:
            for d in link_nodes:
                lines.append(f'#include "orpheus_link_{self._uart_link_sym(d)}.h"')
        lines.append("")

        # Per-component entry points: each component lib is compiled with
        # ORPHEUS_ENTRY_NAME=<target>_get_interface so static linking has no
        # symbol collision (dynamic loading keeps the default orpheus_get_interface).
        for cid in component_ids:
            comp_target = self._component_target_name(cid)
            lines.append(f'extern const OrpheusComponentInterface* {comp_target}_get_interface(void);')
        embed_in_nodes = [
            nid for nid in plan.execution_order
            if plan.node_configs[nid]["component"] == "orpheus.builtin.embed_in"
        ]
        embed_out_nodes = [
            nid for nid in plan.execution_order
            if plan.node_configs[nid]["component"] == "orpheus.builtin.embed_out"
        ]
        sport_in_nodes = [
            nid for nid in plan.execution_order
            if plan.node_configs[nid]["component"] == "orpheus.builtin.sport_tdm_in"
        ]
        sport_out_nodes = [
            nid for nid in plan.execution_order
            if plan.node_configs[nid]["component"] == "orpheus.builtin.sport_tdm_out"
        ]
        if embed_in_nodes or embed_out_nodes:
            lines.append('')
            lines.append('/* 嵌入 I/O 适配（platform_io.c，用户按实际硬件填充） */')
            lines.append('int orpheus_platform_io_init(void);')
            lines.append('int orpheus_platform_io_pre_block(const char* task);')
            lines.append('int orpheus_platform_io_post_block(const char* task);')
        lines.append("")

        # State declarations
        for node_id in plan.execution_order:
            s = self._sanitized_node_id(node_id)
            lines.append(f'static void* g_state_{s} = NULL;')
            lines.append(f'static const OrpheusComponentInterface* g_iface_{s} = NULL;')
        lines.append("")
        lines.append('static OrpheusGraphError g_graph_error = {"", "", "", ORPHEUS_OK};')
        lines.append('static uint32_t g_graph_initialized = 0;')
        releases = {self._sanitized_node_id(c['release_task']): c for c in plan.node_configs.values()
                    if c.get('release_task')}
        has_external = any(c['release_policy'] == 'external' for c in releases.values())
        if has_external:
            lines.extend([
                'static OrpheusReleaseHandler g_release_handler;',
                'static void* g_release_user;',
                'void orpheus_graph_set_release_handler(OrpheusReleaseHandler handler, void* user) {',
                '    g_release_handler = handler;',
                '    g_release_user = user;',
                '}',
            ])
        for sym, release in releases.items():
            for direction in ("request", "response"):
                snapshot = release.get("snapshot_" + direction)
                if not snapshot:
                    continue
                tag = f'{direction}_{sym}'
                src, dst, read, write, seq, ready = (self._c_escape(snapshot[k]) for k in
                    ('src', 'dst', 'read', 'write', 'sequence', 'ready'))
                count = snapshot['count']
                lines.extend([
                    f'static int32_t last_{tag};',
                    f'static int transfer_{tag}(int* sent) {{',
                    '    OrpheusValue v;',
                    f'    if (orpheus_control_get_value("{src}", "{seq}", &v) || v.type != ORPHEUS_VALUE_INT)',
                    '        return ORPHEUS_ERR_INVALID_ARG;',
                    '    const int32_t next = v.value.i32;',
                    f'    *sent = next != last_{tag};',
                    '    if (!*sent) return ORPHEUS_OK;',
                    f'    if (next <= 0 || next - 1 != last_{tag}) return ORPHEUS_ERR_PROCESSING;',
                    f'    int rc = orpheus_control_stage_snapshot("{src}", "{read}", "{dst}", "{write}", "{ready}", {count});',
                    '    if (rc) return rc;',
                    f'    last_{tag} = next;',
                    '    return ORPHEUS_OK;',
                    '}',
                ])
            lines.extend([
                f'static uint32_t pending_{sym};',
                f'static uint64_t sequence_{sym};',
                f'static int release_{sym}(void) {{',
                f'    if (pending_{sym}) return ORPHEUS_ERR_PROCESSING;',
            ])
            if release['release_policy'] == 'external':
                lines.append('    if (!g_release_handler) return ORPHEUS_ERR_UNSUPPORTED;')
            if release.get('snapshot_request'):
                lines.extend(['    int sent = 0;', f'    int result = transfer_request_{sym}(&sent);',
                              '    if (result || !sent) return result;'])
            if release['release_policy'] == 'external':
                endpoint = self._c_escape(release['release_endpoint'])
                task_name = self._c_escape(release['release_task'])
                lines.extend([
                    f'    pending_{sym} = 1;',
                    f'    int rc = g_release_handler(g_release_user, "{endpoint}", "{task_name}", ++sequence_{sym});',
                    f'    if (rc) pending_{sym} = 0;',
                    '    return rc;',
                ])
            else:
                lines.extend([f'    pending_{sym} = 1;',
                              f'    return orpheus_generated_process_task_{sym}(0);'])
            lines.append('}')
        file_release_sources = {
            r["source_node"]: plan.node_configs[r["source_node"]]["component"]
            for r in getattr(plan, "task_release_routes", [])
            if plan.node_configs[r["source_node"]]["component"] in {
                "orpheus.builtin.wav_in", "orpheus.builtin.mp3_in"
            }
        }
        for component in sorted(set(file_release_sources.values())):
            implementation = self._component_target_name(component)
            lines.append(f'extern int {implementation}_remaining(const void* state, uint32_t* frames);')
        for source_node, component in sorted(file_release_sources.items()):
            sym = self._sanitized_node_id(source_node)
            implementation = self._component_target_name(component)
            family = "wave" if component == "orpheus.builtin.wav_in" else "mp3"
            lines.extend([
                f'int orpheus_generated_{family}_remaining_{sym}(uint32_t* frames) {{',
                '    if (!g_graph_initialized) return ORPHEUS_ERR_INVALID_ARG;',
                f'    return {implementation}_remaining(g_state_{sym}, frames);',
                '}',
            ])
        for output_id in plan.execution_order:
            output_cfg=plan.node_configs[output_id]
            if output_cfg["component"] != "orpheus.builtin.device_out": continue
            output_sym=self._sanitized_node_id(output_id)
            signature=output_cfg["port_signatures"]["in"]
            frames=signature["frames"]; channels=signature["channels"]
            lines.append(f'static float g_device_samples_{output_sym}[{frames*channels}];')
            lines.append(f'static OrpheusBuffer g_device_buffer_{output_sym} = {{g_device_samples_{output_sym},ORPHEUS_FORMAT_F32,{channels}u,{frames}u,0,true}};')

        fault_nodes = sorted(plan.execution_order)

        lines.append(f'static OrpheusFaultSlot g_faults[{max(1,len(fault_nodes))}];')
        lines.append('static const char* g_fault_names[] = {' + ','.join('"'+self._c_escape(n)+'"' for n in fault_nodes) + ('' if fault_nodes else '""') + '};')
        lines.extend([
            f'size_t orpheus_generated_fault_count(void) {{ return {len(fault_nodes)}u; }}',
            'int orpheus_generated_fault_get(size_t i, OrpheusFaultRecord* out) {',
            '    if(!out || i>=orpheus_generated_fault_count()) return ORPHEUS_ERR_NOT_FOUND;',
            '    return orpheus_fault_read(&g_faults[i],(uint32_t)i,out);', '}',
            'const char* orpheus_generated_fault_name(size_t i) { return i<orpheus_generated_fault_count()?g_fault_names[i]:NULL; }',
            'int orpheus_generated_fault_clear(size_t i,uint32_t generation,uint32_t mask) {',
            '    if(i>=orpheus_generated_fault_count()) return ORPHEUS_ERR_NOT_FOUND;',
            '    return orpheus_fault_request_clear(&g_faults[i],generation,mask);', '}',
        ])
        lines.append('static size_t g_created_nodes = 0;')
        lines.append('static uint64_t g_block_counter = 0;')
        lines.append('static uint64_t g_frame_index = 0;')
        lines.append('static uint64_t g_timeline_epoch = 0;')
        lines.append('static uint32_t g_timeline_flags = ORPHEUS_TIMELINE_DISCONTINUITY;')
        for task in getattr(plan, "tasks", []):
            task_sym = self._sanitized_node_id(task["id"])
            lines.append(f'static uint64_t g_task_counter_{task_sym} = 0;')
            lines.append(f'static uint64_t g_task_frame_index_{task_sym} = 0;')
            lines.append(
                f'static uint32_t g_task_timeline_flags_{task_sym} = ORPHEUS_TIMELINE_DISCONTINUITY;'
            )
            if task.get("trigger_group"):
                lines.append(f'static OrpheusTriggerStats g_trigger_stats_{task_sym};')
                lines.append(f'static uint64_t g_trigger_last_sequence_{task_sym};')
                lines.append(f'static uint64_t g_trigger_next_frame_{task_sym};')
                lines.append(f'static uint64_t g_trigger_epoch_{task_sym};')
                lines.append(f'static uint32_t g_trigger_seen_{task_sym};')
        lines.append('static void orpheus_graph_clear_error(void) {')
        lines.append('    g_graph_error.operation = "";')
        lines.append('    g_graph_error.node = "";')
        lines.append('    g_graph_error.component = "";')
        lines.append('    g_graph_error.code = ORPHEUS_OK;')
        lines.append('}')
        lines.append('static int orpheus_graph_fail(const char* operation, const char* node,')
        lines.append('                              const char* component, int code) {')
        lines.append('    if (g_graph_error.code != ORPHEUS_OK) return code;')
        lines.append('    g_graph_error.operation = operation;')
        lines.append('    g_graph_error.node = node;')
        lines.append('    g_graph_error.component = component;')
        lines.append('    g_graph_error.code = code;')
        lines.append('    return code;')
        lines.append('}')
        lines.append('const OrpheusGraphError* orpheus_graph_last_error(void) { return &g_graph_error; }')
        lines.append('static int orpheus_graph_init_fail(const char* operation, const char* node,')
        lines.append('                                   const char* component, int code) {')
        lines.append('    orpheus_graph_fail(operation, node, component, code);')
        lines.append('    for(size_t i=0;i<orpheus_generated_fault_count();i++)')
        lines.append('        if(node && strcmp(node,g_fault_names[i])==0)')
        lines.append('            orpheus_fault_update(&g_faults[i],ORPHEUS_FAULT_INITIALIZE,0,code,0,1);')
        lines.append('    orpheus_generated_teardown();')
        lines.append('    return code;')
        lines.append('}')
        lines.append("")

        # v2 统一内存拼接：按模块嵌套结构体（每个子模块实例一块连续内存），
        # 类型定义在 include/orpheus_arena.h，布局由 C 编译器决定。
        if any(self._state_type(nid, plan) for nid in plan.execution_order):
            lines.append('static OrpheusArena g_arena;')
            lines.append('')

        lines.append('#include "orpheus_resources.inc"')
        for nid in sport_in_nodes + sport_out_nodes:
            s = self._sanitized_node_id(nid)
            cfg = plan.node_configs[nid]
            frames = cfg.get("frames") or plan.block_size
            channels = int(float(cfg.get("params", {}).get("channels", 2)))
            kind = "in" if nid in sport_in_nodes else "out"
            lines.append(f'float g_sport_{kind}_{s}[{frames * channels}];')
        if embed_in_nodes or embed_out_nodes or sport_in_nodes or sport_out_nodes:
            lines.append('')

        for operation, is_input in (("submit", True), ("read", False)):
            lines.extend([
                f'int orpheus_audio_{operation}(const char* node, const char* port, '
                f'{"const " if is_input else ""}float* samples, uint32_t sample_count) {{',
                '    int rc;',
                '    const char* component = "";',
                '    orpheus_graph_clear_error();',
                '    if (node == NULL || port == NULL)',
                f'        return orpheus_graph_fail("audio:{operation}", "", "", ORPHEUS_ERR_INVALID_ARG);',
            ])
            for nid in dict.fromkeys(nid for nid, _ in self._host_audio_ports(plan)):
                lines.append(
                    f'    if (strcmp(node, "{self._c_escape(nid)}") == 0) '
                    f'component = "{self._c_escape(plan.node_configs[nid]["component"])}";'
                )
            lines.extend([
                '    if (!g_graph_initialized)',
                f'        return orpheus_graph_fail("audio:{operation}", node, component, ORPHEUS_ERR_PROCESSING);',
                f'    rc = orpheus_control_{operation}_audio(node, port, samples, sample_count);',
                '    if (rc != ORPHEUS_OK)',
                f'        return orpheus_graph_fail("audio:{operation}", node, component, rc);',
                '    return ORPHEUS_OK;',
                '}',
                '',
            ])
        for nid, is_input in self._host_audio_nodes(plan):
            sym = self._sanitized_node_id(nid)
            operation = "submit" if is_input else "read"
            port = plan.node_configs[nid]["host_ports"][0]["port"]
            lines.extend([
                f'int orpheus_host_audio_{operation}_{sym}(',
                f'    {"const " if is_input else ""}float* samples, uint32_t sample_count) {{',
                f'    return orpheus_audio_{operation}("{self._c_escape(nid)}", '
                f'"{self._c_escape(port)}", samples, sample_count);',
                '}',
                '',
            ])

        # 生成路径注册器：与动态路径一样调用 register_slots（当前无消费方，
        # 仅保证注册流程对等；bulk/控制通路启用后在此扩展）。
        lines.append('static uint64_t g_slot_seq = 0;')
        lines.append('static OrpheusSlotId generated_reg_add(void* ctx, const OrpheusSlotInfo* info) {')
        lines.append('    orpheus_control_slot_register(ctx, info);')
        lines.append('    return g_slot_seq++;')
        lines.append('}')
        lines.append('static OrpheusRegistry g_reg = { NULL, generated_reg_add, NULL };')
        lines.append('')

        # rate-bridge 分析：合流（merge）节点输入边。源端口直写 staging（自己的块长），
        # 每次触发后按写游标 memcpy 滚入桥接 buffer（深度=合流量子），merge 节点在
        # 同步点整块读出——与动态路径 Runtime 的 BridgeCopy 同语义。
        bridge_srcs: dict[str, dict[str, Any]] = {}  # "node:port" -> staging 信息
        bridge_copies: list[dict[str, Any]] = []     # 每条桥接边一次滚动拷贝
        task_bridge_copies: list[dict[str, Any]] = []
        for conn in plan.connections:
            buffer_cfg = plan.buffers[conn["buffer"]]
            if not (buffer_cfg.get("rate_bridge") or buffer_cfg.get("task_bridge")):
                continue
            src = conn["from"]
            if src not in bridge_srcs:
                from_node, from_port = src.split(":", 1)
                from_cfg = plan.node_configs[from_node]
                stride = int(from_cfg.get("output_port_block_sizes", {}).get(from_port, 0)) \
                    or int(from_cfg.get("frames", 0))
                channels = int(from_cfg.get("output_port_channels", {}).get(from_port, 1))
                bridge_srcs[src] = {
                    "sym": f'{self._sanitized_node_id(from_node)}_{self._sanitized_node_id(from_port)}',
                    "stride": stride,
                    "channels": channels,
                }
            copy = {
                "src": src,
                "to": conn["to"],
                "src_node": src.split(":", 1)[0],
                "dst_node": conn["to"].split(":", 1)[0],
                "sym": bridge_srcs[src]["sym"],
                "buf": conn["buffer"].replace("-", "_").replace(".", "_"),
                "stride": bridge_srcs[src]["stride"],
                "channels": bridge_srcs[src]["channels"],
                "depth": int(buffer_cfg["frame_count"]),
                "capacity": int(buffer_cfg.get("capacity_frames", buffer_cfg["frame_count"] * 2)),
                "rate_bridge": bool(buffer_cfg.get("rate_bridge")),
            }
            if buffer_cfg.get("rate_bridge"):
                bridge_copies.append(copy)
            if buffer_cfg.get("task_bridge"):
                task_bridge_copies.append(copy)

        # Buffer declarations
        for buf_id, buf in plan.buffers.items():
            s_buf = buf_id.replace("-", "_").replace(".", "_")
            samples = buf["frame_count"] * buf["channels"]
            c_type, _ = self._signal_type(buf.get("sample_format", "f32"))
            if c_type != "float" and (buf.get("rate_bridge") or buf.get("task_bridge")):
                raise ValueError("音频速率桥/任务桥当前仅支持f32缓冲")
            lines.append(f'static {c_type} g_buf_{s_buf}[{samples}];')
            lines.append(f'static OrpheusBuffer g_buffer_{s_buf} = {{0}};')
        # rate-bridge staging 缓冲与写游标
        for src, info in bridge_srcs.items():
            lines.append(f'static float g_stage_buf_{info["sym"]}[{info["stride"] * info["channels"]}];')
            lines.append(f'static OrpheusBuffer g_stage_{info["sym"]} = {{0}};')
        for i in range(len(bridge_copies)):
            lines.append(f'static uint32_t g_bridge_cursor_{i} = 0;')
        for i, cp in enumerate(task_bridge_copies):
            lines.append(f'static float g_task_ring_{i}[{cp["capacity"] * cp["channels"]}];')
            lines.append(f'static OrpheusAtomicU64 g_task_read_{i} = 0;')
            lines.append(f'static OrpheusAtomicU64 g_task_write_{i} = 0;')
            lines.append(f'static OrpheusAtomicU64 g_task_underruns_{i} = 0;')
            lines.append(f'static OrpheusAtomicU64 g_task_overruns_{i} = 0;')
        lines.append("")

        for i, cp in enumerate(bridge_copies):
            lines.extend([
                f'static void orpheus_rate_bridge_push_{i}(const OrpheusBuffer* source) {{',
                '    uint32_t offset = 0;',
                '    while (offset < source->frame_count) {',
                '        uint32_t frames = source->frame_count - offset;',
                f'        const uint32_t remaining = {cp["depth"]}u - g_bridge_cursor_{i};',
                '        if (frames > remaining) frames = remaining;',
                f'        memcpy(g_buf_{cp["buf"]} + g_bridge_cursor_{i} * {cp["channels"]},',
                f'               (const float*)source->data + offset * {cp["channels"]},',
                f'               frames * {cp["channels"]} * sizeof(float));',
                '        offset += frames;',
                f'        g_bridge_cursor_{i} = (g_bridge_cursor_{i} + frames) % {cp["depth"]};',
                '    }',
                '}',
            ])
        for i, cp in enumerate(task_bridge_copies):
            lines.append(f'static void orpheus_task_bridge_push_{i}(const OrpheusBuffer* source) {{')
            lines.append('    const uint32_t frames = source->frame_count;')
            lines.append(f'    const uint64_t read = ORPHEUS_ATOMIC_LOAD(&g_task_read_{i});')
            lines.append(f'    const uint64_t write = ORPHEUS_ATOMIC_LOAD(&g_task_write_{i});')
            lines.append(f'    if (frames > {cp["capacity"]} || write - read + frames > {cp["capacity"]}) {{')
            lines.append(f'        ORPHEUS_ATOMIC_STORE(&g_task_overruns_{i}, ORPHEUS_ATOMIC_LOAD(&g_task_overruns_{i}) + 1);')
            lines.append('        return;')
            lines.append('    }')
            lines.append('    for (uint32_t frame = 0; frame < frames; ++frame) {')
            lines.append(f'        const uint32_t slot = (uint32_t)((write + frame) % {cp["capacity"]});')
            lines.append(f'        memcpy(g_task_ring_{i} + slot * {cp["channels"]},')
            lines.append(f'               (const float*)source->data + frame * {cp["channels"]},')
            lines.append(f'               {cp["channels"]} * sizeof(float));')
            lines.append('    }')
            lines.append(f'    ORPHEUS_ATOMIC_STORE(&g_task_write_{i}, write + frames);')
            lines.append('}')
            lines.append(f'static int orpheus_task_bridge_pop_{i}(void) {{')
            lines.append(f'    const uint32_t wanted = g_buffer_{cp["buf"]}.frame_capacity;')
            lines.append(f'    const uint64_t read = ORPHEUS_ATOMIC_LOAD(&g_task_read_{i});')
            lines.append(f'    const uint64_t write = ORPHEUS_ATOMIC_LOAD(&g_task_write_{i});')
            lines.append('    const uint32_t available = (uint32_t)(write - read);')
            lines.append('    const uint32_t copied = available < wanted ? available : wanted;')
            lines.append('    for (uint32_t frame = 0; frame < copied; ++frame) {')
            lines.append(f'        const uint32_t slot = (uint32_t)((read + frame) % {cp["capacity"]});')
            lines.append(f'        memcpy(g_buf_{cp["buf"]} + frame * {cp["channels"]},')
            lines.append(f'               g_task_ring_{i} + slot * {cp["channels"]},')
            lines.append(f'               {cp["channels"]} * sizeof(float));')
            lines.append('    }')
            lines.append('    if (copied < wanted) {')
            lines.append(f'        memset(g_buf_{cp["buf"]} + copied * {cp["channels"]}, 0,')
            lines.append(f'               (wanted - copied) * {cp["channels"]} * sizeof(float));')
            lines.append(f'        ORPHEUS_ATOMIC_STORE(&g_task_underruns_{i}, ORPHEUS_ATOMIC_LOAD(&g_task_underruns_{i}) + 1);')
            lines.append('    }')
            lines.append(f'    g_buffer_{cp["buf"]}.frame_count = wanted;')
            lines.append(f'    ORPHEUS_ATOMIC_STORE(&g_task_read_{i}, read + copied);')
            if plan.node_configs[cp["dst_node"]]["component"] == "orpheus.builtin.async_bridge":
                dst_sym = self._sanitized_node_id(cp["dst_node"])
                lines.append('    {')
                lines.append('        const OrpheusTaskBridgeStats stats = {')
                lines.append('            (int32_t)(write - (read + copied)),')
                lines.append(f'            (int32_t)ORPHEUS_ATOMIC_LOAD(&g_task_underruns_{i}),')
                lines.append(f'            (int32_t)ORPHEUS_ATOMIC_LOAD(&g_task_overruns_{i})')
                lines.append('        };')
                lines.append('        const OrpheusBlob request = {&stats, sizeof(stats)};')
                lines.append(f'        if (!g_iface_{dst_sym}->hook) return ORPHEUS_ERR_UNSUPPORTED;')
                lines.append(f'        if (g_iface_{dst_sym}->hook(g_state_{dst_sym}, 0,')
                lines.append('                ORPHEUS_EVENT_BRIDGE_STATS, &request, NULL) != ORPHEUS_HOOK_HANDLED)')
                lines.append('            return ORPHEUS_ERR_PROCESSING;')
                lines.append('    }')
            lines.append('    return ORPHEUS_OK;')
            lines.append('}')
            lines.append("")

        connected_outputs = {conn["from"] for conn in plan.connections}
        discard_outputs: list[dict[str, Any]] = []
        for node_id in plan.execution_order:
            cfg = plan.node_configs[node_id]
            for port_id in cfg.get("output_ports", []):
                if port_id in cfg.get("trigger_output_ports", []):
                    continue
                endpoint = f"{node_id}:{port_id}"
                if endpoint in connected_outputs:
                    continue
                frames = int(cfg.get("output_port_block_sizes", {}).get(port_id, 0)) \
                    or int(cfg.get("frames", 0)) or int(plan.block_size)
                channels = int(cfg.get("output_port_channels", {}).get(port_id, 1))
                discard_outputs.append({
                    "endpoint": endpoint,
                    "sym": f'{self._sanitized_node_id(node_id)}_{self._sanitized_node_id(port_id)}',
                    "frames": frames,
                    "channels": channels,
                    "sample_format": cfg.get("output_port_sample_formats", {}).get(port_id, "f32"),
                })
        for discard in discard_outputs:
            c_type, _ = self._signal_type(discard["sample_format"])
            lines.append(
                f'static {c_type} g_discard_data_{discard["sym"]}'
                f'[{discard["frames"] * discard["channels"]}];'
            )
            lines.append(f'static OrpheusBuffer g_discard_{discard["sym"]} = {{0}};')
        if discard_outputs:
            lines.append("")

        # Input/output buffer pointer arrays per node, sized by the ordered port
        # lists and bound by port id (unconnected pins stay NULL).
        # rate-bridge：桥接源端口一律绑定 staging；普通消费方共享 staging，
        # 桥接消费方（merge 输入）绑定桥接 buffer。
        port_buffer: dict[str, str] = {}  # "node:port" -> buffer global name
        fanout_buf: dict[str, str] = {}   # source "node:port" -> first buffer id
        for conn in plan.connections:
            s_buf = conn["buffer"].replace("-", "_").replace(".", "_")
            if conn["from"] in bridge_srcs:
                staging = f'&g_stage_{bridge_srcs[conn["from"]]["sym"]}'
                port_buffer[conn["from"]] = staging
                if (plan.buffers[conn["buffer"]].get("rate_bridge")
                    or plan.buffers[conn["buffer"]].get("task_bridge")):
                    port_buffer[conn["to"]] = f'&g_buffer_{s_buf}'
                else:
                    port_buffer[conn["to"]] = staging
                continue
            if conn["from"] not in fanout_buf:
                fanout_buf[conn["from"]] = s_buf
            s_buf = fanout_buf[conn["from"]]
            port_buffer[conn["from"]] = f'&g_buffer_{s_buf}'
            port_buffer[conn["to"]] = f'&g_buffer_{s_buf}'
        for discard in discard_outputs:
            port_buffer[discard["endpoint"]] = f'&g_discard_{discard["sym"]}'

        for i, slot in enumerate(plan.graph_parameter_slots):
            ctype, _ = self._signal_type("f32" if slot["kind"] == "float" else "i32")
            lines.append(f'static {ctype} g_parameter_value_{i}, g_parameter_bound_{i};')
            lines.append(f'static bool g_parameter_ready_{i};')
            lines.append(f'static OrpheusBuffer g_parameter_buffer_{i};')
            port_buffer[f'{slot["node"]}:{slot["port"]}'] = f'&g_parameter_buffer_{i}'

        for node_id in plan.execution_order:
            s = self._sanitized_node_id(node_id)
            cfg = plan.node_configs[node_id]
            n_in = len(cfg.get("input_ports", []))
            n_out = len(cfg.get("output_ports", []))
            if n_in:
                lines.append(f'static OrpheusBuffer* g_inputs_{s}[{n_in}] = {{0}};')
            if n_out:
                lines.append(f'static OrpheusBuffer* g_outputs_{s}[{n_out}] = {{0}};')
        lines.append("")

        # Static parameter tables per node (ids + typed values)
        for node_id in plan.execution_order:
            s = self._sanitized_node_id(node_id)
            cfg = plan.node_configs[node_id]
            params = cfg.get("params", {})
            if not params:
                continue
            # 按 manifest 参数类型下发，避免字符串参数（如 gain_db "-6.0"）被当成 STRING
            ptypes: dict[str, str] = {}
            info = self.registry.get(cfg["component"])
            if info:
                for p in info.manifest.get("parameters", []):
                    if isinstance(p, dict) and p.get("id"):
                        ptypes[p["id"]] = (
                            "string" if "interfaces" in info.manifest and "count" in p
                            and p.get("type") in ("float", "int", "bool") else p.get("type"))
            ids = ", ".join(f'"{pid}"' for pid in params)
            lines.append(f'static const char* g_param_ids_{s}[] = {{{ids}}};')
            vals = []
            for pid, pval in params.items():
                ptype = ptypes.get(pid)
                if ptype == "float":
                    vals.append(f'{{ .type = ORPHEUS_VALUE_FLOAT, .value.f32 = {float(pval)}f }}')
                elif ptype == "int":
                    vals.append(f'{{ .type = ORPHEUS_VALUE_INT, .value.i32 = {int(pval)} }}')
                elif ptype == "bool":
                    vals.append(f'{{ .type = ORPHEUS_VALUE_BOOL, .value.b = {str(pval).lower()} }}')
                elif isinstance(pval, bool):
                    vals.append(f'{{ .type = ORPHEUS_VALUE_BOOL, .value.b = {str(pval).lower()} }}')
                elif isinstance(pval, int):
                    vals.append(f'{{ .type = ORPHEUS_VALUE_INT, .value.i32 = {pval} }}')
                elif isinstance(pval, float):
                    vals.append(f'{{ .type = ORPHEUS_VALUE_FLOAT, .value.f32 = {pval}f }}')
                else:
                    vals.append(
                        f'{{ .type = ORPHEUS_VALUE_STRING, .value.str = {self._c_string_literal(str(pval))} }}'
                    )
            lines.append(f'static OrpheusValue g_param_vals_{s}[] = {{')
            lines.append(f'    {", ".join(vals)}')
            lines.append('};')
        lines.append("")

        # ---- 控制链路（两相快照 control_tick；语义与动态路径 Runtime::control_tick 一致：
        #      每图块一次，先读全部源到快照、再写全部目标，经组件 ABI get/set_parameter） ----
        ctl_links = list(getattr(plan, "control_links", []) or [])
        task_sequence = getattr(plan, "flow_mode", "dataflow") == "task_sequence"

        def _fmt_shape(shape: list) -> str:
            return "标量" if not shape else "×".join(str(int(d)) for d in shape)

        def _control_task_guard(link: dict) -> str:
            src_task = plan.node_configs[link["src_node"]]["task"]
            dst_task = plan.node_configs[link["dst_node"]]["task"]
            if src_task != dst_task:
                task_guard = "task == NULL"
            else:
                task_guard = f'task == NULL || strcmp(task, "{self._c_escape(src_task)}") == 0'
            if not task_sequence:
                return task_guard
            if task_sequence and link.get("delivery") == "before_call":
                delivery_guard = (
                    f'before_node != NULL && strcmp(before_node, '
                    f'"{self._c_escape(link["dst_node"])}") == 0'
                )
            else:
                delivery_guard = "before_node == NULL"
            return f'({task_guard}) && ({delivery_guard})'

        if ctl_links:
            tune_fields = {(e["node"], e["key"]): e["offset"] for e in plan.resources.get("entries", [])
                           if e["kind"] == "TUNE"}
            lines.append('/* ==== 控制链路（块边界两相快照：先全读、后全写，每链 1 块延迟，')
            lines.append('     顺序无关、闭环合法；与动态路径 Runtime::control_tick 同语义） ==== */')
            lines.append(f'static OrpheusValue g_ctl_snap[{len(ctl_links)}];  /* 控制帧快照 */')
            for i, link in enumerate(ctl_links):
                if link.get("transport", "scalar") == "bulk":
                    ctype = {"float": "float", "int": "int32_t", "bool": "uint8_t"}[link["type"]]
                    lines.append(
                        f'static {ctype} g_ctl_bulk{i}[{int(link["count"])}];  /* BULK 链快照 */'
                    )
                elif link["type"] == "string":
                    lines.append(
                        f'static char g_ctl_str{i}[256];  /* string 链快照缓冲（256B 上限，超长截断） */'
                    )
            lines.append('')
            lines.append(
                'static int control_tick(const char* task, const char* before_node) {'
                if task_sequence else 'static int control_tick(const char* task) {'
            )
            lines.append('    int rc;')
            lines.append('    /* 第一相：读 —— 全部源参数 → 快照 */')
            for i, link in enumerate(ctl_links):
                lines.append(f'    if ({_control_task_guard(link)}) {{')
                desc = (f'{link["src_node"]}.{link["src_param"]} [{_fmt_shape(link["shape"])}]'
                        f' -> {link["dst_node"]}.{link["dst_param"]}')
                if link.get("transport", "scalar") == "bulk":
                    lines.append(
                        f'    /* {desc}：BULK 两相快照 */'
                    )
                    lines.append(
                        f'    rc = orpheus_control_get_bulk('
                        f'"{link["src_node"]}", "{link.get("src_slot", link["src_param"])}", '
                        f'g_ctl_bulk{i}, {int(link["count"])});'
                    )
                    lines.append('    if (rc != ORPHEUS_OK) return rc;')
                    lines.append('    }')
                    continue
                offset = tune_fields.get((link["src_node"], link["src_param"]))
                if offset is not None:
                    field = {"float": "f32", "int": "i32", "bool": "b"}[link["type"]]
                    lines.append(f'    g_ctl_snap[{i}].type = ORPHEUS_VALUE_{link["type"].upper()};')
                    lines.append(f'    g_ctl_snap[{i}].value.{field} = tune_data.field_{offset}[0];')
                    lines.append('    }')
                    continue
                s_src = self._sanitized_node_id(link["src_node"])
                lines.append(f'    /* {desc} */')
                lines.append(
                    f'    if (g_iface_{s_src}->get_parameter == NULL) return ORPHEUS_ERR_UNSUPPORTED;'
                )
                lines.append(
                    f'    rc = g_iface_{s_src}->get_parameter(g_state_{s_src}, "{link["src_param"]}",'
                    f' &g_ctl_snap[{i}]);'
                )
                lines.append('    if (rc != ORPHEUS_OK) return rc;')
                if link["type"] == "string":
                    lines.append('    {  /* 字符串快照拷入静态缓冲（截断 255B + NUL） */')
                    lines.append(f'        const char* p_ = g_ctl_snap[{i}].value.str != NULL')
                    lines.append(f'                         ? g_ctl_snap[{i}].value.str : "";')
                    lines.append('        size_t n_ = strlen(p_);')
                    lines.append(f'        if (n_ >= sizeof(g_ctl_str{i})) n_ = sizeof(g_ctl_str{i}) - 1;')
                    lines.append(f'        memcpy(g_ctl_str{i}, p_, n_);')
                    lines.append(f'        g_ctl_str{i}[n_] = \'\\0\';')
                    lines.append('    }')
                lines.append('    }')
            lines.append('')
            lines.append('    /* 第二相：写 —— 快照 → 全部目标 */')
            for i, link in enumerate(ctl_links):
                lines.append(f'    if ({_control_task_guard(link)}) {{')
                if link.get("transport", "scalar") == "bulk":
                    lines.append(
                        f'    rc = orpheus_control_write_bulk('
                        f'"{link["dst_node"]}", "{link.get("dst_slot", link["dst_param"])}", '
                        f'g_ctl_bulk{i}, {int(link["count"])});'
                    )
                    lines.append('    if (rc != ORPHEUS_OK) return rc;')
                    if (task_sequence and link.get("delivery") == "before_call"
                            and (link["dst_node"], link.get("dst_slot", link["dst_param"])) not in tune_fields):
                        lines.append(
                            f'    orpheus_control_commit_bulk_slot('
                            f'"{link["dst_node"]}", "{link.get("dst_slot", link["dst_param"])}");'
                        )
                    lines.append('    }')
                    continue
                offset = tune_fields.get((link["dst_node"], link["dst_param"]))
                if offset is not None:
                    field = {"float": "f32", "int": "i32", "bool": "b"}[link["type"]]
                    lines.append(f'    if (g_ctl_snap[{i}].type != ORPHEUS_VALUE_{link["type"].upper()}) return ORPHEUS_ERR_INVALID_ARG;')
                    lines.append(f'    tune_data.field_{offset}[0] = g_ctl_snap[{i}].value.{field};')
                    lines.append('    }')
                    continue
                s_dst = self._sanitized_node_id(link["dst_node"])
                lines.append(f'    if (g_iface_{s_dst}->set_parameter == NULL) return ORPHEUS_ERR_UNSUPPORTED;')
                if link["type"] == "string":
                    lines.append(f'        g_ctl_snap[{i}].value.str = g_ctl_str{i};')
                lines.append(
                    f'    rc = g_iface_{s_dst}->set_parameter(g_state_{s_dst}, "{link["dst_param"]}",'
                    f' &g_ctl_snap[{i}]);'
                )
                lines.append('    if (rc != ORPHEUS_OK) return rc;')
                lines.append('    }')
            lines.append('    return ORPHEUS_OK;')
            lines.append('}')
            lines.append("")

        # Init function（win 宿主模式下非 static，供 host_win.c 调用）
        lines.append('int orpheus_generated_init(uint32_t sample_rate, uint32_t block_size) {')
        lines.append('    int rc;')
        lines.append('    OrpheusConfig config;')
        lines.append('    orpheus_graph_clear_error();')
        lines.append('    if (g_graph_initialized || g_created_nodes != 0)')
        lines.append('        return orpheus_graph_fail("init", "", "", ORPHEUS_ERR_INVALID_ARG);')
        lines.append('    memset(g_faults,0,sizeof(g_faults));')
        lines.append('    memset(&g_process_gate,0,sizeof(g_process_gate));')
        lines.append('    orpheus_control_reset();')
        lines.append('    g_block_counter = 0;')
        lines.append('    orpheus_chain_reset();')
        lines.append('    g_frame_index = 0;')
        lines.append('    g_timeline_epoch++;')
        lines.append('    g_timeline_flags = ORPHEUS_TIMELINE_DISCONTINUITY;')
        for buf_id in plan.buffers:
            s_buf = buf_id.replace("-", "_").replace(".", "_")
            lines.append(f'    memset(g_buf_{s_buf}, 0, sizeof(g_buf_{s_buf}));')
        for info in bridge_srcs.values():
            lines.append(f'    memset(g_stage_buf_{info["sym"]}, 0, sizeof(g_stage_buf_{info["sym"]}));')
        for task in getattr(plan, "tasks", []):
            task_sym = self._sanitized_node_id(task["id"])
            lines.append(f'    g_task_counter_{task_sym} = 0;')
            lines.append(f'    g_task_frame_index_{task_sym} = 0;')
            lines.append(
                f'    g_task_timeline_flags_{task_sym} = ORPHEUS_TIMELINE_DISCONTINUITY;'
            )
            if task.get("trigger_group"):
                lines.append(f'    memset(&g_trigger_stats_{task_sym}, 0, sizeof(g_trigger_stats_{task_sym}));')
                lines.append(f'    g_trigger_last_sequence_{task_sym} = 0;')
                lines.append(f'    g_trigger_next_frame_{task_sym} = 0;')
                lines.append(f'    g_trigger_epoch_{task_sym} = 0;')
                lines.append(f'    g_trigger_seen_{task_sym} = 0;')
        for i in range(len(bridge_copies)):
            lines.append(f'    g_bridge_cursor_{i} = 0;')
        for i in range(len(task_bridge_copies)):
            lines.append(f'    ORPHEUS_ATOMIC_STORE(&g_task_read_{i}, 0);')
            lines.append(f'    ORPHEUS_ATOMIC_STORE(&g_task_write_{i}, 0);')
            lines.append(f'    ORPHEUS_ATOMIC_STORE(&g_task_underruns_{i}, 0);')
            lines.append(f'    ORPHEUS_ATOMIC_STORE(&g_task_overruns_{i}, 0);')
        lines.append('    config.sample_rate = sample_rate;')
        lines.append('    config.block_size = block_size;')
        lines.append('    config.param_ids = NULL;')
        lines.append('    config.param_values = NULL;')
        lines.append('    config.param_count = 0;')
        lines.append("")

        # Assign interface getters
        lines.append('    /* 1. 绑定组件接口（拓扑执行顺序）。 */')
        for node_id in plan.execution_order:
            cfg = plan.node_configs[node_id]
            s = self._sanitized_node_id(node_id)
            comp_target = self._component_target_name(cfg["component"])
            lines.append(f'    g_iface_{s} = {comp_target}_get_interface();')
        lines.append("")

        # Assign buffer pointer arrays by port id -> slot index
        lines.append('    /* 2. 绑定 Buffer 路由：同一输出的多个消费者共享只读块。 */')
        for node_id in plan.execution_order:
            s = self._sanitized_node_id(node_id)
            cfg = plan.node_configs[node_id]
            for idx, port_id in enumerate(cfg.get("input_ports", [])):
                buf = port_buffer.get(f"{node_id}:{port_id}")
                if buf:
                    lines.append(f'    g_inputs_{s}[{idx}] = {buf};')
            for idx, port_id in enumerate(cfg.get("output_ports", [])):
                buf = port_buffer.get(f"{node_id}:{port_id}")
                if buf:
                    lines.append(f'    g_outputs_{s}[{idx}] = {buf};')
        lines.append("")

        # Initialize buffer structs
        lines.append('    /* 3. 初始化静态 Buffer 描述符。 */')
        for i, slot in enumerate(plan.graph_parameter_slots):
            _, fmt = self._signal_type("f32" if slot["kind"] == "float" else "i32")
            literal = f'{float(slot["value"]):.9e}f' if slot["kind"] == "float" else str(int(slot["value"]))
            lines.extend([
                f'    g_parameter_value_{i} = {literal};',
                f'    g_parameter_ready_{i} = {"false" if "source_node" in slot else "true"};',
                f'    g_parameter_buffer_{i}.data = &g_parameter_bound_{i};',
                f'    g_parameter_buffer_{i}.format = {fmt};',
                f'    g_parameter_buffer_{i}.channels = g_parameter_buffer_{i}.frame_capacity = g_parameter_buffer_{i}.frame_count = 1u;',
                f'    g_parameter_buffer_{i}.interleaved = true;',
            ])
        for buf_id, buf in plan.buffers.items():
            s_buf = buf_id.replace("-", "_").replace(".", "_")
            lines.append(f'    g_buffer_{s_buf}.data = g_buf_{s_buf};')
            _, abi_format = self._signal_type(buf.get("sample_format", "f32"))
            lines.append(f'    g_buffer_{s_buf}.format = {abi_format};')
            lines.append(f'    g_buffer_{s_buf}.channels = {buf["channels"]};')
            lines.append(f'    g_buffer_{s_buf}.frame_capacity = {buf["frame_count"]};')
            lines.append(f'    g_buffer_{s_buf}.frame_count = {0 if buf.get("initially_empty") else buf["frame_count"]};')
            lines.append(f'    g_buffer_{s_buf}.interleaved = 1;')
        # rate-bridge staging buffer 初始化
        for src, info in bridge_srcs.items():
            lines.append(f'    g_stage_{info["sym"]}.data = g_stage_buf_{info["sym"]};')
            lines.append(f'    g_stage_{info["sym"]}.format = ORPHEUS_FORMAT_F32;')
            lines.append(f'    g_stage_{info["sym"]}.channels = {info["channels"]};')
            lines.append(f'    g_stage_{info["sym"]}.frame_capacity = {info["stride"]};')
            lines.append(f'    g_stage_{info["sym"]}.frame_count = {info["stride"]};')
            lines.append(f'    g_stage_{info["sym"]}.interleaved = 1;')
        for discard in discard_outputs:
            lines.append(f'    g_discard_{discard["sym"]}.data = g_discard_data_{discard["sym"]};')
            _, abi_format = self._signal_type(discard["sample_format"])
            lines.append(f'    g_discard_{discard["sym"]}.format = {abi_format};')
            lines.append(f'    g_discard_{discard["sym"]}.channels = {discard["channels"]};')
            lines.append(f'    g_discard_{discard["sym"]}.frame_capacity = {discard["frames"]};')
            lines.append(f'    g_discard_{discard["sym"]}.frame_count = {discard["frames"]};')
            lines.append(f'    g_discard_{discard["sym"]}.interleaved = 1;')
        lines.append("")

        # Create and prepare instances (with per-node parameter tables)
        lines.append('    /* 4. 按执行顺序创建并 prepare 节点。 */')
        for node_index, node_id in enumerate(plan.execution_order):
            cfg = plan.node_configs[node_id]
            s = self._sanitized_node_id(node_id)
            params = cfg.get("params", {})
            channels = int(float(params.get("channels", 2)))
            lines.append(
                f'    /* {self._c_escape(node_id)}: {self._c_escape(cfg["component"])} */'
            )
            lines.append(f'    config.channels = {channels};')
            node_sr = cfg.get("sample_rate", 0) or plan.sample_rate
            node_bs = cfg.get("block_size", 0) or cfg.get("frames", 0) or plan.block_size
            lines.append(f'    config.sample_rate = {node_sr};')
            lines.append(f'    config.block_size = {node_bs};')
            if params:
                lines.append(f'    config.param_ids = g_param_ids_{s};')
                lines.append(f'    config.param_values = g_param_vals_{s};')
                lines.append(f'    config.param_count = {len(params)};')
            else:
                lines.append('    config.param_ids = NULL;')
                lines.append('    config.param_values = NULL;')
                lines.append('    config.param_count = 0;')
            st = self._state_type(node_id, plan)
            if st:
                lines.append(f'    config.state_block = {self._state_ref(node_id, plan)};')
            else:
                lines.append('    config.state_block = NULL;')
            lines.append(f'    rc = g_iface_{s}->create(&g_state_{s}, &config);')
            lines.append(
                f'    if (rc != ORPHEUS_OK) return orpheus_graph_init_fail("create", '
                f'"{self._c_escape(node_id)}", "{self._c_escape(cfg["component"])}", rc);'
            )
            lines.append(f'    g_created_nodes = {node_index + 1};')
            lines.append(f'    rc = g_iface_{s}->prepare(g_state_{s}, &config);')
            lines.append(
                f'    if (rc != ORPHEUS_OK) return orpheus_graph_init_fail("prepare", '
                f'"{self._c_escape(node_id)}", "{self._c_escape(cfg["component"])}", rc);'
            )
            lines.append(f'    if (g_iface_{s}->register_slots) {{')
            lines.append(f'        g_reg.ctx = g_state_{s};')
            lines.append(f'        orpheus_control_set_reg_node("{node_id}", g_state_{s}, g_iface_{s});')
            lines.append(f'        rc = g_iface_{s}->register_slots(g_state_{s}, &g_reg);')
            lines.append(
                f'        if (rc != ORPHEUS_OK) return orpheus_graph_init_fail("register_slots", '
                f'"{self._c_escape(node_id)}", "{self._c_escape(cfg["component"])}", rc);'
            )
            lines.append('    }')
            if cfg.get("host_ports"):
                lines.extend([
                    f'    rc = orpheus_control_validate_audio("{self._c_escape(node_id)}");',
                    f'    if (rc != ORPHEUS_OK) return orpheus_graph_init_fail("host_ports", '
                    f'"{self._c_escape(node_id)}", "{self._c_escape(cfg["component"])}", rc);',
                ])
        if embed_in_nodes or embed_out_nodes:
            lines.append('    rc = orpheus_platform_io_init();')
            lines.append('    if (rc != ORPHEUS_OK) return orpheus_graph_init_fail("platform_io:init", "", "", rc);')
        lines.append('    orpheus_generated_bridge_init();')
        for d in link_nodes:
            lines.append(f'    orpheus_link_{self._uart_link_sym(d)}_init();')
        for sym in releases:
            for direction in ("request", "response"):
                if releases[sym].get("snapshot_" + direction):
                    lines.append(f'    last_{direction}_{sym} = 0;')
            lines.append(f'    pending_{sym} = 0; sequence_{sym} = 0;')
        lines.append('    rc = resource_init();')
        lines.append('    if (rc) return orpheus_graph_init_fail("resources", "", "", rc);')
        lines.append('    g_graph_initialized = 1;')
        lines.append('    return ORPHEUS_OK;')
        lines.append('}')
        lines.append("")

        chain_resets: list[str] = []
        scope_start = len(lines)
        chain_blocks: dict[str, tuple[list[str], list[str]]] = {}
        lines.append('int orpheus_generated_process(uint32_t frame_count) {')
        if win_host:
            lines.append('    orpheus_host_device_out_invalidate();')
        lines.append('    int rc;')
        lines.append('    OrpheusProcessContext ctx;')
        lines.append('    orpheus_graph_clear_error();')
        lines.append('    if (!g_graph_initialized)')
        lines.append('        return orpheus_graph_fail("process", "", "", ORPHEUS_ERR_INVALID_ARG);')
        if getattr(plan, "task_release_routes", []) or getattr(plan, "task_release_targets", []):
            lines.append('    return orpheus_graph_fail("process:release_adapter_required", "", "", ORPHEUS_ERR_UNSUPPORTED);')
        elif (getattr(plan, "schedule", None) or {}).get("multi_clock"):
            lines.append('    return orpheus_graph_fail("process:multi_clock", "", "", ORPHEUS_ERR_UNSUPPORTED);')
        lines.append(f'    ctx.sample_rate = {plan.sample_rate};')
        lines.append('    ctx.scratch = NULL;')
        lines.append('    ctx.scratch_size = 0;')
        lines.append('    const uint32_t advance = frame_count > 0 ? frame_count : ORPHEUS_GRAPH_TICK;')
        lines.append("")
        if embed_in_nodes or embed_out_nodes:
            lines.append('    rc = orpheus_platform_io_pre_block(NULL);')
            lines.append('    if (rc != ORPHEUS_OK) return orpheus_graph_fail("platform_io:pre", "", "", rc);')
            lines.append('')
        primary = 'NULL'
        roots = [t for t in plan.tasks if not t.get("activation")]
        if releases and len(roots) == 1:
            primary = f'"{self._c_escape(roots[0]["id"])}"'
            lines.append(f'    orpheus_control_commit_bulk_task({primary});')
        else:
            lines.append('    orpheus_control_commit_bulk();')
        lines.append('')
        for node_id in plan.execution_order:
            block_start = len(lines)
            cfg = plan.node_configs[node_id]
            s = self._sanitized_node_id(node_id)
            n_in = len(cfg.get("input_ports", []))
            n_out = len(cfg.get("output_ports", []))
            in_name = f'g_inputs_{s}' if n_in else 'NULL'
            out_name = f'g_outputs_{s}' if n_out else 'NULL'
            # 静态调度：优先编译器推导的 period（主 tick 数），旧 plan 回退 divisor
            period = int(cfg.get("period", 0) or cfg.get("divisor", 1))
            frames = cfg.get("frames", 0)
            if period > 1:
                if task_sequence:
                    phase = int(cfg.get("phase", 0))
                    lines.append(f'    if (g_block_counter % {period} == {phase}) {{')
                else:
                    lines.append(f'    if ((g_block_counter + 1) % {period} == 0) {{')
            indent = '        ' if period > 1 else '    '
            lines.append(
                f'{indent}/* {self._c_escape(node_id)}: {self._c_escape(cfg["component"])} */'
            )
            for i, cp in enumerate(task_bridge_copies):
                if cp["dst_node"] == node_id and not cp["rate_bridge"]:
                    lines.append(
                        f'{indent}{{ int rc = orpheus_task_bridge_pop_{i}(); if (rc) '
                        f'return orpheus_graph_fail("bridge_stats", "{self._c_escape(node_id)}", '
                        f'"{self._c_escape(cfg["component"])}", rc); }}')
            lines.append(f'{indent}ctx.state = g_state_{s};')
            node_sr = cfg.get("sample_rate", 0) or plan.sample_rate
            lines.append(f'{indent}ctx.sample_rate = {node_sr};')
            count_expr = "frame_count" if cfg["component"] == "orpheus.builtin.device_in" else f"{frames} > 0 ? {frames} : frame_count"
            lines.append(f'{indent}ctx.frame_count = {count_expr};')
            frame_step = int(cfg.get("frame_step", 0))
            step_expr = str(frame_step) if frame_step else "ctx.frame_count"
            origin_expr = f' + UINT64_C({int(cfg.get("frame_origin", 0))})' if task_sequence else ''
            lines.append(
                f'{indent}ctx.frame_index = (g_block_counter / {period}u) '
                f'* (uint64_t){step_expr}{origin_expr};'
            )
            lines.append(f'{indent}ctx.timestamp = ctx.sample_rate > 0 ? (double)ctx.frame_index / (double)ctx.sample_rate : 0.0;')
            lines.append(f'{indent}ctx.epoch = g_timeline_epoch;')
            lines.append(f'{indent}ctx.valid_frames = ctx.frame_count;')
            lines.append(
                f'{indent}ctx.timeline_flags = g_timeline_flags | '
                f'(g_block_counter < {period}u ? ORPHEUS_TIMELINE_DISCONTINUITY : ORPHEUS_TIMELINE_NONE);'
            )
            lines.append(f'{indent}ctx.inputs = (const OrpheusBuffer* const*){in_name};')
            lines.append(f'{indent}ctx.outputs = {out_name};')
            lines.append(f'{indent}ctx.input_count = {n_in};')
            lines.append(f'{indent}ctx.output_count = {n_out};')
            if task_sequence and ctl_links:
                lines.append(f'{indent}rc = control_tick({primary}, "{self._c_escape(node_id)}");')
                lines.append(f'{indent}if (rc != ORPHEUS_OK) return rc;')
            lines.append(f'{indent}rc = g_iface_{s}->process(g_state_{s}, &ctx);')
            lines.append(
                f'{indent}if (rc != ORPHEUS_OK) return orpheus_graph_fail("process", '
                f'"{self._c_escape(node_id)}", "{self._c_escape(cfg["component"])}", rc);'
            )
            publish_start = len(lines)
            # rate-bridge：本节点是桥接源时，触发后把 staging 的新鲜块滚入桥接 buffer
            for i, cp in enumerate(bridge_copies):
                if cp["src_node"] != node_id:
                    continue
                drive_port = cfg.get("output_drive_ports", {}).get(cp["src"].split(":", 1)[1], "UINT32_MAX")
                lines.append(f'{indent}if (publish_port == UINT32_MAX || publish_port == {drive_port}) {{')
                lines.append(f'{indent}orpheus_rate_bridge_push_{i}(delivery_buffer ? delivery_buffer : &g_stage_{cp["sym"]});')
                lines.append(f'{indent}}}')
            for i, cp in enumerate(task_bridge_copies):
                if cp["src_node"] == node_id and not cp["rate_bridge"]:
                    drive_port = cfg.get("output_drive_ports", {}).get(cp["src"].split(":", 1)[1], "UINT32_MAX")
                    lines.append(f'{indent}if (publish_port == UINT32_MAX || publish_port == {drive_port}) '
                                 f'orpheus_task_bridge_push_{i}(delivery_buffer ? delivery_buffer : &g_stage_{cp["sym"]});')
            invoke = lines[block_start:publish_start]
            publish = lines[publish_start:]
            del lines[block_start:]
            if period > 1:
                invoke = invoke[1:]
            chain_blocks[node_id] = (invoke, publish)
        declarations, calls, resets = self._generate_chain_scope(
            plan, "global", plan.execution_order, chain_blocks, "g_block_counter",
            "g_timeline_flags",
        )
        if win_host:
            output_symbol = 'g_chain_global_' + self._sanitized_node_id(device_out_nodes[0]) if device_out_nodes else None
            valid_expression = f'{output_symbol}.succeeded && {output_symbol}.last_counter+1==g_block_counter' if output_symbol else 'false'
            declarations.append('bool orpheus_host_device_out_valid(void) { return !orpheus_fault_load(&g_process_gate.requested) && (' + valid_expression + '); }')
            declarations.append('void orpheus_host_device_out_invalidate(void) { ' + (output_symbol + '.succeeded=false;' if output_symbol else '') + ' }')
        lines[scope_start:scope_start] = declarations
        lines.append('    int chain_result = ORPHEUS_OK;')
        lines.extend(calls)
        chain_resets.extend(resets)
        if embed_in_nodes or embed_out_nodes:
            lines.append('')
            lines.append('    rc = chain_result ? ORPHEUS_OK : orpheus_platform_io_post_block(NULL);')
            lines.append('    if (rc != ORPHEUS_OK) return orpheus_graph_fail("platform_io:post", "", "", rc);')
        if ctl_links:
            lines.append('')
            lines.append(f'    rc = control_tick({primary}, NULL);' if task_sequence
                         else '    rc = control_tick(NULL);')
        lines.append('    g_block_counter++;')
        lines.append('    g_frame_index += advance;')
        lines.append('    g_timeline_flags = ORPHEUS_TIMELINE_NONE;')
        lines.append('    return chain_result ? chain_result : rc;' if ctl_links else '    return chain_result;')
        lines.append('}')
        lines.append("")

        # 独立 Task 入口（Phase 1：调用方串行调度）。各入口使用自己的局部 tick 计数，
        # 同时保留上面的全局兼容入口，旧宿主与逐字节一致性行为不变。
        for task in getattr(plan, "tasks", []):
            task_id = task["id"]
            task_sym = self._sanitized_node_id(task_id)
            task_nodes = task.get("execution_order", [])
            task_periods = (task.get("schedule") or {}).get("periods", {})
            task_phases = (task.get("schedule") or {}).get("phases", task.get("phases", {}))
            task_node_set = set(task_nodes)
            task_ctl_links = [
                (i, link) for i, link in enumerate(ctl_links)
                if link["src_node"] in task_node_set and link["dst_node"] in task_node_set
            ]
            task_has_platform_io = any(
                nid in task_node_set for nid in (*embed_in_nodes, *embed_out_nodes)
            )
            external_trigger = bool(task.get("trigger_group"))
            scope_start = len(lines)
            chain_blocks = {}
            if external_trigger:
                lines.append(f'int orpheus_generated_process_task_{task_sym}_at(')
                lines.append('    uint32_t frame_count, const OrpheusExternalTriggerContext* trigger) {')
            else:
                lines.append(f'int orpheus_generated_process_task_{task_sym}(uint32_t frame_count) {{')
            lines.append('    int rc;')
            lines.append('    OrpheusProcessContext ctx;')
            lines.append('    orpheus_graph_clear_error();')
            lines.append('    if (!g_graph_initialized)')
            lines.append(
                f'        return orpheus_graph_fail("process_task:{self._c_escape(task_id)}", '
                f'"", "", ORPHEUS_ERR_INVALID_ARG);'
            )
            if task_sym in releases:
                frames = int(task["block_size"])
                lines.extend([
                    f'    if (!pending_{task_sym} || (frame_count && frame_count != {frames}u))',
                    '        return ORPHEUS_ERR_PROCESSING;',
                    f'    pending_{task_sym} = 0;',
                    f'    frame_count = {frames}u;',
                ])
            lines.append(f'    ctx.sample_rate = {int(task.get("sample_rate", plan.sample_rate))};')
            lines.append('    ctx.scratch = NULL;')
            lines.append('    ctx.scratch_size = 0;')
            task_tick = int((task.get("schedule") or {}).get("tick", 0)) \
                or int(task.get("block_size", plan.block_size))
            lines.append(
                f'    const uint32_t advance = frame_count > 0 ? frame_count : {task_tick}u;'
            )
            if external_trigger:
                lines.append('    if (trigger != NULL) {')
                lines.append(f'        g_trigger_stats_{task_sym}.calls++;')
                lines.append(f'        if (g_trigger_seen_{task_sym} && trigger->epoch == g_trigger_epoch_{task_sym}) {{')
                lines.append(f'            if (trigger->sequence != g_trigger_last_sequence_{task_sym} + 1u) g_trigger_stats_{task_sym}.sequence_errors++;')
                lines.append(f'            if (trigger->frame_index != g_trigger_next_frame_{task_sym}) g_trigger_stats_{task_sym}.frame_errors++;')
                lines.append('        }')
                lines.append(f'        g_trigger_seen_{task_sym} = 1u;')
                lines.append(f'        g_trigger_epoch_{task_sym} = trigger->epoch;')
                lines.append(f'        g_trigger_last_sequence_{task_sym} = trigger->sequence;')
                lines.append(f'        g_trigger_next_frame_{task_sym} = trigger->frame_index + trigger->frames;')
                lines.append('    }')
            if task_has_platform_io:
                lines.append(f'    rc = orpheus_platform_io_pre_block("{self._c_escape(task_id)}");')
                lines.append('    if (rc != ORPHEUS_OK) return orpheus_graph_fail("platform_io:pre", "", "", rc);')
            if task_sequence:
                lines.append(f'    orpheus_control_commit_bulk_task("{self._c_escape(task_id)}");')
            else:
                lines.append('    orpheus_control_commit_bulk();')
            for node_id in task_nodes:
                block_start = len(lines)
                cfg = plan.node_configs[node_id]
                s = self._sanitized_node_id(node_id)
                n_in = len(cfg.get("input_ports", []))
                n_out = len(cfg.get("output_ports", []))
                in_name = f'g_inputs_{s}' if n_in else 'NULL'
                out_name = f'g_outputs_{s}' if n_out else 'NULL'
                period = int(task_periods.get(
                    node_id, cfg.get("period", 0) or cfg.get("divisor", 1)
                )) if task_sequence else int(task_periods.get(node_id, 1))
                frames = cfg.get("frames", 0)
                if period > 1:
                    if task_sequence:
                        phase = int(task_phases.get(node_id, 0))
                        lines.append(
                            f'    if (g_task_counter_{task_sym} % {period} == {phase}) {{'
                        )
                    else:
                        lines.append(f'    if ((g_task_counter_{task_sym} + 1) % {period} == 0) {{')
                indent = '        ' if period > 1 else '    '
                lines.append(
                    f'{indent}/* {self._c_escape(node_id)}: {self._c_escape(cfg["component"])} */'
                )
                for i, cp in enumerate(task_bridge_copies):
                    if cp["dst_node"] == node_id:
                        lines.append(
                            f'{indent}{{ int rc = orpheus_task_bridge_pop_{i}(); if (rc) '
                            f'return orpheus_graph_fail("bridge_stats", "{self._c_escape(node_id)}", '
                            f'"{self._c_escape(cfg["component"])}", rc); }}')
                lines.append(f'{indent}ctx.state = g_state_{s};')
                node_sr = cfg.get("sample_rate", 0) or plan.sample_rate
                lines.append(f'{indent}ctx.sample_rate = {node_sr};')
                count_expr = "frame_count" if cfg["component"] == "orpheus.builtin.device_in" else f"{frames} > 0 ? {frames} : frame_count"
                lines.append(f'{indent}ctx.frame_count = {count_expr};')
                frame_step = int(cfg.get("frame_step", 0))
                step_expr = str(frame_step) if frame_step else "ctx.frame_count"
                origin_expr = f' + UINT64_C({int(cfg.get("frame_origin", 0))})' if task_sequence else ''
                if external_trigger and task_sequence and not cfg.get("timeline_from_delivery"):
                    quantum = (
                        Fraction(str(node_sr)) * int(task.get("block_size", plan.block_size))
                        / Fraction(str(task.get("sample_rate", plan.sample_rate)))
                    )
                    lines.append(f'{indent}if (trigger != NULL) {{')
                    if quantum.denominator != 1:
                        lines.append(
                            f'{indent}    return orpheus_graph_fail("process_task:{self._c_escape(task_id)}", '
                            f'"{self._c_escape(node_id)}", "{self._c_escape(cfg["component"])}", '
                            'ORPHEUS_ERR_INVALID_ARG);'
                        )
                    else:
                        lines.append(
                            f'{indent}    if (trigger->frame_index > UINT64_MAX - UINT64_C({quantum.numerator}) ||'
                        )
                        lines.append(
                            f'{indent}        trigger->frame_index + UINT64_C({quantum.numerator}) < ctx.frame_count)'
                        )
                        lines.append(
                            f'{indent}        return orpheus_graph_fail("process_task:{self._c_escape(task_id)}", '
                            f'"{self._c_escape(node_id)}", "{self._c_escape(cfg["component"])}", '
                            'ORPHEUS_ERR_INVALID_ARG);'
                        )
                        lines.append(
                            f'{indent}    ctx.frame_index = trigger->frame_index + '
                            f'UINT64_C({quantum.numerator}) - ctx.frame_count;'
                        )
                    lines.append(f'{indent}}} else {{')
                    lines.append(
                        f'{indent}    ctx.frame_index = (g_task_counter_{task_sym} / {period}u) '
                        f'* (uint64_t){step_expr}{origin_expr};'
                    )
                    lines.append(f'{indent}}}')
                elif external_trigger and not cfg.get("timeline_from_delivery"):
                    lines.append(
                        f'{indent}ctx.frame_index = trigger != NULL ? trigger->frame_index : '
                        f'(g_task_counter_{task_sym} / {period}u) * (uint64_t){step_expr};'
                    )
                else:
                    lines.append(
                        f'{indent}ctx.frame_index = (g_task_counter_{task_sym} / {period}u) '
                        f'* (uint64_t){step_expr}{origin_expr};'
                    )
                lines.append(
                    f'{indent}ctx.timestamp = ctx.sample_rate > 0 ? '
                    f'(double)ctx.frame_index / (double)ctx.sample_rate : 0.0;'
                )
                if external_trigger:
                    lines.append(f'{indent}ctx.epoch = trigger != NULL ? trigger->epoch : g_timeline_epoch;')
                    lines.append(f'{indent}ctx.valid_frames = trigger != NULL ? trigger->frames : ctx.frame_count;')
                    lines.append(
                        f'{indent}ctx.timeline_flags = trigger != NULL ? trigger->flags : '
                        f'(g_task_timeline_flags_{task_sym} | '
                        f'(g_task_counter_{task_sym} < {period}u '
                        f'? ORPHEUS_TIMELINE_DISCONTINUITY : ORPHEUS_TIMELINE_NONE));'
                    )
                else:
                    lines.append(f'{indent}ctx.epoch = g_timeline_epoch;')
                    lines.append(f'{indent}ctx.valid_frames = ctx.frame_count;')
                    lines.append(
                        f'{indent}ctx.timeline_flags = g_task_timeline_flags_{task_sym} | '
                        f'(g_task_counter_{task_sym} < {period}u '
                        f'? ORPHEUS_TIMELINE_DISCONTINUITY : ORPHEUS_TIMELINE_NONE);'
                    )
                lines.append(f'{indent}ctx.inputs = (const OrpheusBuffer* const*){in_name};')
                lines.append(f'{indent}ctx.outputs = {out_name};')
                lines.append(f'{indent}ctx.input_count = {n_in};')
                lines.append(f'{indent}ctx.output_count = {n_out};')
                if task_sequence and task_ctl_links:
                    lines.append(
                        f'{indent}rc = control_tick("{self._c_escape(task_id)}", '
                        f'"{self._c_escape(node_id)}");'
                    )
                    lines.append(f'{indent}if (rc != ORPHEUS_OK) return rc;')
                lines.append(f'{indent}rc = g_iface_{s}->process(g_state_{s}, &ctx);')
                lines.append(
                    f'{indent}if (rc != ORPHEUS_OK) return orpheus_graph_fail("process_task:{self._c_escape(task_id)}", '
                    f'"{self._c_escape(node_id)}", "{self._c_escape(cfg["component"])}", rc);'
                )
                publish_start = len(lines)
                for i, cp in enumerate(bridge_copies):
                    if cp["src_node"] != node_id:
                        continue
                    drive_port = cfg.get("output_drive_ports", {}).get(cp["src"].split(":", 1)[1], "UINT32_MAX")
                    lines.append(f'{indent}if (publish_port == UINT32_MAX || publish_port == {drive_port}) {{')
                    lines.append(f'{indent}orpheus_rate_bridge_push_{i}(delivery_buffer ? delivery_buffer : &g_stage_{cp["sym"]});')
                    lines.append(f'{indent}}}')
                for i, cp in enumerate(task_bridge_copies):
                    if cp["src_node"] == node_id:
                        drive_port = cfg.get("output_drive_ports", {}).get(cp["src"].split(":", 1)[1], "UINT32_MAX")
                        lines.append(f'{indent}if (publish_port == UINT32_MAX || publish_port == {drive_port}) '
                                     f'orpheus_task_bridge_push_{i}(delivery_buffer ? delivery_buffer : &g_stage_{cp["sym"]});')
                invoke = lines[block_start:publish_start]
                publish = lines[publish_start:]
                del lines[block_start:]
                if period > 1:
                    invoke = invoke[1:]
                chain_blocks[node_id] = (invoke, publish)
            declarations, calls, resets = self._generate_chain_scope(
                plan, f"task_{task_sym}", task_nodes, chain_blocks,
                f"g_task_counter_{task_sym}", f"g_task_timeline_flags_{task_sym}",
                task_periods, task_phases, external_trigger,
            )
            lines[scope_start:scope_start] = declarations
            lines.append('    int chain_result = ORPHEUS_OK;')
            lines.extend(calls)
            chain_resets.extend(resets)
            if task_has_platform_io:
                lines.append(f'    rc = chain_result ? ORPHEUS_OK : orpheus_platform_io_post_block("{self._c_escape(task_id)}");')
                lines.append('    if (rc != ORPHEUS_OK) return orpheus_graph_fail("platform_io:post", "", "", rc);')
            if task_ctl_links:
                lines.append(
                    f'    rc = control_tick("{self._c_escape(task_id)}", NULL);'
                    if task_sequence else f'    rc = control_tick("{self._c_escape(task_id)}");'
                )
            if releases.get(task_sym, {}).get("snapshot_response"):
                guard = '!chain_result && !rc' if task_ctl_links else '!chain_result'
                lines.append(f'    if ({guard}) {{ int sent; chain_result = transfer_response_{task_sym}(&sent); }}')
            lines.append(f'    g_task_counter_{task_sym}++;')
            lines.append(f'    g_task_frame_index_{task_sym} += advance;')
            lines.append(f'    g_task_timeline_flags_{task_sym} = ORPHEUS_TIMELINE_NONE;')
            lines.append('    return chain_result ? chain_result : rc;' if task_ctl_links else '    return chain_result;')
            lines.append('}')
            if external_trigger:
                lines.append(f'int orpheus_generated_process_task_{task_sym}(uint32_t frame_count) {{')
                lines.append(f'    return orpheus_generated_process_task_{task_sym}_at(frame_count, NULL);')
                lines.append('}')
                lines.append(f'const OrpheusTriggerStats* orpheus_generated_trigger_stats_{task_sym}(void) {{')
                lines.append(f'    return &g_trigger_stats_{task_sym};')
                lines.append('}')
            lines.append("")

        lines.append('static void orpheus_chain_reset(void) {')
        lines.extend(chain_resets)
        lines.append('}')
        if any(self._state_type(nid, plan) for nid in plan.execution_order):
            lines.append('void* orpheus_arena_base(void) { return &g_arena; }')
        else:
            lines.append('void* orpheus_arena_base(void) { return NULL; }')
        lines.append('void orpheus_generated_teardown(void) {')
        lines.append('    orpheus_generated_bridge_destroy();')
        for node_index, node_id in reversed(list(enumerate(plan.execution_order))):
            s = self._sanitized_node_id(node_id)
            lines.append(
                f'    if (g_created_nodes > {node_index} && g_iface_{s} != NULL && g_state_{s} != NULL) '
                f'g_iface_{s}->destroy(g_state_{s});'
            )
            lines.append(f'    g_state_{s} = NULL;')
        lines.append('    g_created_nodes = 0;')
        if has_external:
            lines.append('    orpheus_graph_set_release_handler(NULL, NULL);')
        lines.append('    g_graph_initialized = 0;')
        lines.append('}')
        lines.append("")

        if win_host:
            # win 宿主（host_win.c）接口：设备 buffer 访问器 + arena 基址（RESOLVE 用）。
            # device_in 的输出 buffer 由宿主在 process 前填充；device_out 的输入 buffer
            # 由宿主在 process 后取走（与 rt_host 的职责划分一致）。
            def _port_buf(node_id: str, port_id: str) -> str | None:
                return port_buffer.get(f"{node_id}:{port_id}")

            in_buf = _port_buf(device_in_nodes[0], "out") if device_in_nodes else None
            out_buf = "&g_device_buffer_" + self._sanitized_node_id(device_out_nodes[0]) if device_out_nodes else None
            lines.append('/* win 宿主接口（orpheus_generated.h） */')
            lines.append('OrpheusBuffer* orpheus_host_device_in_buffer(void) {')
            lines.append(f'    return {in_buf if in_buf else "NULL"};')
            lines.append('}')
            lines.append('OrpheusBuffer* orpheus_host_device_out_buffer(void) {')
            lines.append(f'    return {out_buf if out_buf else "NULL"};')
            lines.append('}')
            lines.append("")

        source = "\n".join(lines)
        pattern = r"(?m)^int (orpheus_generated_process(?:_task_\w+)?)(\([^;{]*\)) \{"
        wrappers = []
        def wrap(match):
            name, signature = match.group(1), match.group(2)
            args = ", ".join(part.strip().split()[-1].lstrip("*")
                             for part in signature[1:-1].split(","))
            wrappers.append(f"int {name}{signature} {{\n"
                "    int result;\n"
                "    if(!orpheus_process_enter(&g_process_gate)) return ORPHEUS_OK;\n"
                f"    result={name}_impl({args});\n"
                "    orpheus_process_leave(&g_process_gate);\n"
                "    return result;\n}")
            return f"static int {name}_impl{signature} {{"
        source = re.sub(pattern, wrap, source)
        path.write_text(source + "\n" + "\n".join(wrappers) + "\n", encoding="utf-8")

    def _generate_chain_scope(
        self, plan: ExecutionPlan, scope: str, nodes: list[str],
        blocks: dict[str, tuple[list[str], list[str]]], counter: str, flags: str,
        periods: dict[str, int] | None = None, phases: dict[str, int] | None = None,
        external_trigger: bool = False,
    ) -> tuple[list[str], list[str], list[str]]:
        symbols = {nid: f'g_chain_{scope}_{self._sanitized_node_id(nid)}' for nid in nodes}
        definitions: list[str] = []
        resets: list[str] = []
        calls = [
            f'    const OrpheusChainRun chain_run = {{{counter}, frame_count, {flags}, '
            f'g_timeline_epoch, {"trigger" if external_trigger else "NULL"}, '
            f'{"false" if scope == "global" else "true"}}};',
        ]
        for symbol in symbols.values():
            definitions.append(f'static OrpheusChainNode {symbol};')
        for nid, symbol in symbols.items():
            resets.append(f'    {symbol}.calls = 0;')
            cfg = plan.node_configs[nid]
            invoke, publish = blocks[nid]
            definitions.extend([
                f'static int {symbol}_invoke(OrpheusChainNode* node, const OrpheusChainRun* run) {{',
                '    int rc;',
                '    OrpheusProcessContext ctx = {0};',
                '    const uint32_t frame_count = run->frame_count;',
                '    OrpheusChainCall call = {node, run};',
                '    const OrpheusFaultContinuation continuation = {{&call, orpheus_chain_continue, node->child_count, orpheus_chain_emit}, orpheus_chain_report_fault};',
                '    ctx.continuation = &continuation.base;',
                '    ctx.trigger_input = UINT32_MAX;',
                '    ctx.delivery = run->delivery;',
            ])
            if cfg.get("release_task"):
                # 释放接点只交付一次请求，不执行占位节点的组件算法。
                invoke = [f'    return release_{self._sanitized_node_id(cfg["release_task"])}();']
            if cfg.get("timeline_from_delivery"):
                definitions.append(
                    f'    if (!run->delivery) return orpheus_graph_fail("delivery", '
                    f'"{self._c_escape(nid)}", "{self._c_escape(cfg["component"])}", ORPHEUS_ERR_INVALID_ARG);')
            input_count = len(cfg.get("input_ports", []))
            if input_count:
                definitions.append(f'    const OrpheusBuffer* delivery_inputs[{input_count}];')
            if external_trigger:
                definitions.append('    const OrpheusExternalTriggerContext* trigger = run->trigger;')
            for line in invoke:
                line = line.replace(counter, "run->counter").replace(flags, "run->timeline_flags")
                line = re.sub(r'\(run->counter / \d+u\)', '(node->calls - 1u)', line)
                line = re.sub(r'run->counter < \d+u', 'node->calls == 1u', line)
                if '->process(' in line:
                    definitions.extend([
                        '    if (run->delivery) {',
                        f'        if (run->input_port >= {input_count}u) return ORPHEUS_ERR_INVALID_ARG;',
                        '        ctx.trigger_input = run->input_port;',
                    ])
                    if input_count:
                        definitions.extend([
                            '        const OrpheusBuffer* buffer = run->delivery->buffer;',
                            '        if (buffer) {',
                            '            const OrpheusBuffer* expected = ctx.inputs[run->input_port];',
                            '            if (!expected || buffer->format != expected->format',
                            '                || buffer->channels != expected->channels',
                            '                || buffer->interleaved != expected->interleaved',
                            '                || buffer->frame_count > expected->frame_capacity)',
                            '                return ORPHEUS_ERR_INVALID_ARG;',
                            f'            for (uint32_t i = 0; i < {input_count}u; ++i) delivery_inputs[i] = ctx.inputs[i];',
                            '            delivery_inputs[run->input_port] = buffer;',
                            '            ctx.inputs = delivery_inputs;',
                        ])
                        audio_slots = [
                            index for index, port in enumerate(cfg["input_ports"])
                            if cfg["port_signatures"][port]["type"] == "audio"
                            and port not in cfg.get("input_audio_payload_ports", [])
                        ]
                        if audio_slots:
                            condition = " || ".join(
                                f"run->input_port == {index}u" for index in audio_slots)
                            definitions.extend([
                                f'            if ({condition})',
                                '                ctx.frame_count = ctx.valid_frames = buffer->frame_count;',
                            ])
                        definitions.append('        }')
                    definitions.extend([
                        '        ctx.frame_index = run->delivery->frame_index;',
                        '        ctx.epoch = run->delivery->epoch;',
                        '        ctx.timeline_flags = run->delivery->timeline_flags',
                        '            | (node->calls == 1u ? ORPHEUS_TIMELINE_DISCONTINUITY : 0u);',
                        '        ctx.timestamp = ctx.sample_rate > 0 ? (double)ctx.frame_index / ctx.sample_rate : 0.0;',
                        '    }',
                    ])
                if '->process(' in line:
                    slot_indices = [i for i, slot in enumerate(plan.graph_parameter_slots) if slot["node"] == nid]
                    definitions.extend(f'    if (!g_parameter_ready_{i}) return ORPHEUS_ERR_PROCESSING;' for i in slot_indices)
                    definitions.extend(f'    g_parameter_bound_{i} = g_parameter_value_{i};' for i in slot_indices)
                    definitions.append('    node->fault_frame=ctx.frame_index; node->fault_epoch=ctx.epoch;')
                definitions.append(line)
                if '->process(' in line and cfg["component"] == "orpheus.builtin.device_out":
                    output_sym=self._sanitized_node_id(nid)
                    definitions.extend([
                        '    if(rc==ORPHEUS_OK && !orpheus_fault_load(&node->fault->words[1])) {',
                        f'        memcpy(g_device_samples_{output_sym},ctx.inputs[0]->data,(size_t)ctx.frame_count*g_device_buffer_{output_sym}.channels*sizeof(float));',
                        f'        g_device_buffer_{output_sym}.frame_count=ctx.frame_count;', '    }',
                    ])
            if not cfg.get("release_task"):
                definitions.append('    return ORPHEUS_OK;')
            definitions.append('}')
            definitions.append(
                f'static int {symbol}_publish_selected(OrpheusChainNode* node, const OrpheusChainRun* run, uint32_t publish_port, const OrpheusBuffer* delivery_buffer) {{'
            )
            definitions.extend(publish)
            definitions.extend(['    return ORPHEUS_OK;', '}'])
            definitions.extend([
                f'static int {symbol}_publish(OrpheusChainNode* node, const OrpheusChainRun* run) {{',
                f'    return {symbol}_publish_selected(node, run, UINT32_MAX, NULL);',
                '}',
                f'static int {symbol}_publish_outlet(OrpheusChainNode* node, const OrpheusChainRun* run,',
                '    uint32_t output_port, const OrpheusDelivery* delivery) {',
                '    const OrpheusBuffer* source = NULL;',
                '    switch (output_port) {',
            ])
            node_sym = self._sanitized_node_id(nid)
            for port, number in cfg.get("output_drive_ports", {}).items():
                slot = cfg["output_ports"].index(port)
                if port in cfg.get("trigger_output_ports", []):
                    definitions.extend([
                        f'    case {number}u:',
                        '        if (!delivery || delivery->buffer) return ORPHEUS_ERR_INVALID_ARG;',
                        '        return ORPHEUS_OK;',
                    ])
                    continue
                definitions.append(f'    case {number}u: source = g_outputs_{node_sym}[{slot}];')
                definitions.append('        break;')
            definitions.extend([
                '    default: return ORPHEUS_ERR_INVALID_ARG;',
                '    }',
                '    if (!source || !delivery || !delivery->buffer',
                '        || delivery->buffer->format != source->format',
                '        || delivery->buffer->channels != source->channels',
                '        || delivery->buffer->interleaved != source->interleaved',
                '        || delivery->buffer->frame_count > source->frame_capacity)',
                '        return ORPHEUS_ERR_INVALID_ARG;',
            ])
            for port, number in cfg.get("output_drive_ports", {}).items():
                for i, e in enumerate(plan.resources.get("entries", [])):
                    if e.get("port") == port and e["node"] == nid:
                        definitions.append(f'    if (output_port == {number}u) orpheus_resource_capture('
                                           f'&resource_bindings[{i}], &resource_items[{i}], delivery);')
                slots = [(i, s) for i, s in enumerate(plan.graph_parameter_slots)
                         if s.get("source_node") == nid and s.get("source_port") == port]
                if not slots:
                    continue
                kind = slots[0][1]["kind"]
                ctype, fmt = self._signal_type("f32" if kind == "float" else "i32")
                definitions.extend([
                    f'    if (output_port == {number}u) {{',
                    f'        if (delivery->buffer->frame_count != 1u || delivery->buffer->channels != 1u',
                    f'            || !delivery->buffer->data || delivery->buffer->format != {fmt}) return ORPHEUS_ERR_INVALID_ARG;',
                    f'        const {ctype} value = *(const {ctype}*)delivery->buffer->data;',
                ])
                if kind == "float":
                    definitions.append('        if (!(value >= -3.402823466e38f && value <= 3.402823466e38f)) return ORPHEUS_ERR_INVALID_ARG;')
                elif any(s["kind"] == "bool" for _, s in slots):
                    definitions.append('        if (value != 0 && value != 1) return ORPHEUS_ERR_INVALID_ARG;')
                for i, _ in slots:
                    definitions.extend([f'        g_parameter_value_{i} = value;', f'        g_parameter_ready_{i} = true;'])
                definitions.append('    }')
            definitions.extend([f'    return {symbol}_publish_selected(node, run, output_port, delivery->buffer);', '}'])
            edges = [e for e in plan.call_graph.get(nid, []) if e["node"] in symbols]
            if edges:
                definitions.append(f'static OrpheusChainLink {symbol}_links[] = {{')
                for edge in edges:
                    definitions.append(
                        f'    {{&{symbols[edge["node"]]}, {edge["every"]}u, {edge["phase"]}u, 0, '
                        f'{edge.get("output_port", 0)}u, {edge.get("input_port", 0)}u}},'
                    )
                definitions.append('};')
                resets.extend(
                    f'    {symbol}_links[{i}].calls = 0;' for i in range(len(edges))
                )
            period = int((periods or {}).get(nid, cfg.get("period", 0) or cfg.get("divisor", 1)))
            phase = int((phases or {}).get(nid, cfg.get("phase", 0))) \
                if plan.flow_mode == "task_sequence" else period - 1
            definitions.extend([
                f'static OrpheusChainNode {symbol} = {{',
                f'    .fault = &g_faults[{sorted(plan.execution_order).index(nid)}], .fault_reporting = true,',
                f'    .invoke = {symbol}_invoke, .publish = {symbol}_publish,',
                f'    .publish_outlet = {symbol}_publish_outlet,',
                f'    .children = {symbol + "_links" if edges else "NULL"},',
                f'    .child_count = {len(edges)}, .period = {period}, .phase = {phase}',
                '};',
            ])
            if nid in plan.entry_nodes and not (scope == "global" and cfg.get("released_entry")):
                calls.extend([
                    f'    if (orpheus_chain_due(&{symbol}, &chain_run)) {{',
                    f'        rc = orpheus_chain_enter(&{symbol}, &chain_run);',
                    '        if (rc != ORPHEUS_OK && !chain_result) chain_result=rc;',
                    '    }',
                ])
        return definitions, calls, resets

    def _generate_minimal_main_c(self, plan: ExecutionPlan, path: Path) -> None:
        """最小集成示例：用户可删除此文件，在自己的 main/中断中调用同一组入口。"""
        lines = [
            '#include <stdio.h>',
            '#include <stdlib.h>',
            '#include "orpheus_graph.h"',
            '',
            '/* 最小宿主示例。实际产品可删除本文件，在自己的 main/音频中断中调用图入口。 */',
        ]
        for nid, port in self._host_audio_ports(plan):
            is_input = port["access"] == "write"
            if is_input and port["connected"]:
                continue
            sym = self._sanitized_node_id(nid)
            cfg = plan.node_configs[nid]
            frames, channels = port["frames"], port["channels"]
            entries = [
                f'orpheus_graph_process_task_{self._sanitized_node_id(task["id"])}'
                for task in plan.tasks if nid in task["nodes"]
            ]
            lines.extend([
                f'/* TODO: {"宿主输入" if is_input else "宿主输出"} {nid}：'
                f'{channels}ch × {frames}帧，交错f32。',
                f' * {"实际采集/排列PCM后，在组件真正被触发前提交" if is_input else "实际触发结束后读取有效块，并交付设备"}：',
                f' * 端口 {port["port"]}：orpheus_audio_{"submit" if is_input else "read"}'
                f'("{self._c_escape(nid)}", "{self._c_escape(port["port"])}", pcm, '
                f'ORPHEUS_AUDIO_{sym}_{self._sanitized_node_id(port["port"])}_SAMPLES);',
                f' * 所属Task入口：{", ".join(entries)}。',
                ' * 按组件实际触发节拍适配；缓冲提交不启动Task，不能填零冒充设备数据。',
                ' * 本示例不实现设备IO；请在宿主边界完成适配，不在组件process中阻塞。',
                ' */',
            ])
        lines.extend([
            'int main(int argc, char** argv) {',
            '    const int blocks = argc > 1 ? atoi(argv[1]) : 1000;',
            '    int rc = orpheus_graph_init(ORPHEUS_GRAPH_SAMPLE_RATE, ORPHEUS_GRAPH_BLOCK_SIZE);',
            '    if (rc != ORPHEUS_OK) return 1;',
            '    for (int i = 0; i < blocks; ++i) {',
            '        rc = orpheus_graph_process(ORPHEUS_GRAPH_TICK);',
            '        if (rc != ORPHEUS_OK) {',
            '            const OrpheusGraphError* error = orpheus_graph_last_error();',
            '            fprintf(stderr, "图处理失败：%s / %s / %s，错误码 %d\\n",',
            '                error->operation, error->node, error->component, rc);',
            '            break;',
            '        }',
            '    }',
            '    orpheus_graph_teardown();',
            '    return rc == ORPHEUS_OK ? 0 : 1;',
            '}',
        ])
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    def _generate_host_cli_c(
        self, plan: ExecutionPlan, link_nodes: list[dict[str, Any]], path: Path
    ) -> None:
        """PC 验证宿主：保留 BULK/message/Task/stdio-link 等完整命令行能力。"""
        if getattr(plan, "task_release_routes", []) or getattr(plan, "task_release_targets", []):
            path.write_text(
                '#include <stdio.h>\n'
                'int main(void) {\n'
                '    fputs("Task release routes require a platform adapter; see orpheus_task_release.h.\\n", stderr);\n'
                '    return 1;\n'
                '}\n', encoding="utf-8", newline="\n",
            )
            return
        lines = [
            '#include <stdio.h>',
            '#include <stdlib.h>',
            '#include <string.h>',
            '#include <errno.h>',
            '#include "orpheus_graph.h"',
            '#include "orpheus_bridge_generated.h"',
            '#include "orpheus_control.h"',
            '#include "orpheus_id_map.h"',
            '#ifdef _WIN32',
            '#include <windows.h>',
            '#else',
            '#include <pthread.h>',
            '#endif',
        ]
        if link_nodes:
            for declaration in link_nodes:
                lines.append(f'#include "orpheus_link_{self._uart_link_sym(declaration)}.h"')
            lines.extend([
                '#include <time.h>',
                '#ifdef _WIN32',
                '#include <io.h>',
                '#include <fcntl.h>',
                '#endif',
                '',
                '/* stdin/stdout 链路仅用于 PC 验证；设备侧由 adapter 的 send/feed 接硬件。 */',
                '#ifdef _WIN32',
                'static DWORD WINAPI orpheus_link_stdio_reader(LPVOID arg) {',
                '#else',
                'static void* orpheus_link_stdio_reader(void* arg) {',
                '#endif',
                '    (void)arg;',
                '    for (;;) {',
                '        int c = getchar();',
                '        if (c == EOF) break;',
                '        uint8_t byte = (uint8_t)c;',
                f'        orpheus_link_{self._uart_link_sym(link_nodes[0])}_feed(&byte, 1);',
                '    }',
                '#ifdef _WIN32',
                '    return 0;',
                '#else',
                '    return NULL;',
                '#endif',
                '}',
            ])
        lines.append('')
        self._emit_file_clock_main(lines, plan, link_nodes)
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    def _emit_file_clock_main(self, lines: list[str], plan: ExecutionPlan,
                              link_nodes: list[dict[str, Any]]) -> None:
        """文件时钟缺省宿主 main()：块循环 + 控制 CLI（--write-bulk/--msg 等）。"""
        # 静态调度主步长：宿主按 tick 推进（旧 plan 回退 plan.block_size）
        tick = self._schedule_tick(plan)
        plan_tasks = getattr(plan, "tasks", [])
        lines.extend(r'''
static const OrpheusIdEntry* orpheus_cli_bulk(uint32_t id, const char* node, const char* key) {
    size_t count = 0;
    const OrpheusIdEntry* entries = orpheus_id_map(&count);
    for (size_t k = 0; k < count; ++k) {
        const OrpheusIdEntry* entry = &entries[k];
        if (node ? (strcmp(entry->node, node) || strcmp(entry->key, key)) : entry->id != id)
            continue;
        if (entry->form == ORPHEUS_FORM_BULK && entry->count > 0 &&
            (entry->type == ORPHEUS_VALUE_INT || entry->type == ORPHEUS_VALUE_FLOAT))
            return entry;
    }
    return NULL;
}

static int orpheus_cli_write_bulk(const OrpheusIdEntry* entry, const char* text,
                                  int available, char** values, int* consumed) {
    char* end = NULL;
    errno = 0;
    long long n = strtoll(text, &end, 10);
    if (!entry || errno || end == text || *end || n <= 0 ||
        n > available || (unsigned long long)n > entry->count ||
        (unsigned long long)n > SIZE_MAX / sizeof(uint32_t)) return -1;
    uint32_t* words = (uint32_t*)malloc((size_t)n * sizeof(uint32_t));
    if (!words) return -1;
    for (size_t k = 0; k < (size_t)n; ++k) {
        errno = 0;
        if (entry->type == ORPHEUS_VALUE_INT) {
            long long value = strtoll(values[k], &end, 10);
            if (errno || end == values[k] || *end || value < INT32_MIN || value > INT32_MAX) {
                free(words); return -1;
            }
            int32_t integer = (int32_t)value;
            memcpy(&words[k], &integer, sizeof(integer));
        } else {
            float value = strtof(values[k], &end);
            if (errno || end == values[k] || *end) { free(words); return -1; }
            memcpy(&words[k], &value, sizeof(value));
        }
    }
    int rc = orpheus_control_write_bulk_id(entry->id, words, (size_t)n);
    free(words);
    *consumed = (int)n;
    return rc;
}

static int orpheus_cli_read_bulk(const OrpheusIdEntry* entry, int by_id) {
    if (!entry || entry->count > SIZE_MAX / sizeof(uint32_t)) return -1;
    uint32_t* words = (uint32_t*)malloc((size_t)entry->count * sizeof(uint32_t));
    if (!words) return -1;
    int rc = orpheus_control_get_bulk_id(entry->id, words, entry->count);
    if (rc == ORPHEUS_OK) {
        if (by_id) printf("BULKVALUE 0x%08X", entry->id);
        else printf("BULKVALUE %s %s", entry->node, entry->key);
        for (size_t k = 0; k < entry->count; ++k) {
            if (entry->type == ORPHEUS_VALUE_INT) {
                int32_t value; memcpy(&value, &words[k], sizeof(value));
                printf(" %ld", (long)value);
            } else {
                float value; memcpy(&value, &words[k], sizeof(value));
                printf(" %g", value);
            }
        }
        printf("\n");
    }
    free(words);
    return rc;
}
'''.strip().splitlines())
        # hex 工具（--msg 二进制消息 CLI）
        lines.append('static const char* orpheus_hex_digits = "0123456789abcdef";')
        lines.append('static int orpheus_from_hex(const char* hx, uint8_t* out, size_t out_cap, size_t* out_len) {')
        lines.append('    size_t n = strlen(hx);')
        lines.append('    *out_len = 0;')
        lines.append('    if (n % 2 != 0 || n / 2 > out_cap) return -1;')
        lines.append('    for (size_t i = 0; i < n; i += 2) {')
        lines.append('        int hi = -1, lo = -1;')
        lines.append('        char c1 = hx[i], c2 = hx[i + 1];')
        lines.append('        if (c1 >= \'0\' && c1 <= \'9\') hi = c1 - \'0\';')
        lines.append('        else if (c1 >= \'a\' && c1 <= \'f\') hi = c1 - \'a\' + 10;')
        lines.append('        else if (c1 >= \'A\' && c1 <= \'F\') hi = c1 - \'A\' + 10;')
        lines.append('        if (c2 >= \'0\' && c2 <= \'9\') lo = c2 - \'0\';')
        lines.append('        else if (c2 >= \'a\' && c2 <= \'f\') lo = c2 - \'a\' + 10;')
        lines.append('        else if (c2 >= \'A\' && c2 <= \'F\') lo = c2 - \'A\' + 10;')
        lines.append('        if (hi < 0 || lo < 0) return -1;')
        lines.append('        out[(*out_len)++] = (uint8_t)((hi << 4) | lo);')
        lines.append('    }')
        lines.append('    return 0;')
        lines.append('}')
        lines.append('')
        lines.append('#ifdef _WIN32')
        lines.append('static uint32_t g_bridge_blocks=UINT32_MAX;')
        lines.append('static volatile LONG g_bridge_stop;')
        lines.append('static void orpheus_cli_request_stop(void* context) { (void)context; InterlockedExchange(&g_bridge_stop, 1); }')
        lines.append('static DWORD WINAPI orpheus_bridge_process_worker(LPVOID arg) {')
        lines.append('    (void)arg;')
        lines.append('    int failed=0; uint32_t processed=0;')
        lines.append('    while (InterlockedCompareExchange(&g_bridge_stop, 0, 0) == 0 && !orpheus_generated_quiesced() && processed++<g_bridge_blocks) {')
        lines.append(f'        if (orpheus_generated_process({tick}) != ORPHEUS_OK) failed=1;')
        lines.append('    }')
        lines.append('    orpheus_generated_bridge_mark_complete();')
        lines.append('    return failed;')
        lines.append('}')
        lines.append('#else')
        lines.append('static uint32_t g_bridge_blocks=UINT32_MAX;')
        lines.append('static pthread_mutex_t g_bridge_stop_mutex = PTHREAD_MUTEX_INITIALIZER;')
        lines.append('static int g_bridge_stop;')
        lines.append('static void orpheus_cli_request_stop(void* context) {')
        lines.append('    (void)context; pthread_mutex_lock(&g_bridge_stop_mutex); g_bridge_stop = 1; pthread_mutex_unlock(&g_bridge_stop_mutex);')
        lines.append('}')
        lines.append('static int orpheus_cli_should_stop(void) {')
        lines.append('    int value; pthread_mutex_lock(&g_bridge_stop_mutex); value = g_bridge_stop; pthread_mutex_unlock(&g_bridge_stop_mutex); return value;')
        lines.append('}')
        lines.append('static void* orpheus_bridge_process_worker(void* arg) {')
        lines.append('    (void)arg;')
        lines.append('    int failed=0; uint32_t processed=0;')
        lines.append('    while (!orpheus_cli_should_stop() && !orpheus_generated_quiesced() && processed++<g_bridge_blocks) {')
        lines.append(f'        if (orpheus_generated_process({tick}) != ORPHEUS_OK) failed=1;')
        lines.append('    }')
        lines.append('    orpheus_generated_bridge_mark_complete();')
        lines.append('    return failed ? (void*)1 : NULL;')
        lines.append('}')
        lines.append('#endif')
        lines.append('')
        lines.append('/* 测试/部署用 echo hook：请求 payload 原样返回（CUSTOM 消息路径验证）。 */')
        lines.append('static int orpheus_echo_hook(void* ctx, uint32_t id, uint32_t event,')
        lines.append('                            const OrpheusBlob* req, OrpheusBlob* resp) {')
        lines.append('    (void)ctx; (void)id; (void)event;')
        lines.append('    if (resp == NULL) return ORPHEUS_HOOK_HANDLED;')
        lines.append('    if (req != NULL && req->len > 0) { memcpy((void*)resp->data, req->data, req->len); resp->len = req->len; }')
        lines.append('    else resp->len = 0;')
        lines.append('    return ORPHEUS_HOOK_HANDLED;')
        lines.append('}')
        lines.append('')
        lines.append('// Main stub: argv[1] = number of blocks to process (default 1000)')
        lines.append('int main(int argc, char** argv) {')
        lines.append("    int start_i = (argc > 1 && argv[1][0] != '-') ? 2 : 1;")
        lines.append('    int blocks = start_i == 2 ? atoi(argv[1]) : 1000;')
        lines.append(f'    int rc = orpheus_generated_init({plan.sample_rate}, {plan.block_size});')
        lines.append('    if (rc != ORPHEUS_OK) {')
        lines.append('        fprintf(stderr, "init failed: %d\\n", rc);')
        lines.append('        for(int i=start_i;i<argc;i++) if(strcmp(argv[i], "--bridge-stdio")==0) {')
        lines.append('            orpheus_generated_bridge_init_diagnostics();')
        lines.append('            return orpheus_generated_bridge_serve_stdio();')
        lines.append('        }')
        lines.append('        return 1;')
        lines.append('    }')
        lines.append('    /* 可选控制参数（双 bank / BULK 读写，部署与验证用）：')
        lines.append('       --write-bulk <node> <key> <n> <v0>... | --write-bulk-id <id> <n> <v0>...')
        lines.append('       --run <blocks>（控制模式下处理 N 块触发块边界提交）')
        lines.append('       --read-bulk <node> <key> | --read-bulk-id <id> */')
        lines.append('    int control_mode = 0;')
        lines.append('    int run_blocks = 0;')
        lines.append('    const char* rb_node = NULL;')
        lines.append('    const char* rb_key = NULL;')
        lines.append('    int rb_by_id = 0;')
        lines.append('    uint32_t rb_id = 0;')
        lines.append('    const char* msg_list[16];')
        lines.append('    int msg_count = 0;')
        lines.append('    const char* task_ids[256];')
        lines.append('    int task_blocks[256];')
        lines.append('    int task_count = 0;')
        lines.append('    int bridge_stdio = 0;')
        if link_nodes:
            lines.append('    int link_stdio = 0;')
        lines.append('    for (int i = start_i; i < argc; ++i) {')
        lines.append('        if (strcmp(argv[i], "--write-bulk") == 0) {')
        lines.append('            if (i + 3 >= argc) { fprintf(stderr, "ERR WRITEBULK 参数不足\\n"); rc = -1; goto teardown; }')
        lines.append('            const char* node = argv[i + 1];')
        lines.append('            const char* key = argv[i + 2];')
        lines.append('            int consumed = 0;')
        lines.append('            int r = orpheus_cli_write_bulk(orpheus_cli_bulk(0, node, key),')
        lines.append('                argv[i + 3], argc - i - 4, argv + i + 4, &consumed);')
        lines.append('            printf("%s WRITEBULK %s %s\\n", r == 0 ? "OK" : "ERR", node, key);')
        lines.append('            if (r != ORPHEUS_OK) { rc = r; goto teardown; }')
        lines.append('            i += 3 + consumed;')
        lines.append('            control_mode = 1;')
        lines.append('        } else if (strcmp(argv[i], "--write-bulk-id") == 0) {')
        lines.append('            if (i + 2 >= argc) { fprintf(stderr, "ERR WRITEBULK 参数不足\\n"); rc = -1; goto teardown; }')
        lines.append('            uint32_t id = (uint32_t)strtoul(argv[i + 1], NULL, 0);')
        lines.append('            int consumed = 0;')
        lines.append('            int r = orpheus_cli_write_bulk(orpheus_cli_bulk(id, NULL, NULL),')
        lines.append('                argv[i + 2], argc - i - 3, argv + i + 3, &consumed);')
        lines.append('            printf("%s WRITEBULK 0x%08X\\n", r == 0 ? "OK" : "ERR", id);')
        lines.append('            if (r != ORPHEUS_OK) { rc = r; goto teardown; }')
        lines.append('            i += 2 + consumed;')
        lines.append('            control_mode = 1;')
        lines.append('        } else if (strcmp(argv[i], "--run") == 0 && i + 1 < argc) {')
        lines.append('            run_blocks = atoi(argv[++i]);')
        lines.append('        } else if (strcmp(argv[i], "--task") == 0 && i + 2 < argc && task_count < 256) {')
        lines.append('            task_ids[task_count] = argv[++i];')
        lines.append('            task_blocks[task_count++] = atoi(argv[++i]);')
        lines.append('            control_mode = 1;')
        lines.append('        } else if (strcmp(argv[i], "--read-bulk") == 0 && i + 2 < argc) {')
        lines.append('            rb_node = argv[i + 1];')
        lines.append('            rb_key = argv[i + 2];')
        lines.append('            i += 2;')
        lines.append('            control_mode = 1;')
        lines.append('        } else if (strcmp(argv[i], "--read-bulk-id") == 0 && i + 1 < argc) {')
        lines.append('            rb_id = (uint32_t)strtoul(argv[i + 1], NULL, 0);')
        lines.append('            rb_by_id = 1;')
        lines.append('            i += 1;')
        lines.append('            control_mode = 1;')
        lines.append('        } else if (strcmp(argv[i], "--msg") == 0 && i + 1 < argc && msg_count < 16) {')
        lines.append('            msg_list[msg_count++] = argv[++i];')
        lines.append('            control_mode = 1;')
        if link_nodes:
            lines.append('        } else if (strcmp(argv[i], "--link-stdio") == 0) {')
            lines.append('            link_stdio = 1;')
        lines.append('        } else if (strcmp(argv[i], "--bridge-stdio") == 0) {')
        lines.append('            bridge_stdio = 1;')
        lines.append('        } else if (strcmp(argv[i], "--bridge-batch") == 0) {')
        lines.append('            g_bridge_blocks = blocks > 0 ? (uint32_t)blocks : 0;')
        lines.append('        } else if (strcmp(argv[i], "--echo-hook") == 0 && i + 1 < argc) {')
        lines.append('            uint32_t id = (uint32_t)strtoul(argv[++i], NULL, 0);')
        lines.append('            if (orpheus_control_register_hook(id, orpheus_echo_hook, NULL) != 0) {')
        lines.append('                printf("ERR ECHO-HOOK 0x%08X\\n", id);')
        lines.append('                return 1;')
        lines.append('            }')
        lines.append('            control_mode = 1;')
        lines.append('        }')
        lines.append('    }')
        lines.append('    if (bridge_stdio) {')
        lines.append('        orpheus_generated_bridge_set_stop_handler(orpheus_cli_request_stop, NULL);')
        lines.append('#ifdef _WIN32')
        lines.append('        g_bridge_stop = 0;')
        lines.append('        HANDLE process_thread = CreateThread(NULL, 0, orpheus_bridge_process_worker, NULL, 0, NULL);')
        lines.append('        if (process_thread == NULL) {')
        lines.append('            orpheus_generated_teardown();')
        lines.append('            return 1;')
        lines.append('        }')
        lines.append('        int bridge_rc = orpheus_generated_bridge_serve_stdio();')
        lines.append('        orpheus_cli_request_stop(NULL);')
        lines.append('        WaitForSingleObject(process_thread, INFINITE);')
        lines.append('        DWORD process_rc = 1; GetExitCodeThread(process_thread, &process_rc); CloseHandle(process_thread);')
        lines.append('#else')
        lines.append('        g_bridge_stop = 0;')
        lines.append('        pthread_t process_thread;')
        lines.append('        if (pthread_create(&process_thread, NULL, orpheus_bridge_process_worker, NULL) != 0) {')
        lines.append('            orpheus_generated_teardown();')
        lines.append('            return 1;')
        lines.append('        }')
        lines.append('        int bridge_rc = orpheus_generated_bridge_serve_stdio();')
        lines.append('        orpheus_cli_request_stop(NULL);')
        lines.append('        void* process_result = NULL; pthread_join(process_thread, &process_result);')
        lines.append('        int process_rc = process_result != NULL;')
        lines.append('#endif')
        lines.append('        orpheus_generated_teardown();')
        lines.append('        return bridge_rc == ORPHEUS_OK && process_rc == 0 ? 0 : 1;')
        lines.append('    }')
        if link_nodes:
            lines.append('    if (link_stdio) {')
            lines.append('#ifdef _WIN32')
            lines.append('        _setmode(_fileno(stdin), _O_BINARY);')
            lines.append('        _setmode(_fileno(stdout), _O_BINARY);')
            lines.append('#endif')
            lines.append('#ifdef _WIN32')
            lines.append('        HANDLE link_thread = CreateThread(NULL, 0, orpheus_link_stdio_reader, NULL, 0, NULL);')
            lines.append('        if (link_thread == NULL) return 1;')
            lines.append('        CloseHandle(link_thread);')
            lines.append('#else')
            lines.append('        pthread_t link_thread;')
            lines.append('        if (pthread_create(&link_thread, NULL, orpheus_link_stdio_reader, NULL) != 0) return 1;')
            lines.append('        pthread_detach(link_thread);')
            lines.append('#endif')
            lines.append('        struct timespec link_ts;')
            lines.append('        while (!orpheus_generated_bridge_should_stop()) {')
            lines.append(f'            if (orpheus_generated_process({tick}) != ORPHEUS_OK) return 1;')
            lines.append('            /* 冒烟 harness 用真实时间驱动探针泵（全速跑块时不会洪泛链路）；')
            lines.append('               嵌入式用户把 poll 换成自己的系统 tick（如 HAL_GetTick()）。 */')
            lines.append('            timespec_get(&link_ts, TIME_UTC);')
            lines.append('            uint32_t now_ms = (uint32_t)(link_ts.tv_sec * 1000u + link_ts.tv_nsec / 1000000u);')
            for d in link_nodes:
                lines.append(f'            orpheus_link_{self._uart_link_sym(d)}_poll(now_ms);')
            lines.append('        }')
            lines.append('        goto teardown;')
            lines.append('    }')
        if plan_tasks:
            lines.append('    if (task_count > 0) {')
            lines.append('        for (int t = 0; t < task_count; ++t) {')
            for index, task in enumerate(plan_tasks):
                task_id = task["id"]
                task_sym = self._sanitized_node_id(task_id)
                prefix = 'if' if index == 0 else 'else if'
                lines.append(f'            {prefix} (strcmp(task_ids[t], "{task_id}") == 0) {{')
                lines.append('                for (int k = 0; k < task_blocks[t]; ++k) {')
                lines.append(f'                    if (orpheus_generated_process_task_{task_sym}(0) != ORPHEUS_OK) return 1;')
                lines.append('                }')
                lines.append('            }')
            lines.append('            else { fprintf(stderr, "unknown task: %s\\n", task_ids[t]); return 1; }')
            lines.append('        }')
            lines.append('        goto teardown;')
            lines.append('    }')
        lines.append('    if (control_mode) {')
        lines.append('        for (int i = 0; i < run_blocks; ++i) {')
        lines.append(f'            if (orpheus_generated_process({tick}) != ORPHEUS_OK) return 1;')
        lines.append('        }')
        lines.append('        for (int m = 0; m < msg_count; ++m) {')
        lines.append('            uint8_t in[sizeof(OrpheusMessageHeader) + ORPHEUS_MSG_MAX_PAYLOAD_WORDS * 4u]; size_t in_len = 0;')
        lines.append('            uint8_t out[sizeof(in)]; size_t out_len = 0;')
        lines.append('            if (orpheus_from_hex(msg_list[m], in, sizeof(in), &in_len) != 0) {')
        lines.append('                printf("ERR MSG hex\\n");')
        lines.append('                continue;')
        lines.append('            }')
        lines.append('            if (orpheus_control_message(in, in_len, out, sizeof(out), &out_len) != 0) {')
        lines.append('                printf("ERR MSG dispatch\\n");')
        lines.append('                continue;')
        lines.append('            }')
        lines.append('            if (out_len == 0) { printf("MSGNONE\\n"); continue; }')
        lines.append('            printf("MSGRSP ");')
        lines.append('            for (size_t k = 0; k < out_len; ++k) {')
        lines.append('                printf("%c%c", orpheus_hex_digits[out[k] >> 4], orpheus_hex_digits[out[k] & 0xF]);')
        lines.append('            }')
        lines.append('            printf("\\n");')
        lines.append('        }')
        lines.append('        /* 读回：解析时仅记录，处理完再读（块边界提交后才是新值） */')
        lines.append('        if (rb_node) {')
        lines.append('            rc = orpheus_cli_read_bulk(orpheus_cli_bulk(0, rb_node, rb_key), 0);')
        lines.append('            if (rc != ORPHEUS_OK) { printf("ERR GETBULK %s %s\\n", rb_node, rb_key); goto teardown; }')
        lines.append('        } else if (rb_by_id) {')
        lines.append('            rc = orpheus_cli_read_bulk(orpheus_cli_bulk(rb_id, NULL, NULL), 1);')
        lines.append('            if (rc != ORPHEUS_OK) { printf("ERR GETBULK 0x%08X\\n", rb_id); goto teardown; }')
        lines.append('        }')
        lines.append('        goto teardown;')
        lines.append('    }')
        lines.append('    for (int i = 0; i < blocks; ++i) {')
        lines.append(f'        rc = orpheus_generated_process({tick});')
        lines.append('        if (rc != ORPHEUS_OK) return 1;')
        lines.append('    }')
        lines.append('teardown:')
        lines.append('    // Teardown: destroy instances so sinks flush output (e.g. wav_out).')
        lines.append('    orpheus_generated_teardown();')
        lines.append('    return rc == ORPHEUS_OK ? 0 : 1;')
        lines.append('}')

    def _generate_generated_source_release(self, plan: ExecutionPlan, path: Path) -> None:
        """为原生合成源导出整块推进；普通图和组件行为不变。"""
        import struct

        supported = {"orpheus.builtin.sweep_gen", "orpheus.builtin.constant_source"}
        roots = {}
        for route in getattr(plan, "task_release_routes", []):
            config = plan.node_configs[route["source_node"]]
            if config["component"] in supported:
                roots[route["source_task"]] = (config, route)
        if not roots:
            path.unlink(missing_ok=True)
            return
        lines = [
            '#ifndef ORPHEUS_GENERATED_SOURCE_RELEASE_H',
            '#define ORPHEUS_GENERATED_SOURCE_RELEASE_H',
            '#include "orpheus_task_release_host.h"', '',
            'typedef struct OrpheusGeneratedSourceReleaseState {',
            '    OrpheusReleaseClock clock;',
            '    bool failed;',
            '} OrpheusGeneratedSourceReleaseState;',
            '/* 同一图中的源只能由同一个宿主串行推进；重启时先重置图，再重置状态。 */',
            'static inline void orpheus_generated_source_release_reset(OrpheusGeneratedSourceReleaseState* state, uint64_t epoch) {',
            '    if (state) { orpheus_release_reset(&state->clock, epoch); state->failed = false; }',
            '}', '',
        ]
        for task, (config, route) in roots.items():
            sym = self._sanitized_node_id(task)
            frames = int(route["source_frames"])
            endpoint = self._c_escape(task)
            lines.extend([
                f'static inline int orpheus_graph_process_task_{sym}_source_next(',
                '    OrpheusGeneratedSourceReleaseState* state, OrpheusReleaseNotify notify, void* context, uint32_t* accepted) {',
                '    if (!accepted) return ORPHEUS_ERR_INVALID_ARG;',
                '    *accepted = 0u;',
                '    if (!state || !notify || state->failed) return ORPHEUS_ERR_INVALID_ARG;',
                '    size_t route_count;',
                '    const OrpheusTaskReleaseRoute* routes = orpheus_task_release_routes(&route_count);',
                f'    int rc = orpheus_release_check(&state->clock, routes, route_count, "{endpoint}", {frames}u);',
                '    if (rc != ORPHEUS_OK) return rc;',
            ])
            if config["component"] == "orpheus.builtin.sweep_gen":
                # C 组件把 duration_s 存为 float；用同样的精度向下收齐，不启动不足一拍的尾部。
                duration = struct.unpack("=f", struct.pack("=f", float(config["params"]["duration_s"])))[0]
                limit = int(duration * int(route["sample_rate"]))
                lines.extend([
                    f'    const uint64_t full_frames = UINT64_C({limit // frames * frames});',
                    '    if (state->clock.next_frame >= full_frames) return ORPHEUS_OK;',
                ])
            lines.extend([
                f'    rc = orpheus_graph_process_task_{sym}({frames}u);',
                '    if (rc != ORPHEUS_OK) { state->failed = true; return rc; }',
                f'    rc = orpheus_release_accept(&state->clock, routes, route_count, "{endpoint}", {frames}u, notify, context);',
                '    if (rc != ORPHEUS_OK) { state->failed = true; return rc; }',
                '    *accepted = 1u;',
                '    return ORPHEUS_OK;', '}', '',
            ])
        lines.append('#endif /* ORPHEUS_GENERATED_SOURCE_RELEASE_H */')
        path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")

    def _generate_platform_io(self, plan: ExecutionPlan, path: Path) -> None:
        """通过公开宿主端口适配硬件，不依赖组件 State 布局。"""
        in_nodes = [
            nid for nid in plan.execution_order
            if plan.node_configs[nid]["component"] == "orpheus.builtin.embed_in"
        ]
        out_nodes = [
            nid for nid in plan.execution_order
            if plan.node_configs[nid]["component"] == "orpheus.builtin.embed_out"
        ]
        release_roots = {
            route["source_node"]: route for route in getattr(plan, "task_release_routes", [])
            if route["source_node"] in in_nodes
        }
        lines = [
            '/* platform_io.c —— 嵌入 I/O 适配模板（自动生成，可按实际硬件修改）。',
            ' * 用户只需实现三个函数：',
            ' *   orpheus_platform_io_init()      ：一次性初始化（配置 DMA/编解码器）；',
            ' *   orpheus_platform_io_pre_block(task) ：通过 orpheus_audio_submit 提交真实采集块；',
            ' *   orpheus_platform_io_post_block(task)：通过 orpheus_audio_read 读取完整输出并交给 DAC。',
            ' * task 为本次推进的 Task ID；NULL 表示全图入口。所有错误须返回，不可忽略。',
            ' * 默认不供数、不消费；未提交输入时组件明确报欠载，不用静音冒充硬件数据。',
            ' * 重新生成工程会覆盖本文件，请另存副本或生成后手工合并。',
            ' */',
            '#include <string.h>',
            '#include "orpheus_graph.h"',
        ]
        lines.append('')
        lines.append('int orpheus_platform_io_init(void) {')
        lines.append('    /* USER CODE BEGIN */')
        lines.append('    /* 配置 DMA/编解码器；不能与 Task 并发读写宿主端口。 */')
        lines.append('    /* USER CODE END */')
        lines.append('    return ORPHEUS_OK;')
        lines.append('}')
        lines.append('')
        for phase, nodes, port, operation in (
            ("pre", in_nodes, "out", "submit"), ("post", out_nodes, "in", "read")
        ):
            lines.append(f'int orpheus_platform_io_{phase}_block(const char* task) {{')
            lines.append('    (void)task;')
            for nid in nodes:
                if operation == "submit" and nid in release_roots:
                    lines.append(f'    /* {self._c_escape(nid)} 由专用回调提交，不要在 pre_block 中重复提交。 */')
                    continue
                task_ids = [task["id"] for task in plan.tasks if nid in task["execution_order"]]
                condition = " || ".join(
                    f'!strcmp(task, "{self._c_escape(task_id)}")' for task_id in task_ids
                )
                lines.append(f'    if (!task || {condition or "0"}) {{')
                macro = f'ORPHEUS_AUDIO_{self._sanitized_node_id(nid)}_{port}_SAMPLES'
                lines.append('        /* USER CODE BEGIN */')
                lines.append(f'        /* {self._c_escape(nid)}：交错f32，共 {macro} 个样本。')
                if operation == "submit":
                    lines.append('         * const float* samples = dma_rx_complete_block();')
                else:
                    lines.append(f'         * static float samples[{macro}];')
                lines.append(
                    f'         * int rc = orpheus_audio_{operation}("{self._c_escape(nid)}", '
                    f'"{port}", samples, {macro});'
                )
                lines.append('         * if (rc != ORPHEUS_OK) return rc;')
                if operation == "read":
                    lines.append('         * rc = dma_write_complete_block(samples);')
                    lines.append('         * if (rc != ORPHEUS_OK) return rc;')
                lines.append('         */')
                lines.append('        /* USER CODE END */')
                lines.append('    }')
            lines.append('    return ORPHEUS_OK;')
            lines.append('}')
            lines.append('')
        if release_roots:
            lines.extend(['#include "orpheus_platform_io.h"', ''])
            header = [
                '#ifndef ORPHEUS_PLATFORM_IO_H', '#define ORPHEUS_PLATFORM_IO_H',
                '#include "orpheus_task_release_host.h"', '#include "orpheus_task_release.h"', '',
                'typedef struct OrpheusEmbedReleaseState {',
                '    OrpheusReleaseClock clock;',
                '    bool failed;',
                '} OrpheusEmbedReleaseState;',
                '/* 宿主串行调用；重建输入边界时先重置图，再初始化状态与新 epoch。 */',
                'static inline void orpheus_embed_release_reset(OrpheusEmbedReleaseState* state, uint64_t epoch) {',
                '    if (state) { orpheus_release_reset(&state->clock, epoch); state->failed = false; }',
                '}', '',
            ]
            for nid, route in release_roots.items():
                task_id, frames = route["source_task"], int(route["source_frames"])
                task_sym = self._sanitized_node_id(task_id)
                macro = f'ORPHEUS_AUDIO_{self._sanitized_node_id(nid)}_out_SAMPLES'
                signature = [
                    f'int orpheus_graph_process_task_{task_sym}_embed(',
                    '    OrpheusEmbedReleaseState* state, const float* samples, uint32_t sample_count,',
                    '    OrpheusReleaseNotify notify, void* context)',
                ]
                header.extend(signature[:-1] + [signature[-1] + ';', ''])
                lines.extend(signature[:-1] + [signature[-1] + ' {',
                    '    if (!state || !samples || !notify || state->failed ||',
                    f'        sample_count != {macro} || state->clock.next_beat == UINT64_MAX ||',
                    f'        state->clock.next_frame > UINT64_MAX - {frames}u) return ORPHEUS_ERR_INVALID_ARG;',
                    f'    int rc = orpheus_audio_submit("{self._c_escape(nid)}", "out", samples, sample_count);',
                    '    if (rc != ORPHEUS_OK) return rc;',
                    f'    rc = orpheus_graph_process_task_{task_sym}({frames}u);',
                    '    if (rc != ORPHEUS_OK) { state->failed = true; return rc; }',
                    '    size_t route_count;',
                    '    const OrpheusTaskReleaseRoute* routes = orpheus_task_release_routes(&route_count);',
                    f'    rc = orpheus_release_accept(&state->clock, routes, route_count, "{self._c_escape(task_id)}",',
                    f'        {frames}u, notify, context);',
                    '    if (rc != ORPHEUS_OK) state->failed = true;',
                    '    return rc;',
                    '}', '',
                ])
            header.append('#endif /* ORPHEUS_PLATFORM_IO_H */')
            (path.parent.parent / "include" / "orpheus_platform_io.h").write_text(
                "\n".join(header) + "\n", encoding="utf-8", newline="\n"
            )
        with open(path, "w", encoding="utf-8") as f:
            f.write("\n".join(lines))

    def _generate_sport_adapter(
        self, plan: ExecutionPlan, header_path: Path, source_path: Path
    ) -> None:
        """生成 SPORT DMA block -> 图 Task 的静态边界适配。"""
        bindings = getattr(plan, "sport_bindings", [])
        release_tasks = {route["source_task"] for route in getattr(plan, "task_release_routes", [])
                         if plan.node_configs[route["source_node"]]["component"] == "orpheus.builtin.sport_tdm_in"}
        by_task: dict[str, list[dict[str, Any]]] = {}
        for binding in bindings:
            by_task.setdefault(binding["task"], []).append(binding)

        header = [
            '#ifndef ORPHEUS_SPORT_H',
            '#define ORPHEUS_SPORT_H',
            '#include "orpheus_graph.h"',
            '',
        ]
        source = [
            '#include "orpheus_sport.h"',
            '',
            'static float orpheus_decode_q31(int32_t value) {',
            '    return (float)value * (1.0f / 2147483648.0f);',
            '}',
            'static float orpheus_decode_s24_right(int32_t value) {',
            '    int32_t sample = value & 0x00FFFFFF;',
            '    if ((sample & 0x00800000) != 0) sample |= (int32_t)0xFF000000;',
            '    return (float)sample * (1.0f / 8388608.0f);',
            '}',
            'static float orpheus_decode_s24_left(int32_t value) {',
            '    uint32_t raw = (uint32_t)value;',
            '    uint32_t sample = raw >> 8;',
            '    if ((raw & 0x80000000u) != 0) sample |= 0xFF000000u;',
            '    return (float)(int32_t)sample * (1.0f / 8388608.0f);',
            '}',
            'static int32_t orpheus_encode_q31(float value) {',
            '    if (value >= 1.0f) return INT32_MAX;',
            '    if (value <= -1.0f) return INT32_MIN;',
            '    return (int32_t)(value * 2147483648.0f);',
            '}',
            'static int32_t orpheus_encode_s24_right(float value) {',
            '    if (value >= 1.0f) return 0x007FFFFF;',
            '    if (value <= -1.0f) return (int32_t)0xFF800000;',
            '    return (int32_t)(value * 8388608.0f);',
            '}',
            'static int32_t orpheus_encode_s24_left(float value) {',
            '    if (value >= 1.0f) return (int32_t)0x7FFFFF00u;',
            '    if (value <= -1.0f) return (int32_t)0x80000000u;',
            '    uint32_t sample = (uint32_t)(int32_t)(value * 8388608.0f);',
            '    return (int32_t)(sample << 8);',
            '}',
            '',
        ]
        if release_tasks:
            header.extend([
                '#include "orpheus_task_release_host.h"', '#include "orpheus_task_release.h"', '',
                'typedef struct OrpheusSportReleaseState {',
                '    OrpheusReleaseClock clock;',
                '    uint64_t last_sequence;',
                '    bool seen, failed;',
                '} OrpheusSportReleaseState;',
                '/* 串行 DMA 回调；新 epoch 先重置图，再显式重置调用方状态。 */',
                'static inline void orpheus_sport_release_reset(OrpheusSportReleaseState* state, uint64_t epoch) {',
                '    if (state) {',
                '        orpheus_release_reset(&state->clock, epoch);',
                '        state->last_sequence = 0u; state->seen = false; state->failed = false;',
                '    }',
                '}', '',
            ])
        for binding in bindings:
            node_sym = self._sanitized_node_id(binding["node"])
            if binding["direction"] == "input":
                source.append(f'extern float g_sport_in_{node_sym}[];')
            else:
                source.append(f'extern float g_sport_out_{node_sym}[];')
        source.append('')

        type_for = lambda fmt: 'float' if fmt == 'f32' else 'int32_t'
        for task_id, task_bindings in by_task.items():
            task = next(task for task in plan.tasks if task["id"] == task_id)
            task_sym = self._sanitized_node_id(task_id)
            routed = task_id in release_tasks
            resources: list[tuple[str, str, str, int]] = []
            seen: set[str] = set()
            for binding in task_bindings:
                for stream in binding["streams"]:
                    resource = stream["resource"]
                    if resource in seen:
                        continue
                    seen.add(resource)
                    resources.append((resource, binding["direction"], stream["format"], int(stream["slot_count"])))

            struct_name = f'OrpheusSportIo_{task_sym}'
            header.append(f'typedef struct {struct_name} {{')
            for resource, direction, fmt, _ in resources:
                qualifier = 'const ' if direction == 'input' else ''
                field = self._sanitized_node_id(resource)
                header.append(f'    {qualifier}{type_for(fmt)}* {field};')
                if routed:
                    header.append(f'    uint32_t {field}_samples;')
            arguments = f'    const {struct_name}* io, const OrpheusExternalTriggerContext* trigger'
            if routed:
                arguments += ',\n    OrpheusSportReleaseState* state, OrpheusReleaseNotify notify, void* context'
            function = f'int orpheus_graph_process_task_{task_sym}_sport('
            header.extend([f'}} {struct_name};', function, arguments + ');', ''])

            source.extend([function, arguments + ') {'])
            source.append('    uint32_t frame;')
            source.append('    int result;')
            source.append(
                f'    if (io == NULL || trigger == NULL || trigger->frames != {int(task["block_size"])}u) '
                'return ORPHEUS_ERR_INVALID_ARG;'
            )
            if routed:
                block_size = int(task["block_size"])
                source.extend([
                    '    if (!state || !notify || state->failed || trigger->epoch != state->clock.epoch ||',
                    '        trigger->frame_index != state->clock.next_frame || state->clock.next_beat == UINT64_MAX ||',
                    f'        trigger->frame_index > UINT64_MAX - {block_size}u ||',
                    '        (state->seen && ((trigger->flags & ORPHEUS_TIMELINE_DISCONTINUITY) ||',
                    '         state->last_sequence == UINT64_MAX || trigger->sequence != state->last_sequence + 1u)))',
                    '        return ORPHEUS_ERR_INVALID_ARG;',
                ])
                for resource, _, _, slots in resources:
                    field = self._sanitized_node_id(resource)
                    source.append(f'    if (!io->{field} || io->{field}_samples != {block_size * slots}u) return ORPHEUS_ERR_INVALID_ARG;')
            fail = 'if (result != ORPHEUS_OK) { state->failed = true; return result; }' if routed else 'if (result != ORPHEUS_OK) return result;'
            for binding in task_bindings:
                node_sym = self._sanitized_node_id(binding["node"])
                channels = int(plan.node_configs[binding["node"]]["params"]["channels"])
                if binding["direction"] == "input":
                    source.append('    for (frame = 0; frame < trigger->frames; ++frame) {')
                    for stream in binding["streams"]:
                        field = self._sanitized_node_id(stream["resource"])
                        for slot, channel in zip(stream["slots"], stream["channels"]):
                            raw = f'io->{field}[frame * {int(stream["slot_count"])}u + {int(slot)}u]'
                            if stream["format"] == "f32":
                                expr = raw
                            elif stream["format"] == "s24_right_in_s32":
                                expr = f'orpheus_decode_s24_right({raw})'
                            elif stream["format"] == "s24_left_in_s32":
                                expr = f'orpheus_decode_s24_left({raw})'
                            else:
                                expr = f'orpheus_decode_q31({raw})'
                            source.append(
                                f'        g_sport_in_{node_sym}[frame * {channels}u + {int(channel)}u] = {expr};'
                            )
                    source.append('    }')
                    # 经宿主音频绑定提交完整块并置 ready；不再直接读写组件私有 State
                    source.append(
                        f'    result = orpheus_audio_submit("{binding["node"]}", "out", '
                        f'g_sport_in_{node_sym}, trigger->frames * {channels}u);'
                    )
                    source.append('    ' + fail)
            source.append(
                f'    result = orpheus_generated_process_task_{task_sym}_at(trigger->frames, trigger);'
            )
            source.append('    ' + fail)
            for binding in task_bindings:
                if binding["direction"] != "output":
                    continue
                node_sym = self._sanitized_node_id(binding["node"])
                channels = int(plan.node_configs[binding["node"]]["params"]["channels"])
                source.append(
                    f'    result = orpheus_audio_read("{binding["node"]}", "in", '
                    f'g_sport_out_{node_sym}, trigger->frames * {channels}u);'
                )
                source.append('    ' + fail)
                source.append('    for (frame = 0; frame < trigger->frames; ++frame) {')
                for stream in binding["streams"]:
                    field = self._sanitized_node_id(stream["resource"])
                    for slot, channel in zip(stream["slots"], stream["channels"]):
                        value = f'g_sport_out_{node_sym}[frame * {channels}u + {int(channel)}u]'
                        if stream["format"] == "f32":
                            expr = value
                        elif stream["format"] == "s24_right_in_s32":
                            expr = f'orpheus_encode_s24_right({value})'
                        elif stream["format"] == "s24_left_in_s32":
                            expr = f'orpheus_encode_s24_left({value})'
                        else:
                            expr = f'orpheus_encode_q31({value})'
                        source.append(
                            f'        io->{field}[frame * {int(stream["slot_count"])}u + {int(slot)}u] = {expr};'
                        )
                source.append('    }')
            if routed:
                source.extend([
                    '    state->seen = true;',
                    '    state->last_sequence = trigger->sequence;',
                    '    size_t route_count;',
                    '    const OrpheusTaskReleaseRoute* routes = orpheus_task_release_routes(&route_count);',
                    f'    result = orpheus_release_accept(&state->clock, routes, route_count, "{self._c_escape(task_id)}",',
                    '        trigger->frames, notify, context);',
                    '    ' + fail,
                ])
            source.append('    return ORPHEUS_OK;')
            source.append('}')
            source.append('')

        header.append('#endif /* ORPHEUS_SPORT_H */')
        header_path.write_text("\n".join(header) + "\n", encoding="utf-8")
        source_path.write_text("\n".join(source).rstrip() + "\n", encoding="utf-8")

    # 组件 id → 缺省代码生成模板（manifest codegen_template 字段优先于此回退）
    _DECL_TEMPLATE_BY_COMPONENT = {
        "orpheus.builtin.platform_hook": "platform_hooks",
        "orpheus.builtin.uart_link": "uart_link",
    }

    def _decl_template(self, decl: dict[str, Any]) -> str | None:
        """declaration 节点的代码生成模板：manifest codegen_template 优先，组件 id 回退。"""
        info = self.registry.get(decl["component"])
        tmpl = (info.manifest.get("codegen_template") if info else None)
        if tmpl:
            return str(tmpl)
        return self._DECL_TEMPLATE_BY_COMPONENT.get(decl["component"])

    def _generate_declarations(self, plan: ExecutionPlan, src_dir: Path, include_dir: Path) -> None:
        """声明式平台节点（execution.none）代码生成：按模板分发。"""
        templates = {self._decl_template(d) for d in plan.declarations}
        if "platform_hooks" in templates:
            self._generate_platform_hooks(
                plan, src_dir / "platform_hooks.c", include_dir / "orpheus_platform_hooks.h"
            )

    def _generate_platform_hooks(self, plan: ExecutionPlan, src_path: Path, hdr_path: Path) -> None:
        """声明式平台节点（platform_hook）→ init/read/write 钩子（USER CODE 填充）。

        生成：
        - include/orpheus_platform_hooks.h：每个钩子的函数声明（orpheus_platform_<name>_*）；
        - src/platform_hooks.c：空实现 + USER CODE BEGIN/END 段，用户按硬件填充。
        """
        hooks = [
            d for d in plan.declarations
            if d["component"] == "orpheus.builtin.platform_hook"
        ]
        if not hooks:
            return

        def sym(d: dict[str, Any]) -> str:
            name = str(d["params"].get("hook_name") or d["id"])
            return self._sanitized_node_id(name)

        hdr = [
            '#ifndef ORPHEUS_PLATFORM_HOOKS_H',
            '#define ORPHEUS_PLATFORM_HOOKS_H',
            '#include <stdint.h>',
            '#ifdef __cplusplus',
            'extern "C" {',
            '#endif',
            '',
        ]
        src = [
            '/* platform_hooks.c —— 平台资源钩子（自动生成，USER CODE 段可按硬件填充）。',
            ' * 供用户程序引用：include "orpheus_platform_hooks.h"，在 USER CODE 段实现各钩子',
            ' * （如 amixer 控件、通信收发、传感器读取）。重新生成会覆盖本文件，请另存副本。 */',
            '#include "orpheus_platform_hooks.h"',
            '',
        ]
        for d in hooks:
            s = sym(d)
            iface = str(d["params"].get("interface") or "generic")
            note = str(d["params"].get("note") or "")
            hdr.append(f'/* 节点 {d["id"]} · interface={iface}{" · " + note if note else ""} */')
            hdr.append(f'void orpheus_platform_{s}_init(void);')
            hdr.append(f'int orpheus_platform_{s}_read(float* value);')
            hdr.append(f'int orpheus_platform_{s}_write(float value);')
            hdr.append('')
            src.append(f'/* 节点 {d["id"]} · interface={iface}{" · " + note if note else ""} */')
            src.append(f'void orpheus_platform_{s}_init(void) {{')
            src.append('    /* USER CODE BEGIN init */')
            src.append('    /* 例（amixer）：snd_mixer_open / snd_mixer_selem_id_set_name */')
            src.append('    /* USER CODE END init */')
            src.append('}')
            src.append(f'int orpheus_platform_{s}_read(float* value) {{')
            src.append('    /* USER CODE BEGIN read */')
            src.append('    *value = 0.0f;')
            src.append('    /* USER CODE END read */')
            src.append('    return 0;')
            src.append('}')
            src.append(f'int orpheus_platform_{s}_write(float value) {{')
            src.append('    /* USER CODE BEGIN write */')
            src.append('    (void)value;')
            src.append('    /* USER CODE END write */')
            src.append('    return 0;')
            src.append('}')
            src.append('')
        hdr += [
            '#ifdef __cplusplus',
            '}',
            '#endif',
            '',
            '#endif /* ORPHEUS_PLATFORM_HOOKS_H */',
            '',
        ]
        hdr_path.write_text("\n".join(hdr), encoding="utf-8")
        src_path.write_text("\n".join(src), encoding="utf-8")

    def uart_bridges(self, plan: ExecutionPlan) -> list[dict[str, Any]]:
        """统一 Bridge 声明中的 uart+olink；兼容读取旧 plan.declarations。"""
        bridges = [
            bridge for bridge in getattr(plan, "bridges", [])
            if bridge.get("enabled", True)
            and bridge.get("transport") == "uart"
            and bridge.get("codec") == "olink"
        ]
        legacy = [d for d in plan.declarations if self._decl_template(d) == "uart_link"]
        return [*bridges, *legacy]

    def _uart_link_sym(self, decl: dict[str, Any]) -> str:
        name = str(decl["params"].get("link_name") or decl["id"])
        return self._sanitized_node_id(name)

    def _generate_uart_link(self, plan: ExecutionPlan, src_dir: Path, include_dir: Path) -> None:
        """UART Bridge → OLINK Endpoint（feed/poll + init/send 平台 Adapter 骨架）。"""
        nodes = self.uart_bridges(plan)
        if not nodes:
            return
        # 自包含：OLINK 成帧层随工程复制
        abi_src = self.project_root / "orpheus_abi"
        shutil.copy2(abi_src / "include" / "orpheus_olink.h", include_dir / "orpheus_olink.h")
        shutil.copy2(abi_src / "src" / "olink.c", src_dir / "olink.c")
        probes = [e for e in plan.id_map if e["kind"] == "PROBE"]
        value_type = {"float": "ORPHEUS_VALUE_FLOAT", "int": "ORPHEUS_VALUE_INT",
                      "bool": "ORPHEUS_VALUE_BOOL", "string": "ORPHEUS_VALUE_STRING"}
        for d in nodes:
            s = self._uart_link_sym(d)
            params = d["params"]
            baud = int(float(params.get("baud", 921600) or 921600))
            duplex = str(params.get("duplex", "half"))
            interval = float(params.get("probe_interval_ms", 200.0) or 0.0) \
                if duplex == "full" else 0.0
            resource = str(params.get("resource") or params.get("link_name") or d["id"])
            note = str(params.get("note") or "")
            hdr = [
                f'#ifndef ORPHEUS_LINK_{s.upper()}_H',
                f'#define ORPHEUS_LINK_{s.upper()}_H',
                '#include <stdint.h>',
                '#ifdef __cplusplus',
                'extern "C" {',
                '#endif',
                '',
                f'/* UART Bridge {d["id"]} · resource={resource} · duplex={duplex} · 声明波特率 {baud}（实际由平台 Adapter 决定）'
                + (f' · {note}' if note else '') + ' */',
                f'#define ORPHEUS_LINK_{s.upper()}_RESOURCE "{self._c_escape(resource)}"',
                f'#define ORPHEUS_LINK_{s.upper()}_FULL_DUPLEX {1 if duplex == "full" else 0}',
                f'#define ORPHEUS_LINK_{s.upper()}_PROBE_INTERVAL_MS {interval:.1f}f',
                '',
                f'void orpheus_link_{s}_init(void);                      /* USER CODE：串口/DMA 初始化 */',
                f'int32_t orpheus_link_{s}_send(const uint8_t* data, uint32_t len);  /* USER CODE：发送实现 */',
                f'void orpheus_link_{s}_feed(const uint8_t* data, uint32_t len);     /* 你的 onRecv/UART 回调里调 */',
                f'void orpheus_link_{s}_poll(uint32_t now_ms);           /* 主循环周期调用（探针泵） */',
                '',
                '#ifdef __cplusplus',
                '}',
                '#endif',
                f'#endif /* ORPHEUS_LINK_{s.upper()}_H */',
                '',
            ]
            (include_dir / f"orpheus_link_{s}.h").write_text("\n".join(hdr), encoding="utf-8")

            c = [
                f'/* orpheus_link_{s}.c —— OLINK 串口链路段（自动生成；重新生成会覆盖）。',
                ' * 字节流 → COBS+CRC16 解码 → orpheus_control_message 分发 → RESPONSE 经用户 send 回发；',
                ' * 探针泵：内部构造读 CALL 本地分发，结果包 NOTIFICATION 上行。 */',
                f'#include "orpheus_link_{s}.h"',
                '#include "orpheus_olink.h"',
                '#include "orpheus_bridge_generated.h"',
                '#include "orpheus_control.h"',
                '#include <string.h>',
                '',
                'static OLinkDecoder g_dec;',
                'static uint8_t g_dec_inited;',
                'static uint8_t g_frame[OLINK_MSG_MAX];',
                'static uint8_t g_resp[OLINK_MSG_MAX];',
                'static uint32_t g_last_probe_ms;',
                '',
                '/* 探针表（kind=PROBE 的数据点） */',
                'typedef struct { uint32_t id; uint32_t type; uint32_t count; } OrpheusLinkProbe;',
                'static const OrpheusLinkProbe g_probes[] = {',
            ]
            for e in probes:
                c.append(f'    {{ 0x{e["id"]:08X}U, {value_type.get(e["type"], "ORPHEUS_VALUE_FLOAT")}, {e["count"]}u }},  /* {e["node"]}.{e["key"]} */')
            if not probes:
                c.append('    { 0U, 0U, 0U },')
            c += [
                '};',
                '',
                f'void orpheus_link_{s}_feed(const uint8_t* data, uint32_t len) {{',
                '    if (!g_dec_inited) { olink_decoder_init(&g_dec); g_dec_inited = 1; g_last_probe_ms = 0; }',
                '    for (uint32_t i = 0; i < len; ++i) {',
                '        uint16_t n = olink_decode_byte(&g_dec, data[i], g_frame, sizeof(g_frame));',
                '        if (n == 0) continue;',
                '        size_t out_len = 0;',
                '        if (orpheus_generated_bridge_process(g_frame, n, g_resp, sizeof(g_resp), &out_len) == 0 && out_len > 0) {',
                '            uint8_t wire[OLINK_FRAME_MAX];',
                '            uint16_t m = olink_encode(g_resp, (uint16_t)out_len, wire, sizeof(wire));',
                f'            if (m > 0) orpheus_link_{s}_send(wire, m);',
                '        }',
                '    }',
                '}',
                '',
                '/* 对单个探针：本地构造读 CALL → 包 NOTIFICATION 帧上行 */',
                'static void link_emit_probe(const OrpheusLinkProbe* p, uint8_t* wire, uint16_t wire_cap) {',
                '    OrpheusMessageHeader call;',
                '    call.route_id = p->id;',
                '    call.bits = ORPHEUS_MSG_MAKE(ORPHEUS_MSG_CALL, 0, 0, 0);',
                '    size_t out_len = 0;',
                '    if (orpheus_generated_bridge_process((const uint8_t*)&call, sizeof(call), g_resp, sizeof(g_resp), &out_len) != 0) return;',
                '    if (out_len < sizeof(OrpheusMessageHeader)) return;',
                '    const OrpheusMessageHeader* rh = (const OrpheusMessageHeader*)g_resp;',
                '    if (ORPHEUS_MSG_TYPE(rh) != ORPHEUS_MSG_RESPONSE) return;',
                '    uint32_t words = ORPHEUS_MSG_PAYLOAD_WORDS(rh);',
                '    /* 帧 = 通知头 || payload，整体一次 OLINK 编码后上行 */',
                '    OrpheusMessageHeader note;',
                '    note.route_id = p->id;',
                '    note.bits = ORPHEUS_MSG_MAKE(ORPHEUS_MSG_NOTIFICATION, 0, 0, words);',
                '    uint8_t frame[OLINK_MSG_MAX];',
                '    memcpy(frame, &note, sizeof(note));',
                '    memcpy(frame + sizeof(note), g_resp + sizeof(OrpheusMessageHeader), words * 4);',
                '    uint16_t m = olink_encode(frame, (uint16_t)(sizeof(note) + words * 4), wire, wire_cap);',
                f'    if (m > 0) orpheus_link_{s}_send(wire, m);',
                '}',
                '',
                f'void orpheus_link_{s}_poll(uint32_t now_ms) {{',
                f'    if (ORPHEUS_LINK_{s.upper()}_PROBE_INTERVAL_MS <= 0.0f) return;',
                '    if (!g_dec_inited) { olink_decoder_init(&g_dec); g_dec_inited = 1; g_last_probe_ms = now_ms; }',
                f'    if ((float)(now_ms - g_last_probe_ms) < ORPHEUS_LINK_{s.upper()}_PROBE_INTERVAL_MS) return;',
                '    g_last_probe_ms = now_ms;',
                '    uint8_t wire[OLINK_FRAME_MAX];',
                '    for (uint32_t i = 0; i < sizeof(g_probes) / sizeof(g_probes[0]); ++i) {',
                '        if (g_probes[i].id != 0U) link_emit_probe(&g_probes[i], wire, sizeof(wire));',
                '    }',
                '}',
                '',
            ]
            (src_dir / f"orpheus_link_{s}.c").write_text("\n".join(c), encoding="utf-8")

            hooks = [
                f'/* orpheus_link_hooks_{s}.c —— 串口链路 USER CODE（自动生成；重新生成会覆盖，请另存副本）。',
                ' * 你要实现的只有两处：init（串口/DMA 初始化）与 send（把字节发出去）。',
                ' * 收到字节在你自己的接收路径调 orpheus_link_feed，主循环调 orpheus_link_poll。 */',
                f'#include "orpheus_link_{s}.h"',
                '#ifdef ORPHEUS_LINK_STDIO',
                '#include <stdio.h>',
                '#endif',
                '',
                f'void orpheus_link_{s}_init(void) {{',
                '    /* USER CODE BEGIN init */',
                '    /* 例：USART1 初始化 + RX 中断/DMA 使能（声明波特率见头文件注释） */',
                '    /* USER CODE END init */',
                '}',
                '',
                f'int32_t orpheus_link_{s}_send(const uint8_t* data, uint32_t len) {{',
                '    /* USER CODE BEGIN send */',
                '#ifdef ORPHEUS_LINK_STDIO',
                '    /* PC 冒烟：stdout 即链路（二进制模式由 main 设置） */',
                '    int32_t n = (int32_t)fwrite(data, 1, len, stdout);',
                '    fflush(stdout);',
                '    return n;',
                '#else',
                '    (void)data; (void)len;',
                '    /* TODO: 在此实现平台 UART 发送（阻塞写/DMA 入队均可），返回已发字节数 */',
                '    return 0;',
                '#endif',
                '    /* USER CODE END send */',
                '}',
                '',
            ]
            (src_dir / f"orpheus_link_hooks_{s}.c").write_text("\n".join(hooks), encoding="utf-8")

    def _generate_ids(
        self,
        plan: ExecutionPlan,
        include_dir: Path,
        src_dir: Path,
        output_dir: Path,
    ) -> None:
        """生成 32 位数据 ID 宏、ID map（类型/长度/偏移）与可读内存布局。

        产物：
        - include/orpheus_arena.h  模块嵌套结构体（子模块实例=一块连续内存）+ OrpheusArena；
        - include/orpheus_ids.h    ORPHEUS_<KIND>_<模块><参数> 宏 + CHAR_COUNT；
        - include/orpheus_id_map.h / src/orpheus_id_map.c  静态 ID map（offsetof/sizeof 精确偏移）；
        - memory_map.md            可读布局（对照 id_map.c 即可完全得知内存布局）。
        """
        modules = {m["path"]: m for m in plan.modules}
        ordered_paths = [m["path"] for m in plan.modules]
        state_nodes = {nid for nid in plan.execution_order if self._state_type(nid, plan)}

        # ---------------- include/orpheus_arena.h ----------------
        arena_lines = [
            '#ifndef ORPHEUS_ARENA_H',
            '#define ORPHEUS_ARENA_H',
            '#include "orpheus_abi.h"',
            '/* 模块内存布局：每个子模块实例 = 一块连续内存（嵌套结构体，布局由 C 编译器决定）。',
            ' * flatten 只决定执行拓扑；此处按模块递归嵌套，叶子状态按执行序排列。 */',
        ]
        for cid in sorted({plan.node_configs[n]["component"] for n in plan.execution_order}):
            for header_name in self._component_headers(cid):
                arena_lines.append(f'#include "{header_name}"')
        arena_lines.append('')
        for path in reversed(ordered_paths):
            if not path:
                continue
            mod = modules[path]
            arena_lines.append(f'typedef struct {{')
            for leaf in mod.get("leaves", []):
                st = self._state_type(leaf["node"], plan)
                if st:
                    arena_lines.append(
                        f'    {st} {self._arena_member_id(leaf["node"].split("__")[-1])};'
                    )
            for child in self._module_children(modules, path):
                arena_lines.append(
                    f'    {self._module_type_name(child)} {self._module_member(child)};'
                )
            arena_lines.append(f'}} {self._module_type_name(path)};')
            arena_lines.append('')
        root = modules.get("", {})
        arena_lines.append('typedef struct {')
        for leaf in root.get("leaves", []):
            st = self._state_type(leaf["node"], plan)
            if st:
                arena_lines.append(
                    f'    {st} {self._arena_member_id(leaf["node"].split("__")[-1])};'
                )
        for child in self._module_children(modules, ""):
            arena_lines.append(
                f'    {self._module_type_name(child)} {self._module_member(child)};'
            )
        arena_lines.append('} OrpheusArena;')
        arena_lines.append('')
        arena_lines.append('#endif /* ORPHEUS_ARENA_H */')
        (include_dir / "orpheus_arena.h").write_text(
            "\n".join(arena_lines) + "\n", encoding="utf-8"
        )

        # ---------------- include/orpheus_ids.h ----------------
        ids_lines = [
            '#ifndef ORPHEUS_IDS_H',
            '#define ORPHEUS_IDS_H',
            '#include <stddef.h>',
            '#include <stdint.h>',
            '#include "orpheus_abi.h"',
            '/* 数据 ID（32 位宏）：单 ID 寻址，方向只在接口（orpheus_data_read/write）。',
            ' * ID = kind<<28 | module_id<<16 | slot；kind 0x0..0xF：',
            ' * RTC/TUNE/PROBE/STATE/CUSTOM，其余 Reserved（见 OrpheusIdKind）。',
            ' * 形式（SCALAR/BULK/MODULE）是独立维度，由 ID map 与 CHAR_COUNT 描述。 */',
            '',
        ]
        for path in ordered_paths:
            if not path:
                continue
            mod = modules[path]
            ids_lines.append(
                f'#define ORPHEUS_MODULE_{self._camel(path)} '
                f'(ORPHEUS_ID_MAKE(ORPHEUS_ID_TUNE, {mod["id"]}, ORPHEUS_ID_SLOT_MODULE))'
            )
        ids_lines.append('')
        by_module = self._id_map_by_module(plan)
        for path in ordered_paths:
            mod = modules[path]
            for entry in by_module.get(mod["id"], []):
                kind = entry["kind"]
                name = self._point_macro_name(mod, {"id": entry["key"], "node": entry["node"]})
                ctype = self._ctype_of(entry["type"])
                count = entry["count"]
                ids_lines.append(
                    f'#define ORPHEUS_{kind}_{name} '
                    f'(ORPHEUS_ID_MAKE(ORPHEUS_ID_{kind}, {mod["id"]}, {entry["id"] & 0xFFFF}))'
                )
                if kind != "CUSTOM":  # 消息入口无内存尺寸
                    ids_lines.append(
                        f'#define ORPHEUS_CHAR_COUNT_{name} (sizeof({ctype}) * {count}U)'
                    )
        ids_lines.append('')
        ids_lines.append('#endif /* ORPHEUS_IDS_H */')
        (include_dir / "orpheus_ids.h").write_text(
            "\n".join(ids_lines) + "\n", encoding="utf-8"
        )

        # ---------------- include/orpheus_id_map.h / src/orpheus_id_map.c ----------------
        map_h = [
            '#ifndef ORPHEUS_ID_MAP_H',
            '#define ORPHEUS_ID_MAP_H',
            '#include <stddef.h>',
            '#include <stdint.h>',
            '#include "orpheus_abi.h"',
            '/* 数据 ID map：ID → 类型/长度/偏移。与 memory_map.md 对照即可完全得知内存布局：',
            ' *   arena 基址 + arena_offset = 叶子状态内存，字节数见 byte_size；',
            ' *   参数在叶子状态内的精确偏移由运行时注册表（register_slots）给出。 */',
            'typedef struct {',
            '    uint32_t id;',
            '    const char* name;       /* 中文显示名 */',
            '    uint32_t kind;          /* OrpheusIdKind */',
            '    uint32_t form;          /* OrpheusDataForm（标量/bulk/模块包，与用途正交） */',
            '    uint32_t double_bank;   /* BULK 双 bank 是否生效（工程 auto/on/off × 组件声明） */',
            '    uint32_t type;          /* OrpheusValueType */',
            '    uint32_t count;',
            '    size_t byte_size;       /* count × sizeof(type) */',
            '    uint32_t module_id;',
            '    uint32_t slot;',
            '    size_t module_offset;   /* 模块在 arena 中的偏移（offsetof） */',
            '    size_t arena_offset;    /* 叶子状态在 arena 中的完整偏移（offsetof） */',
            '    const char* node;       /* 叶子节点 id（模块包为 ""） */',
            '    const char* key;        /* 槽 key（模块包为 ""） */',
            '} OrpheusIdEntry;',
            'const OrpheusIdEntry* orpheus_id_map(size_t* out_count);',
            '#endif /* ORPHEUS_ID_MAP_H */',
        ]
        (include_dir / "orpheus_id_map.h").write_text(
            "\n".join(map_h) + "\n", encoding="utf-8"
        )

        map_c = [
            '#include "orpheus_id_map.h"',
            '#include "orpheus_ids.h"',
            '#include "orpheus_arena.h"',
            '',
            'static const OrpheusIdEntry g_id_map[] = {',
        ]
        for path in ordered_paths:
            if not path:
                continue
            mod = modules[path]
            chain = self._arena_member_chain(path)
            mod_type = self._module_type_name(path)
            map_c.append(
                f'    {{ ORPHEUS_MODULE_{self._camel(path)}, "{self._camel(path)}", '
                f'ORPHEUS_ID_TUNE, ORPHEUS_FORM_MODULE, 0, ORPHEUS_VALUE_BULK_REF, '
                f'1, sizeof({mod_type}), '
                f'{mod["id"]}, ORPHEUS_ID_SLOT_MODULE, offsetof(OrpheusArena, {chain}), '
                f'offsetof(OrpheusArena, {chain}), "", "" }},'
            )
        by_module = self._id_map_by_module(plan)
        for path in ordered_paths:
            mod = modules[path]
            for entry in by_module.get(mod["id"], []):
                nid = entry["node"]
                if self._state_type(nid, plan) is None:
                    continue
                kind = entry["kind"]
                if kind == "CUSTOM":
                    continue  # 消息入口无内存，不产生 map 偏移项
                name = self._point_macro_name(mod, {"id": entry["key"], "node": nid})
                ctype = self._ctype_of(entry["type"])
                vtype = self._value_type_of(entry["type"])
                count = entry["count"]
                chain = self._arena_member_chain(nid)
                segs = chain.split(".")
                mod_chain = ".".join(segs[:-1])
                mod_off = f'offsetof(OrpheusArena, {mod_chain})' if mod_chain else '0'
                arena_off = f'offsetof(OrpheusArena, {chain})'
                display = entry.get("name", entry["key"]).replace('"', '\\"')
                map_c.append(
                    f'    {{ ORPHEUS_{kind}_{name}, "{display}", ORPHEUS_ID_{kind}, '
                    f'ORPHEUS_FORM_{entry["form"]}, '
                    f'{"1" if entry.get("double_bank") else "0"}, {vtype}, {count}, '
                    f'sizeof({ctype}) * {count}U, '
                    f'{mod["id"]}, {entry["id"] & 0xFFFF}, {mod_off}, {arena_off}, '
                    f'"{nid}", "{entry["key"]}" }},'
                )
        map_c.append('};')
        map_c.append('')
        map_c.append('const OrpheusIdEntry* orpheus_id_map(size_t* out_count) {')
        map_c.append('    if (out_count) *out_count = sizeof(g_id_map) / sizeof(g_id_map[0]);')
        map_c.append('    return g_id_map;')
        map_c.append('}')
        (src_dir / "orpheus_id_map.c").write_text(
            "\n".join(map_c) + "\n", encoding="utf-8"
        )

        # ---------------- memory_map.md（可读布局） ----------------
        md_lines = [
            '# Orpheus 数据 ID 与内存布局（生成期静态视图）',
            '',
            f'- 采样率 {plan.sample_rate} Hz / 块长 {plan.block_size} 帧',
            '- 精确偏移见 `src/orpheus_id_map.c`（编译期 offsetof/sizeof）；运行时 `RESOLVE <id>` 给出注册表最终地址。',
            '- kind：RTC/TUNE/PROBE/STATE/CUSTOM（RTC 最高频，排第一），其余 Reserved；'
            '形式（SCALAR/BULK/MODULE）是独立维度。',
            '',
            '## 模块包（用途=TUNE，形式=MODULE，指向整块连续内存）',
            '',
        ]
        for path in ordered_paths:
            if not path:
                continue
            mod = modules[path]
            value = id_value("TUNE", mod["id"], ID_SLOT_MODULE)
            md_lines.append(
                f'- `ORPHEUS_MODULE_{self._camel(path)}` = 0x{value:08X}：'
                f'`{path}`（用途=TUNE，形式=模块包），`sizeof({self._module_type_name(path)})` 字节'
            )
        md_lines.append('')
        md_lines.append('## 数据点（ID 宏 / 类别 / 类型 × 个数 = 字节数）')
        md_lines.append('')
        for path in ordered_paths:
            mod = modules[path]
            md_lines.append(f'### 模块 `{path or "<顶层>"}` (id={mod["id"]})')
            md_lines.append('')
            for entry in by_module.get(mod["id"], []):
                kind = entry["kind"]
                name = self._point_macro_name(
                    mod, {"id": entry["key"], "node": entry["node"]}
                )
                ctype = self._ctype_of(entry["type"])
                count = entry["count"]
                display = entry.get("name", entry["key"])
                runtime = ' [运行期槽]' if entry.get("runtime") else ''
                value = entry["id"]
                if kind == "CUSTOM":
                    reply = "response" if entry.get("reply") else "notification"
                    md_lines.append(
                        f'- `ORPHEUS_{kind}_{name}` = 0x{value:08X}：{display}（消息入口，{reply}）'
                    )
                    continue
                form = entry["form"].lower()
                db = "，双缓冲" if entry.get("double_bank") else ""
                md_lines.append(
                    f'- `ORPHEUS_{kind}_{name}` = 0x{value:08X}：{display}{runtime}，'
                    f'形式={form}{db}，{ctype} × {count} = {self._bytes_of(ctype) * count} B'
                )
            md_lines.append('')
        (output_dir / "memory_map.md").write_text(
            "\n".join(md_lines), encoding="utf-8"
        )

    def _generate_control(self, plan: ExecutionPlan, include_dir: Path, src_dir: Path) -> None:
        """生成路径控制 API + BULK 双 bank（可选）。

        src/orpheus_control.c：
        - 影子数组（仅 plan.id_map 中 double_bank 生效的 BULK 槽；off 时为空，零额外内存）；
        - 槽表（init 时 register_slots 记录，write/get 按 node/key 寻址）；
        - orpheus_control_write_bulk/get_bulk（node/key 与按 ID 两套）；
        - orpheus_control_commit_bulk()：块边界把 pending 影子 memcpy 提交到 active。
        """
        db_entries = [e for e in plan.id_map if e.get("form") == "BULK" and e.get("double_bank")]
        bulk_entries = [e for e in plan.id_map if e.get("form") == "BULK"]
        max_slots = len(plan.id_map) + 16

        h = [
            '#ifndef ORPHEUS_CONTROL_H',
            '#define ORPHEUS_CONTROL_H',
            '#include "orpheus_abi.h"',
            '#include "orpheus_bridge_bulk.h"',
            '#include <stddef.h>',
            '#include <stdint.h>',
            '/* 生成路径控制 API：按 node/key 或 32 位数据 ID 读写 BULK 槽。',
            ' * BULK 双 bank（可选）：工程 double_bank=auto/on 且组件声明时，写影子、块边界提交；',
            ' * 未开启（double_bank=off）直写 active 即时生效（部署省内存）。',
            ' * 常规无毛刺调音惯例：mute → 更新系数 → unmute；双 bank 仅用于必须边跑边更的少数场景。 */',
            'void orpheus_control_set_reg_node(const char* node, void* state, const OrpheusComponentInterface* iface);',
            'void orpheus_control_slot_register(void* state, const OrpheusSlotInfo* info);',
            'void orpheus_control_reset(void);',
            'void orpheus_control_commit_bulk(void);',
            'void orpheus_control_commit_bulk_task(const char* task);',
            'void orpheus_control_commit_bulk_slot(const char* node, const char* key);',
            'int orpheus_control_bind_tune(const char* node, const char* key, uint32_t type, size_t count, size_t bytes, void* data);',
            'int orpheus_control_read_slice(const char* node, const char* key, void* out, size_t offset, size_t size);',
            'int orpheus_control_bulk_matches(const char* node, const char* key, uint32_t type, size_t count, size_t bytes);',
            'size_t orpheus_control_bulk_count(const char* node, const char* key);',
            'size_t orpheus_control_bulk_count_id(uint32_t id);',
            'int orpheus_control_write_bulk(const char* node, const char* key, const void* data, size_t count);',
            'int orpheus_control_write_bulk_id(uint32_t id, const void* data, size_t count);',
            'int orpheus_control_get_bulk(const char* node, const char* key, void* out, size_t count);',
            'int orpheus_control_get_bulk_id(uint32_t id, void* out, size_t count);',
            'int orpheus_control_validate_audio(const char* node);',
            'int orpheus_control_submit_audio(const char* node, const char* port, const float* data, size_t count);',
            'int orpheus_control_read_audio(const char* node, const char* port, float* data, size_t count);',
            'int orpheus_control_bridge_target(uint32_t id, OrpheusBridgeBulkTarget* target);',
            'int orpheus_control_register_hook(uint32_t id, OrpheusHookFn fn, void* ctx);',
            'int orpheus_control_message(const uint8_t* in, size_t in_len, uint8_t* out, size_t out_cap, size_t* out_len);',
            '/* 标量槽读写与探针枚举（宿主控制面用，如 win 宿主的 SET/GET/PROBE 协议）。',
            ' * 仅 DIRECT_WRITE 且非 restart_required 的同型数值槽允许直写，其余调用组件 set_parameter；',
            ' * PROBE/STATE 只读，set 返回 -1。字符串槽按 char 数组处理（容量=size×count）。 */',
            'int orpheus_control_set_value(const char* node, const char* key, OrpheusValue v);',
            'int orpheus_control_get_value(const char* node, const char* key, OrpheusValue* out);',
            'int orpheus_control_set_value_id(uint32_t id, OrpheusValue v);   /* RW <id>：按 ID 写标量 */',
            'int orpheus_control_validate_tuning_id(uint32_t id, uint32_t type, size_t count, int bulk, int conditional);',
            '/* In-process host preflight while registration lifetime is fixed. No parameter value reads/writes. */',
            'int orpheus_control_validate_scalar_tuning_set(const uint32_t* ids, size_t count);',
            'int orpheus_control_validate_hot_tuning_set(const uint32_t* ids, size_t count);',
            'int orpheus_control_validate_hot_tuning_values(uint32_t id, const void* values, size_t count);',
            'int orpheus_control_get_value_id(uint32_t id, OrpheusValue* out); /* RR <id>：按 ID 读标量 */',
            'size_t orpheus_control_probe_count(void);',
            'int orpheus_control_probe_get(size_t index, const char** node, const char** key, OrpheusValue* out);',
            '#endif /* ORPHEUS_CONTROL_H */',
        ]
        has_snapshots = any(cfg.get("snapshot_request") or cfg.get("snapshot_response")
                            for cfg in plan.node_configs.values())
        if has_snapshots:
            h.insert(-1, 'int orpheus_control_stage_snapshot(const char* src, const char* read_key, '
                         'const char* dst, const char* write_key, const char* ready_key, size_t count);')
        (include_dir / "orpheus_control.h").write_text("\n".join(h) + "\n", encoding="utf-8")

        def shadow_var(e: dict) -> str:
            return f'g_db_{self._sanitized_node_id(e["node"])}_{self._sanitized_node_id(e["key"])}'

        c = [
            '#include "orpheus_control.h"',
            '#include "orpheus_bridge_generated.h"',
            '#include <string.h>',
            '#include <math.h>',
            '',
            f'#define ORPHEUS_GEN_MAX_SLOTS {max_slots}u',
            '',
            '/* 双 bank 影子区（仅生效槽；double_bank=off 时为空，零额外内存） */',
        ]
        for e in db_entries:
            c.append(f'static {self._ctype_of(e["type"])} {shadow_var(e)}[{e["count"]}];')
        c.append('')
        c.append('/* 槽表：init 时 register_slots 记录，write/get 按 node/key 寻址 */')
        c.append('typedef struct {')
        c.append('    const char* node;')
        c.append('    const char* task;')
        c.append('    const char* key;')
        c.append('    uint32_t kind;')
        c.append('    uint32_t type;')
        c.append('    uint32_t count;')
        c.append('    uint32_t flags;')
        c.append('    uint32_t update_policy;')
        c.append('    int32_t min_i32, max_i32;')
        c.append('    float min_f32, max_f32;')
        c.append('    size_t size;')
        c.append('    size_t offset;')
        c.append('    void* state;')
        c.append('    const OrpheusComponentInterface* iface;')
        c.append('    char* data;')
        c.append('    void (*bind_tune)(void*, void*);')
        c.append('    void* shadow;   /* NULL = 未开启双 bank（直写 active） */')
        c.append('    uint32_t pending;')
        c.append('} OrpheusGenSlot;')
        c.append('')
        c.append('static OrpheusGenSlot g_gen_slots[ORPHEUS_GEN_MAX_SLOTS];')
        c.append('static size_t g_gen_slot_count = 0;')
        c.append('static const char* g_reg_node = NULL;')
        c.append('static const OrpheusComponentInterface* g_reg_iface = NULL;')
        c.append('')
        c.append('void orpheus_control_set_reg_node(const char* node, void* state, const OrpheusComponentInterface* iface) {')
        c.append('    g_reg_node = node;')
        c.append('    g_reg_iface = iface;')
        c.append('    (void)state;')
        c.append('}')
        c.append('')
        c.append('static void* orpheus_control_shadow_of(const char* node, const char* key) {')
        if not db_entries:
            c.append('    (void)node;')
            c.append('    (void)key;')
        for e in db_entries:
            c.append(f'    if (strcmp(node, "{e["node"]}") == 0 && strcmp(key, "{e["key"]}") == 0) return {shadow_var(e)};')
        c.append('    return NULL;')
        c.append('}')
        c.append('')
        c.append('void orpheus_control_slot_register(void* state, const OrpheusSlotInfo* info) {')
        c.append('    if (!info || !info->key || g_gen_slot_count >= ORPHEUS_GEN_MAX_SLOTS) return;')
        c.append('    OrpheusGenSlot* s = &g_gen_slots[g_gen_slot_count++];')
        c.append('    s->node = g_reg_node;')
        c.append('    s->task = NULL;')
        for node_id, cfg in plan.node_configs.items():
            c.append(
                f'    if (strcmp(g_reg_node, "{self._c_escape(node_id)}") == 0) '
                f's->task = "{self._c_escape(cfg.get("task", "default"))}";'
            )
        c.append('    s->key = info->key;')
        c.append('    s->kind = info->kind;')
        c.append('    s->type = info->type;')
        c.append('    s->count = info->count;')
        c.append('    s->flags = info->flags;')
        c.append('    s->update_policy = info->update_policy;')
        c.append('    s->min_i32 = info->min_i32;')
        c.append('    s->max_i32 = info->max_i32;')
        c.append('    s->min_f32 = info->min_f32;')
        c.append('    s->max_f32 = info->max_f32;')
        c.append('    s->iface = g_reg_iface;')
        c.append('    s->size = info->size;')
        c.append('    s->offset = info->offset;')
        c.append('    s->state = state;')
        c.append('    s->data = (char*)state + info->offset;')
        c.append('    s->bind_tune = (info->flags & ORPHEUS_SLOT_TUNE) ? info->bind_tune : NULL;')
        c.append('    s->shadow = orpheus_control_shadow_of(g_reg_node, info->key);')
        c.append('    if (s->shadow) memcpy(s->shadow, (const char*)state + info->offset, info->count * info->size);')
        c.append('    s->pending = 0;')
        c.append('}')
        c.append('')
        c.append('static OrpheusGenSlot* orpheus_control_find(const char* node, const char* key) {')
        c.append('    for (size_t i = 0; i < g_gen_slot_count; ++i) {')
        c.append('        OrpheusGenSlot* s = &g_gen_slots[i];')
        c.append('        if (s->state && s->node && s->key && strcmp(s->node, node) == 0 && strcmp(s->key, key) == 0) return s;')
        c.append('    }')
        c.append('    return NULL;')
        c.append('}')
        c.append('')
        c.extend([
            'typedef struct {',
            '    const char* node; const char* port; const char* slot; const char* status;',
            '    size_t count; int writable; int connected;',
            '} OrpheusHostPort;',
            'static const OrpheusHostPort g_audio_ports[] = {',
        ])
        audio_ports = self._host_audio_ports(plan)
        for nid, port in audio_ports:
            c.append(
                f'    {{"{self._c_escape(nid)}", "{self._c_escape(port["port"])}", '
                f'"{self._c_escape(port["slot"])}", "{self._c_escape(port["status"])}", '
                f'{port["channels"] * port["frames"]}u, '
                f'{int(port["access"] == "write")}, {int(port["connected"])}}},'
            )
        if not audio_ports:
            c.append('    {NULL, NULL, NULL, NULL, 0u, 0, 0},')
        c.extend([
            '};',
            f'static const size_t g_audio_port_count = {len(audio_ports)}u;',
            'static const OrpheusHostPort* orpheus_control_audio_port(const char* node, const char* port) {',
            '    if (!node || !port) return NULL;',
            '    for (size_t i = 0; i < g_audio_port_count; ++i)',
            '        if (strcmp(g_audio_ports[i].node, node) == 0 && strcmp(g_audio_ports[i].port, port) == 0)',
            '            return &g_audio_ports[i];',
            '    return NULL;',
            '}',
            'static int orpheus_control_host_writable(const char* node, const char* key) {',
            '    if (!node || !key) return 0;',
        ])
        for nid, cfg in plan.node_configs.items():
            for key, access in cfg.get("resource_access", {}).items():
                if access == "read":
                    c.append(f'    if (strcmp(node, "{self._c_escape(nid)}") == 0 && '
                             f'strcmp(key, "{self._c_escape(key)}") == 0) return 0;')
        c.extend([
            '    for (size_t i = 0; i < g_audio_port_count; ++i) {',
            '        const OrpheusHostPort* p = &g_audio_ports[i];',
            '        if (strcmp(p->node, node) == 0 && (strcmp(p->slot, key) == 0 || strcmp(p->status, key) == 0))',
            '            return p->writable && !p->connected;',
            '    }',
            '    return 1;',
            '}',
            'static int orpheus_control_resource_readable(const char* node, const char* key) {',
            '    if (!node || !key) return 0;',
        ])
        for nid, cfg in plan.node_configs.items():
            for key, access in cfg.get("resource_access", {}).items():
                if access == "write":
                    c.append(f'    if (strcmp(node, "{self._c_escape(nid)}") == 0 && '
                             f'strcmp(key, "{self._c_escape(key)}") == 0) return 0;')
        c.extend([
            '    return 1;',
            '}',
            'int orpheus_control_validate_audio(const char* node) {',
            '    if (!node) return ORPHEUS_ERR_INVALID_ARG;',
            '    for (size_t i = 0; i < g_audio_port_count; ++i) {',
            '        const OrpheusHostPort* p = &g_audio_ports[i];',
            '        if (strcmp(p->node, node) != 0) continue;',
            '        OrpheusGenSlot* data = orpheus_control_find(node, p->slot);',
            '        OrpheusGenSlot* flag = orpheus_control_find(node, p->status);',
            '        if (!data || !flag || data->kind != ORPHEUS_SLOT_BULK ||',
            '            data->type != ORPHEUS_VALUE_FLOAT || data->size != sizeof(float) || data->count != p->count ||',
            '            flag->type != ORPHEUS_VALUE_BOOL || flag->count != 1 || flag->size != sizeof(bool) ||',
            '            (p->writable && flag->kind != ORPHEUS_SLOT_SETTING)) return ORPHEUS_ERR_INVALID_ARG;',
            '        const OrpheusComponentDescriptor* desc = data->iface->get_descriptor();',
            '        if (!desc || data->offset > desc->state_size || flag->offset > desc->state_size ||',
            '            data->count * data->size > desc->state_size - data->offset ||',
            '            flag->size > desc->state_size - flag->offset) return ORPHEUS_ERR_INVALID_ARG;',
            '    }',
            '    return ORPHEUS_OK;',
            '}',
            'int orpheus_control_submit_audio(const char* node, const char* port, const float* data, size_t count) {',
            '    const OrpheusHostPort* p = orpheus_control_audio_port(node, port);',
            '    if (!p) return ORPHEUS_ERR_NOT_FOUND;',
            '    if (!p->writable || p->connected) return ORPHEUS_ERR_UNSUPPORTED;',
            '    if (!data || count != p->count) return ORPHEUS_ERR_INVALID_ARG;',
            '    OrpheusValue ready = {0};',
            '    int rc = orpheus_control_get_value(node, p->status, &ready);',
            '    if (rc != ORPHEUS_OK) return rc;',
            '    if (ready.type != ORPHEUS_VALUE_BOOL) return ORPHEUS_ERR_INVALID_ARG;',
            '    if (ready.value.b) return ORPHEUS_ERR_PROCESSING;',
            '    rc = orpheus_control_write_bulk(node, p->slot, data, count);',
            '    if (rc != ORPHEUS_OK) return rc;',
            '    ready.value.b = true;',
            '    return orpheus_control_set_value(node, p->status, ready);',
            '}',
            'int orpheus_control_read_audio(const char* node, const char* port, float* data, size_t count) {',
            '    const OrpheusHostPort* p = orpheus_control_audio_port(node, port);',
            '    if (!p) return ORPHEUS_ERR_NOT_FOUND;',
            '    if (p->writable) return ORPHEUS_ERR_UNSUPPORTED;',
            '    if (!data || count != p->count) return ORPHEUS_ERR_INVALID_ARG;',
            '    OrpheusValue valid = {0};',
            '    int rc = orpheus_control_get_value(node, p->status, &valid);',
            '    if (rc != ORPHEUS_OK) return rc;',
            '    if (valid.type != ORPHEUS_VALUE_BOOL) return ORPHEUS_ERR_INVALID_ARG;',
            '    if (!valid.value.b) return ORPHEUS_ERR_PROCESSING;',
            '    rc = orpheus_control_get_bulk(node, p->slot, data, count);',
            '    if (rc != ORPHEUS_OK) return rc;',
            '    OrpheusGenSlot* flag = orpheus_control_find(node, p->status);',
            '    const bool consumed = false;',
            '    memcpy((char*)flag->state + flag->offset, &consumed, sizeof(consumed));',
            '    return ORPHEUS_OK;',
            '}',
            '',
        ])
        c.extend([
            'int orpheus_control_bind_tune(const char* node, const char* key, uint32_t type, size_t count, size_t bytes, void* data) {',
            '    OrpheusGenSlot* s = orpheus_control_find(node, key);',
            '    if (!s || !s->bind_tune || s->shadow || !data || !s->iface || !s->iface->get_descriptor ||',
            '        !orpheus_control_bulk_matches(node, key, type, count, bytes)) return ORPHEUS_ERR_INVALID_ARG;',
            '    const OrpheusComponentDescriptor* d = s->iface->get_descriptor();',
            '    if (!d || s->offset > d->state_size || bytes > d->state_size - s->offset) return ORPHEUS_ERR_INVALID_ARG;',
            '    memcpy(data, s->data, bytes);',
            '    s->data = (char*)data;',
            '    s->bind_tune(s->state, data);',
            '    return ORPHEUS_OK;',
            '}',
            'int orpheus_control_read_slice(const char* node, const char* key, void* out, size_t offset, size_t size) {',
            '    if (!orpheus_control_resource_readable(node, key)) return ORPHEUS_ERR_UNSUPPORTED;',
            '    OrpheusGenSlot* s = orpheus_control_find(node, key);',
            '    if (!s || !s->state || !out || !s->size || s->count > SIZE_MAX / s->size ||',
            '        (s->kind != ORPHEUS_SLOT_BULK && s->kind != ORPHEUS_SLOT_PROBE) ||',
            '        offset > s->count * s->size || size > s->count * s->size - offset) return ORPHEUS_ERR_INVALID_ARG;',
            '    memcpy(out, s->data + offset, size);',
            '    return ORPHEUS_OK;',
            '}',
            'int orpheus_control_bulk_matches(const char* node, const char* key, uint32_t type, size_t count, size_t bytes) {',
            '    OrpheusGenSlot* s = orpheus_control_find(node, key);',
            '    return s && count && s->count == count && s->type == type &&',
            '           s->size == bytes / count && bytes % count == 0;',
            '}',
        ])
        c.append('size_t orpheus_control_bulk_count(const char* node, const char* key) {')
        c.append('    OrpheusGenSlot* s = orpheus_control_find(node, key);')
        c.append('    return s ? s->count : 0;')
        c.append('}')
        c.append('')
        c.append('int orpheus_control_write_bulk(const char* node, const char* key, const void* data, size_t count) {')
        c.append('    if (!orpheus_control_host_writable(node, key)) return ORPHEUS_ERR_UNSUPPORTED;')
        c.append('    for (size_t i = 0; i < g_audio_port_count; ++i) {')
        c.append('        const OrpheusHostPort* p = &g_audio_ports[i];')
        c.append('        if (strcmp(p->node, node) == 0 && strcmp(p->slot, key) == 0) {')
        c.append('            OrpheusValue ready = {0};')
        c.append('            int rc = orpheus_control_get_value(node, p->status, &ready);')
        c.append('            if (rc != ORPHEUS_OK) return rc;')
        c.append('            if (ready.value.b) return ORPHEUS_ERR_PROCESSING;')
        c.append('        }')
        c.append('    }')
        c.append('    OrpheusGenSlot* s = orpheus_control_find(node, key);')
        c.append('    if (!s || s->kind != ORPHEUS_SLOT_BULK) return -1;')
        c.append('    if (count > s->count) return -1;')
        c.append('    if (count > 0 && !data) return ORPHEUS_ERR_INVALID_ARG;')
        c.append('    if (s->type == ORPHEUS_VALUE_INT && (s->min_i32 != 0 || s->max_i32 != 0)) {')
        c.append('        if (s->size != sizeof(int32_t)) return ORPHEUS_ERR_INVALID_ARG;')
        c.append('        for (size_t i = 0; i < count; ++i) {')
        c.append('            int32_t value;')
        c.append('            memcpy(&value, (const uint8_t*)data + i * sizeof(value), sizeof(value));')
        c.append('            if (value < s->min_i32 || value > s->max_i32) return ORPHEUS_ERR_INVALID_ARG;')
        c.append('        }')
        c.append('    }')
        c.append('    size_t span = count * s->size;')
        c.append('    if (s->shadow) {')
        c.append('        memmove(s->shadow, data, span);')
        c.append('        s->pending = 1;')
        c.append('    } else {')
        c.append('        memmove(s->data, data, span);')
        c.append('    }')
        c.append('    return 0;')
        c.append('}')
        c.append('')
        c.append('int orpheus_control_get_bulk(const char* node, const char* key, void* out, size_t count) {')
        c.append('    if (!orpheus_control_resource_readable(node, key)) return ORPHEUS_ERR_UNSUPPORTED;')
        c.append('    OrpheusGenSlot* s = orpheus_control_find(node, key);')
        c.append('    if (!s || (s->kind != ORPHEUS_SLOT_BULK && s->kind != ORPHEUS_SLOT_PROBE) || !out) return -1;')
        c.append('    if (count > s->count) return -1;')
        c.append('    memcpy(out, s->data, count * s->size);')
        c.append('    return 0;')
        c.append('}')
        c.append('')
        if has_snapshots:
            c.extend([
                '/* 串行任务边界只接收完整快照。禁止覆盖尚未提交或消费的数据。 */',
                'int orpheus_control_stage_snapshot(const char* src, const char* read_key,',
                '    const char* dst, const char* write_key, const char* ready_key, size_t count) {',
                '    OrpheusGenSlot* target = orpheus_control_find(dst, write_key);',
                '    OrpheusGenSlot* source = orpheus_control_find(src, read_key);',
                '    if (!target || !target->shadow || target->kind != ORPHEUS_SLOT_BULK ||',
                '        target->type != ORPHEUS_VALUE_FLOAT || target->size != sizeof(float) ||',
                '        target->count != count || !orpheus_control_host_writable(dst, write_key) ||',
                '        !source || source->type != ORPHEUS_VALUE_FLOAT ||',
                '        source->size != sizeof(float) || source->count != count) return ORPHEUS_ERR_INVALID_ARG;',
                '    OrpheusValue ready;',
                '    if (target->pending || orpheus_control_get_value(dst, ready_key, &ready) ||',
                '        ready.type != ORPHEUS_VALUE_BOOL || ready.value.b) return ORPHEUS_ERR_PROCESSING;',
                '    int rc = orpheus_control_get_bulk(src, read_key, target->shadow, count);',
                '    if (rc) return rc;',
                '    ready.value.b = true;',
                '    rc = orpheus_control_set_value(dst, ready_key, ready);',
                '    if (!rc) target->pending = 1;',
                '    return rc;',
                '}',
                '',
            ])
        c.append('/* 块边界提交：把 pending 影子一次性 memcpy 到 active（单控制写者假设） */')
        c.append('void orpheus_control_commit_bulk(void) {')
        c.append('    for (size_t i = 0; i < g_gen_slot_count; ++i) {')
        c.append('        OrpheusGenSlot* s = &g_gen_slots[i];')
        c.append('        if (s->pending && s->shadow) {')
        c.append('            memcpy(s->data, s->shadow, s->count * s->size);')
        c.append('            s->pending = 0;')
        c.append('        }')
        c.append('    }')
        c.append('    orpheus_generated_bridge_boundary(NULL);')
        c.append('}')
        c.append('')
        c.append('void orpheus_control_commit_bulk_slot(const char* node, const char* key) {')
        c.append('    OrpheusGenSlot* s = orpheus_control_find(node, key);')
        c.append('    if (s && s->pending && s->shadow) {')
        c.append('        memcpy(s->data, s->shadow, s->count * s->size);')
        c.append('        s->pending = 0;')
        c.append('    }')
        c.append('}')
        c.append('')
        c.append('void orpheus_control_commit_bulk_task(const char* task) {')
        c.append('    for (size_t i = 0; i < g_gen_slot_count; ++i) {')
        c.append('        OrpheusGenSlot* s = &g_gen_slots[i];')
        c.append('        if (s->task && strcmp(s->task, task) == 0 && s->pending && s->shadow) {')
        c.append('            memcpy(s->data, s->shadow, s->count * s->size);')
        c.append('            s->pending = 0;')
        c.append('        }')
        c.append('    }')
        c.append('    orpheus_generated_bridge_boundary(task);')
        c.append('}')
        c.append('')
        c.append('static const struct { uint32_t id; const char* node; const char* key; } g_bulk_id_ref[] = {')
        if bulk_entries:
            for e in bulk_entries:
                c.append(f'    {{ 0x{e["id"]:08X}U, "{e["node"]}", "{e["key"]}" }},')
        else:
            c.append('    { 0U, "", "" },  /* 无 bulk 槽：哨兵（id 永不为 0） */')
        c.append('};')
        c.append('')
        c.append('size_t orpheus_control_bulk_count_id(uint32_t id) {')
        c.append('    for (size_t i = 0; i < sizeof(g_bulk_id_ref) / sizeof(g_bulk_id_ref[0]); ++i) {')
        c.append('        if (g_bulk_id_ref[i].id == id) return orpheus_control_bulk_count(g_bulk_id_ref[i].node, g_bulk_id_ref[i].key);')
        c.append('    }')
        c.append('    return 0;')
        c.append('}')
        c.append('')
        c.append('int orpheus_control_write_bulk_id(uint32_t id, const void* data, size_t count) {')
        c.append('    for (size_t i = 0; i < sizeof(g_bulk_id_ref) / sizeof(g_bulk_id_ref[0]); ++i) {')
        c.append('        if (g_bulk_id_ref[i].id == id) return orpheus_control_write_bulk(g_bulk_id_ref[i].node, g_bulk_id_ref[i].key, data, count);')
        c.append('    }')
        c.append('    return -1;')
        c.append('}')
        c.append('')
        c.append('int orpheus_control_get_bulk_id(uint32_t id, void* out, size_t count) {')
        c.append('    for (size_t i = 0; i < sizeof(g_bulk_id_ref) / sizeof(g_bulk_id_ref[0]); ++i) {')
        c.append('        if (g_bulk_id_ref[i].id == id) return orpheus_control_get_bulk(g_bulk_id_ref[i].node, g_bulk_id_ref[i].key, out, count);')
        c.append('    }')
        c.append('    return -1;')
        c.append('}')
        c.append('')
        c.append('/* 标量槽与 Runtime 一致：直写必须显式授权，副作用与重启检查留在组件调用边界。 */')
        c.append('static int orpheus_control_read_slot(const OrpheusGenSlot* s, OrpheusValue* out) {')
        c.append('    const char* addr = s->data;')
        c.append('    out->type = (OrpheusValueType)s->type;')
        c.append('    switch (s->type) {')
        c.append('        case ORPHEUS_VALUE_FLOAT:  out->value.f32 = *(const float*)addr; break;')
        c.append('        case ORPHEUS_VALUE_INT:    out->value.i32 = *(const int32_t*)addr; break;')
        c.append('        case ORPHEUS_VALUE_BOOL:   out->value.b = *(const bool*)addr; break;')
        c.append('        case ORPHEUS_VALUE_STRING:')
        c.append('            return s->iface && s->iface->get_parameter')
        c.append('                ? s->iface->get_parameter(s->state, s->key, out) : ORPHEUS_ERR_UNSUPPORTED;')
        c.append('        default: return ORPHEUS_ERR_UNSUPPORTED;')
        c.append('    }')
        c.append('    return ORPHEUS_OK;')
        c.append('}')
        c.append('')
        c.append('static int orpheus_control_write_slot(OrpheusGenSlot* s, OrpheusValue v) {')
        c.append('    if (!s->state || s->kind != ORPHEUS_SLOT_SETTING) return ORPHEUS_ERR_INVALID_ARG;')
        c.append('    if (s->count == 1 && s->update_policy != ORPHEUS_UPDATE_RESTART_REQUIRED &&')
        c.append('        (s->flags & ORPHEUS_SLOT_DIRECT_WRITE) != 0 && v.type == s->type) {')
        c.append('        char* addr = s->data;')
        c.append('        if (s->type == ORPHEUS_VALUE_FLOAT && s->size >= sizeof(float)) {')
        c.append('            memcpy(addr, &v.value.f32, sizeof(float)); return ORPHEUS_OK;')
        c.append('        }')
        c.append('        if (s->type == ORPHEUS_VALUE_INT && s->size >= sizeof(int32_t)) {')
        c.append('            memcpy(addr, &v.value.i32, sizeof(int32_t)); return ORPHEUS_OK;')
        c.append('        }')
        c.append('        if (s->type == ORPHEUS_VALUE_BOOL && s->size >= sizeof(bool)) {')
        c.append('            memcpy(addr, &v.value.b, sizeof(bool)); return ORPHEUS_OK;')
        c.append('        }')
        c.append('    }')
        c.append('    return s->iface && s->iface->set_parameter')
        c.append('        ? s->iface->set_parameter(s->state, s->key, &v) : ORPHEUS_ERR_UNSUPPORTED;')
        c.append('}')
        c.append('')
        c.append('int orpheus_control_set_value(const char* node, const char* key, OrpheusValue v) {')
        c.append('    if (!orpheus_control_host_writable(node, key)) return ORPHEUS_ERR_UNSUPPORTED;')
        c.append('    OrpheusGenSlot* s = orpheus_control_find(node, key);')
        c.append('    if (!s || s->kind == ORPHEUS_SLOT_PROBE || s->kind == ORPHEUS_SLOT_STATE) return -1;')
        c.append('    return orpheus_control_write_slot(s, v);')
        c.append('}')
        c.append('')
        c.append('int orpheus_control_get_value(const char* node, const char* key, OrpheusValue* out) {')
        c.append('    if (!orpheus_control_resource_readable(node, key)) return ORPHEUS_ERR_UNSUPPORTED;')
        c.append('    if (!out) return -1;')
        c.append('    OrpheusGenSlot* s = orpheus_control_find(node, key);')
        c.append('    if (!s) return -1;')
        c.append('    return orpheus_control_read_slot(s, out);')
        c.append('}')
        c.append('')
        c.append('size_t orpheus_control_probe_count(void) {')
        c.append('    size_t n = 0;')
        c.append('    for (size_t i = 0; i < g_gen_slot_count; ++i)')
        c.append('        if (g_gen_slots[i].state && g_gen_slots[i].kind == ORPHEUS_SLOT_PROBE) n++;')
        c.append('    return n;')
        c.append('}')
        c.append('')
        c.append('int orpheus_control_probe_get(size_t index, const char** node, const char** key, OrpheusValue* out) {')
        c.append('    size_t seen = 0;')
        c.append('    for (size_t i = 0; i < g_gen_slot_count; ++i) {')
        c.append('        OrpheusGenSlot* s = &g_gen_slots[i];')
        c.append('        if (!s->state || s->kind != ORPHEUS_SLOT_PROBE) continue;')
        c.append('        if (seen++ != index) continue;')
        c.append('        if (node) *node = s->node;')
        c.append('        if (key) *key = s->key;')
        c.append('        return out ? orpheus_control_read_slot(s, out) : ORPHEUS_OK;')
        c.append('    }')
        c.append('    return -1;')
        c.append('}')
        c.append('')
        c.append('static const struct { uint32_t id; const char* node; const char* key; } g_all_id_ref[] = {')
        if plan.id_map:
            for e in plan.id_map:
                c.append(f'    {{ 0x{e["id"]:08X}U, "{e["node"]}", "{e["key"]}" }},')
        else:
            c.append('    { 0U, "", "" },')
        c.append('};')
        c.append('')
        c.append('/* 外部注册 hook（消息路径：外部 hook 优先于默认槽语义；CUSTOM 必须由 hook 处理） */')
        c.append('#define ORPHEUS_GEN_MAX_HOOKS 16u')
        c.append('static struct { uint32_t id; OrpheusHookFn fn; void* ctx; } g_hooks[ORPHEUS_GEN_MAX_HOOKS];')
        c.append('static size_t g_hook_count = 0;')
        c.append('')
        c.append('void orpheus_control_reset(void) {')
        c.append('    memset(g_gen_slots, 0, sizeof(g_gen_slots));')
        c.append('    g_gen_slot_count = 0;')
        c.append('    g_reg_node = NULL;')
        c.append('    g_reg_iface = NULL;')
        c.append('    memset(g_hooks, 0, sizeof(g_hooks));')
        c.append('    g_hook_count = 0;')
        c.append('}')
        c.append('')
        c.append('int orpheus_control_register_hook(uint32_t id, OrpheusHookFn fn, void* ctx) {')
        c.append('    if (!fn || g_hook_count >= ORPHEUS_GEN_MAX_HOOKS) return -1;')
        c.append('    g_hooks[g_hook_count].id = id;')
        c.append('    g_hooks[g_hook_count].fn = fn;')
        c.append('    g_hooks[g_hook_count].ctx = ctx;')
        c.append('    g_hook_count++;')
        c.append('    return 0;')
        c.append('}')
        c.append('')
        c.append('static OrpheusGenSlot* orpheus_control_find_by_id(uint32_t id) {')
        c.append('    for (size_t i = 0; i < sizeof(g_all_id_ref) / sizeof(g_all_id_ref[0]); ++i) {')
        c.append('        if (g_all_id_ref[i].id == id) {')
        c.append('            return orpheus_control_find(g_all_id_ref[i].node, g_all_id_ref[i].key);')
        c.append('        }')
        c.append('    }')
        c.append('    return NULL;')
        c.append('}')
        c.append('')
        c.extend([
            'static void orpheus_control_clear_pending(void* pending) {',
            '    *(uint32_t*)pending = 0u;',
            '}',
            'int orpheus_control_bridge_target(uint32_t id, OrpheusBridgeBulkTarget* target) {',
            '    if (orpheus_control_bulk_count_id(id) == 0u) return ORPHEUS_ERR_NOT_FOUND;',
            '    OrpheusGenSlot* s = orpheus_control_find_by_id(id);',
            '    if (s && !orpheus_control_resource_readable(s->node, s->key)) return ORPHEUS_ERR_UNSUPPORTED;',
            '    if (!target || !s || s->size != 4u ||',
            '        (s->kind != ORPHEUS_SLOT_BULK && s->kind != ORPHEUS_SLOT_PROBE))',
            '        return ORPHEUS_ERR_NOT_FOUND;',
            '    memset(target, 0, sizeof(*target));',
            '    target->active = s->data;',
            '    target->shadow = s->shadow; target->task = s->task;',
            '    target->count = s->count; target->type = s->type;',
            '    target->writable = orpheus_control_host_writable(s->node, s->key) && s->kind == ORPHEUS_SLOT_BULK &&',
            '        (ORPHEUS_ID_KIND(id) == ORPHEUS_ID_RTC || ORPHEUS_ID_KIND(id) == ORPHEUS_ID_TUNE);',
            '    target->min_i32 = s->min_i32; target->max_i32 = s->max_i32;',
            '    target->pending = &s->pending; target->clear_pending = orpheus_control_clear_pending;',
            '    return ORPHEUS_OK;',
            '}',
            '',
        ])
        c.extend([
            '/* Cold tuning admission: actual registered slot, not only a build-time ID catalog. */',
            'int orpheus_control_validate_tuning_id(uint32_t id, uint32_t type, size_t count, int bulk, int conditional) {',
            '    OrpheusGenSlot* s = orpheus_control_find_by_id(id);',
            '    if (!s || !s->state || !orpheus_control_host_writable(s->node, s->key)) return ORPHEUS_ERR_NOT_FOUND;',
            '    if (ORPHEUS_ID_KIND(id) != ORPHEUS_ID_RTC && ORPHEUS_ID_KIND(id) != ORPHEUS_ID_TUNE) return ORPHEUS_ERR_UNSUPPORTED;',
            '    if (s->type != type || s->count != count ||',
            '        s->kind != (bulk ? ORPHEUS_SLOT_BULK : ORPHEUS_SLOT_SETTING) ||',
            '        (!(s->flags & ORPHEUS_SLOT_PERSISTENT) && (!bulk || !(s->flags & ORPHEUS_SLOT_TUNING_HOT_BULK))) ||',
            '        (s->flags & (ORPHEUS_SLOT_AFFECTS_SIGNATURE | ORPHEUS_SLOT_TUNING_INACTIVE)) ||',
            '        (conditional && !(s->flags & ORPHEUS_SLOT_TUNING_CONDITIONAL)) ||',
            '        (!bulk && s->update_policy == ORPHEUS_UPDATE_RESTART_REQUIRED)) return ORPHEUS_ERR_UNSUPPORTED;',
            '    if (s->size != (type == ORPHEUS_VALUE_BOOL ? sizeof(bool) : 4u)) return ORPHEUS_ERR_UNSUPPORTED;',
            '    return ORPHEUS_OK;',
            '}',
            '',
            '/* Actual scalar registration/extent admission; no pointers exported, no graph writes. */',
            'int orpheus_control_validate_scalar_tuning_set(const uint32_t* ids, size_t count) {',
            '    uintptr_t lo[128], hi[128];',
            '    if (!ids || !count || count > 128u) return ORPHEUS_ERR_INVALID_ARG;',
            '    for (size_t i = 0; i < count; ++i) {',
            '        OrpheusGenSlot* s = orpheus_control_find_by_id(ids[i]);',
            '        if (!s || orpheus_control_validate_tuning_id(ids[i], s->type, 1u, 0, 0)) return ORPHEUS_ERR_UNSUPPORTED;',
            '        if (s->type != ORPHEUS_VALUE_FLOAT && s->type != ORPHEUS_VALUE_INT && s->type != ORPHEUS_VALUE_BOOL) return ORPHEUS_ERR_UNSUPPORTED;',
            '        if (s->update_policy != ORPHEUS_UPDATE_IMMEDIATE && s->update_policy != ORPHEUS_UPDATE_BLOCK_BOUNDARY && s->update_policy != ORPHEUS_UPDATE_SMOOTHED) return ORPHEUS_ERR_UNSUPPORTED;',
            '        if (!s->iface || !s->iface->get_descriptor) return ORPHEUS_ERR_UNSUPPORTED;',
            '        const OrpheusComponentDescriptor* d = s->iface->get_descriptor();',
            '        if (!d || !d->realtime_safe || s->offset > d->state_size || s->size > d->state_size - s->offset) return ORPHEUS_ERR_UNSUPPORTED;',
            '        uintptr_t base = (uintptr_t)s->data;',
            '        if (s->size > UINTPTR_MAX - base) return ORPHEUS_ERR_INVALID_ARG;',
            '        lo[i] = base; hi[i] = lo[i] + s->size;',
            '        for (size_t j = 0; j < i; ++j) {',
            '            if (lo[i] < hi[j] && lo[j] < hi[i]) return ORPHEUS_ERR_INVALID_ARG;',
            '        }',
            '    }',
            '    return ORPHEUS_OK;',
            '}',
            '',
        ])
        # Hot admission is separate from cold tuning and Bridge bulk rights.
        # Exclude actual graph writers and host I/O, including aliases of any
        # other declared setting/BULK slot. Registry metadata stays fixed for
        # the generated graph lifetime; the host validates before queuing.
        c.extend([
            'static int orpheus_control_hot_owned(const char* node, const char* key) {',
            '    if (!orpheus_control_host_writable(node, key)) return 0;',
        ])
        for link in plan.control_links:
            for key in sorted({link.get("dst_param"),link.get("dst_slot")} - {None,""}):
                c.append(f'    if (strcmp(node, "{self._c_escape(link["dst_node"])}") == 0 && strcmp(key, "{self._c_escape(key)}") == 0) return 0;')
        for slot in plan.graph_parameter_slots:
            c.append(f'    if (strcmp(node, "{self._c_escape(slot["node"])}") == 0) return 0;')
        c.extend([
            '    for (size_t i = 0; i < g_audio_port_count; ++i) {',
            '        const OrpheusHostPort* p = &g_audio_ports[i];',
            '        if (strcmp(p->node, node) == 0 && (strcmp(p->slot,key) == 0 || strcmp(p->status,key) == 0)) return 0;',
            '    }',
            '    return 1;',
            '}',
            'static int orpheus_control_hot_extent(const OrpheusGenSlot* s, uintptr_t* lo, uintptr_t* hi) {',
            '    if (!s || !s->state || !s->count || !s->size || !s->iface || !s->iface->get_descriptor) return 0;',
            '    const OrpheusComponentDescriptor* d = s->iface->get_descriptor();',
            '    if (!d || s->offset > d->state_size || s->count > (d->state_size - s->offset)/s->size) return 0;',
            '    uintptr_t base = (uintptr_t)s->data;',
            '    size_t bytes = s->count*s->size;',
            '    if (bytes > UINTPTR_MAX-base) return 0;',
            '    *lo=base; *hi=*lo+bytes; return 1;',
            '}',
            'static int orpheus_control_hot_slot(uint32_t id, OrpheusGenSlot** out) {',
            '    OrpheusGenSlot* s=orpheus_control_find_by_id(id);',
            '    if (!s || !orpheus_control_hot_owned(s->node,s->key)) return ORPHEUS_ERR_UNSUPPORTED;',
            '    const int bulk=s->kind==ORPHEUS_SLOT_BULK;',
            '    if (orpheus_control_validate_tuning_id(id,s->type,s->count,bulk,0)) return ORPHEUS_ERR_UNSUPPORTED;',
            '    if (!bulk && s->count!=1u) return ORPHEUS_ERR_UNSUPPORTED;',
            '    if (s->type!=ORPHEUS_VALUE_FLOAT && s->type!=ORPHEUS_VALUE_INT && (bulk || s->type!=ORPHEUS_VALUE_BOOL)) return ORPHEUS_ERR_UNSUPPORTED;',
            '    if (s->update_policy!=ORPHEUS_UPDATE_IMMEDIATE && s->update_policy!=ORPHEUS_UPDATE_BLOCK_BOUNDARY && s->update_policy!=ORPHEUS_UPDATE_SMOOTHED && (!bulk || s->update_policy!=ORPHEUS_UPDATE_TRANSACTIONAL)) return ORPHEUS_ERR_UNSUPPORTED;',
            '    if (!s->iface || !s->iface->get_descriptor) return ORPHEUS_ERR_UNSUPPORTED;',
            '    const OrpheusComponentDescriptor* d=s->iface->get_descriptor();',
            '    uintptr_t lo,hi;',
            '    if (!d || !d->realtime_safe || !orpheus_control_hot_extent(s,&lo,&hi)) return ORPHEUS_ERR_UNSUPPORTED;',
            '    if (bulk && (s->size!=4u || !(s->flags & ORPHEUS_SLOT_READBACK) || (s->shadow && !(s->flags & ORPHEUS_SLOT_DOUBLE_BUFFERED)))) return ORPHEUS_ERR_UNSUPPORTED;',
            '    if (!bulk && !(s->flags & ORPHEUS_SLOT_DIRECT_WRITE) && !s->iface->set_parameter) return ORPHEUS_ERR_UNSUPPORTED;',
            '    *out=s; return ORPHEUS_OK;',
            '}',
            'static int orpheus_control_hot_overlap(uintptr_t a,size_t ab,uintptr_t b,size_t bb) {',
            '    if (!ab || !bb) return 0;',
            '    return a<=b ? b-a<ab : a-b<bb;',
            '}',
            'static size_t orpheus_control_hot_extents(const OrpheusGenSlot* s, uintptr_t* base, size_t* bytes) {',
            '    uintptr_t lo,hi;',
            '    if (!orpheus_control_hot_extent(s,&lo,&hi)) return 0;',
            '    base[0]=lo; bytes[0]=(size_t)(hi-lo); size_t count=1;',
            '    if (s->kind==ORPHEUS_SLOT_BULK) {',
            '        if (s->shadow) { base[count]=(uintptr_t)s->shadow; bytes[count++]=bytes[0]; }',
            '        base[count]=(uintptr_t)&s->pending; bytes[count++]=sizeof(s->pending);',
            '    }',
            '    return count;',
            '}',
            'int orpheus_control_validate_hot_tuning_set(const uint32_t* ids, size_t count) {',
            '    if (!ids || !count || count>1024u) return ORPHEUS_ERR_INVALID_ARG;',
            '    size_t scalar_count=0,total_bytes=0;',
            '    for (size_t i=0;i<count;++i) {',
            '        OrpheusGenSlot* s=NULL;',
            '        if (orpheus_control_hot_slot(ids[i],&s)) return ORPHEUS_ERR_UNSUPPORTED;',
            '        if (s->kind!=ORPHEUS_SLOT_BULK && ++scalar_count>128u) return ORPHEUS_ERR_INVALID_ARG;',
            '        uintptr_t base[3]; size_t bytes[3];',
            '        size_t n=orpheus_control_hot_extents(s,base,bytes);',
            '        if (!n || bytes[0]>65536u-total_bytes) return ORPHEUS_ERR_INVALID_ARG;',
            '        total_bytes+=bytes[0];',
            '        for (size_t j=0;j<i;++j) if (ids[i]==ids[j]) return ORPHEUS_ERR_INVALID_ARG;',
            '        for (size_t a=0;a<n;++a) for (size_t b=0;b<a;++b)',
            '            if (orpheus_control_hot_overlap(base[a],bytes[a],base[b],bytes[b])) return ORPHEUS_ERR_INVALID_ARG;',
            '        for (size_t j=0;j<g_gen_slot_count;++j) {',
            '            const OrpheusGenSlot* other=&g_gen_slots[j];',
            '            if (other==s || (other->kind!=ORPHEUS_SLOT_SETTING && other->kind!=ORPHEUS_SLOT_BULK)) continue;',
            '            uintptr_t ob[3]; size_t os[3];',
            '            size_t on=orpheus_control_hot_extents(other,ob,os);',
            '            // A registered unresolvable slot cannot prove disjoint ownership.',
            '            if (!on) return ORPHEUS_ERR_UNSUPPORTED;',
            '            for (size_t a=0;a<n;++a) for (size_t b=0;b<on;++b)',
            '                if (orpheus_control_hot_overlap(base[a],bytes[a],ob[b],os[b])) return ORPHEUS_ERR_INVALID_ARG;',
            '        }',
            '    }',
            '    return ORPHEUS_OK;',
            '}',
            'int orpheus_control_validate_hot_tuning_values(uint32_t id,const void* values,size_t count) {',
            '    OrpheusGenSlot* s=NULL;',
            '    if (!values || orpheus_control_hot_slot(id,&s) || count!=s->count) return ORPHEUS_ERR_INVALID_ARG;',
            '    for (size_t i=0;i<count;++i) {',
            '        const uint8_t* raw=(const uint8_t*)values+i*s->size;',
            '        if (s->type==ORPHEUS_VALUE_FLOAT) {',
            '            float v; memcpy(&v,raw,4u);',
            '            if (!isfinite(v) || ((s->min_f32!=0.f || s->max_f32!=0.f) && (v<s->min_f32 || v>s->max_f32))) return ORPHEUS_ERR_INVALID_ARG;',
            '        } else if (s->type==ORPHEUS_VALUE_INT) {',
            '            int32_t v; memcpy(&v,raw,4u);',
            '            if ((s->min_i32!=0 || s->max_i32!=0) && (v<s->min_i32 || v>s->max_i32)) return ORPHEUS_ERR_INVALID_ARG;',
            '        } else if (*raw>1u) return ORPHEUS_ERR_INVALID_ARG;',
            '    }',
            '    return ORPHEUS_OK;',
            '}',
            '',
        ])
        c.append('/* 按 ID 标量读写（RW/RR 命令）：经 id→node/key 引用表定位槽。 */')
        c.append('int orpheus_control_set_value_id(uint32_t id, OrpheusValue v) {')
        c.append('    OrpheusGenSlot* s = orpheus_control_find_by_id(id);')
        c.append('    if (!s || s->kind == ORPHEUS_SLOT_PROBE || s->kind == ORPHEUS_SLOT_STATE) return -1;')
        c.append('    return orpheus_control_write_slot(s, v);')
        c.append('}')
        c.append('')
        c.append('int orpheus_control_get_value_id(uint32_t id, OrpheusValue* out) {')
        c.append('    if (!out) return -1;')
        c.append('    OrpheusGenSlot* s = orpheus_control_find_by_id(id);')
        c.append('    if (!s) return -1;')
        c.append('    return orpheus_control_read_slot(s, out);')
        c.append('}')
        c.append('')
        c.append('/* 二进制消息：CALL → 同步 RESPONSE（回显 call_id）；NOTIFICATION → 单向分发（无返回）。 */')
        c.append('int orpheus_control_message(const uint8_t* in, size_t in_len, uint8_t* out,')
        c.append('                            size_t out_cap, size_t* out_len) {')
        c.append('    if (!out_len) return -1;')
        c.append('    *out_len = 0;')
        c.append('    if (!in || in_len < sizeof(OrpheusMessageHeader) || !out || out_cap < sizeof(OrpheusMessageHeader)) return -1;')
        c.append('    const OrpheusMessageHeader* hdr = (const OrpheusMessageHeader*)in;')
        c.append('    size_t words = ORPHEUS_MSG_PAYLOAD_WORDS(hdr);')
        c.append('    if (sizeof(OrpheusMessageHeader) + words * 4 != in_len) return -1;')
        c.append('    uint32_t route = hdr->route_id;')
        c.append('    uint32_t call_id = ORPHEUS_MSG_CALL_ID(hdr);')
        c.append('    OrpheusBlob req = { in + sizeof(OrpheusMessageHeader), (uint32_t)(words * 4) };')
        c.append('    uint32_t type = ORPHEUS_MSG_TYPE(hdr);')
        c.extend([
            '    if (ORPHEUS_MSG_FLAGS(hdr) != 0u) {',
            '        if (type != ORPHEUS_MSG_CALL) return ORPHEUS_ERR_INVALID_ARG;',
            '        OrpheusMessageHeader reply = { route,',
            '            ORPHEUS_MSG_MAKE(ORPHEUS_MSG_RESPONSE, ORPHEUS_MSG_FLAG_ERROR, call_id, 0u) };',
            '        memcpy(out, &reply, sizeof(reply)); *out_len = sizeof(reply); return ORPHEUS_OK;',
            '    }',
        ])
        c.append('    if (type == ORPHEUS_MSG_NOTIFICATION) {')
        c.append('        for (size_t i = 0; i < g_hook_count; ++i) {')
        c.append('            if (g_hooks[i].id == route) { g_hooks[i].fn(g_hooks[i].ctx, route, ORPHEUS_EVENT_CUSTOM, &req, NULL); break; }')
        c.append('        }')
        c.append('        return 0;')
        c.append('    }')
        c.append('    if (type != ORPHEUS_MSG_CALL) return -1;')
        c.append('    OrpheusBlob resp = { out + sizeof(OrpheusMessageHeader), 0 };')
        c.append('    uint32_t resp_words = 0, resp_flags = 0;')
        c.append('    int handled = 0;')
        c.append('    for (size_t i = 0; i < g_hook_count && !handled; ++i) {')
        c.append('        if (g_hooks[i].id != route) continue;')
        c.append('        int r = g_hooks[i].fn(g_hooks[i].ctx, route, ORPHEUS_EVENT_CUSTOM, &req, &resp);')
        c.append('        if (r == ORPHEUS_HOOK_ERROR || resp.len > ORPHEUS_MSG_MAX_PAYLOAD_WORDS * 4u || resp.len > out_cap - sizeof(OrpheusMessageHeader)) {')
        c.append('            resp_flags = ORPHEUS_MSG_FLAG_ERROR;')
        c.append('        } else if (r == ORPHEUS_HOOK_HANDLED) {')
        c.append('            resp_words = (resp.len + 3) / 4;')
        c.append('        }')
        c.append('        handled = 1;')
        c.append('    }')
        c.append('    if (!handled) {')
        c.append('        OrpheusGenSlot* s = orpheus_control_find_by_id(route);')
        c.append('        if (!s) {')
        c.append('            resp_flags = ORPHEUS_MSG_FLAG_ERROR;  /* CUSTOM 必须由 hook 处理 */')
        c.append('        } else if (words > 0) {')
        c.append('            if (s->kind == ORPHEUS_SLOT_PROBE || s->kind == ORPHEUS_SLOT_STATE) {')
        c.append('                resp_flags = ORPHEUS_MSG_FLAG_ERROR;  /* 只读 */')
        c.append('            } else if (s->kind == ORPHEUS_SLOT_BULK) {')
        c.append('                if (orpheus_control_write_bulk(s->node, s->key, req.data, req.len / 4) != 0) resp_flags = ORPHEUS_MSG_FLAG_ERROR;')
        c.append('            } else if (s->type == ORPHEUS_VALUE_STRING) {')
        c.append('                size_t cap = s->size * s->count;')
        c.append('                const uint8_t* bytes = (const uint8_t*)req.data;')
        c.append('                size_t n = 0;')
        c.append('                while (n < req.len && bytes[n] != 0) ++n;')
        c.append('                if (cap == 0 || n >= cap || n == req.len) resp_flags = ORPHEUS_MSG_FLAG_ERROR;')
        c.append('                else {')
        c.append('                    OrpheusValue v; v.type = ORPHEUS_VALUE_STRING; v.value.str = (const char*)bytes;')
        c.append('                    if (orpheus_control_write_slot(s, v) != ORPHEUS_OK) resp_flags = ORPHEUS_MSG_FLAG_ERROR;')
        c.append('                }')
        c.append('            } else if (req.len >= 4) {')
        c.append('                OrpheusValue v; v.type = (OrpheusValueType)s->type;')
        c.append('                if (s->type == ORPHEUS_VALUE_FLOAT) memcpy(&v.value.f32, req.data, 4);')
        c.append('                else if (s->type == ORPHEUS_VALUE_INT) memcpy(&v.value.i32, req.data, 4);')
        c.append('                else if (s->type == ORPHEUS_VALUE_BOOL) v.value.b = *(const uint8_t*)req.data != 0;')
        c.append('                else resp_flags = ORPHEUS_MSG_FLAG_ERROR;')
        c.append('                if (!resp_flags && orpheus_control_write_slot(s, v) != ORPHEUS_OK) resp_flags = ORPHEUS_MSG_FLAG_ERROR;')
        c.append('            } else {')
        c.append('                resp_flags = ORPHEUS_MSG_FLAG_ERROR;')
        c.append('            }')
        c.append('        } else {')
        c.append('            if (s->kind == ORPHEUS_SLOT_BULK || s->count > 1) {')
        c.append('                if (s->count > ORPHEUS_MSG_MAX_PAYLOAD_WORDS || s->count * 4 > out_cap - sizeof(OrpheusMessageHeader)) { resp_flags = ORPHEUS_MSG_FLAG_ERROR; }')
        c.append('                else { memcpy(out + sizeof(OrpheusMessageHeader), s->data, s->count * 4); resp_words = s->count; }')
        c.append('            } else if (out_cap - sizeof(OrpheusMessageHeader) < 4u) { resp_flags = ORPHEUS_MSG_FLAG_ERROR; }')
        c.append('            else if (s->type == ORPHEUS_VALUE_FLOAT) { memcpy(out + sizeof(OrpheusMessageHeader), s->data, 4); resp_words = 1; }')
        c.append('            else if (s->type == ORPHEUS_VALUE_INT) { memcpy(out + sizeof(OrpheusMessageHeader), s->data, 4); resp_words = 1; }')
        c.append('            else if (s->type == ORPHEUS_VALUE_BOOL) { out[sizeof(OrpheusMessageHeader)] = *(uint8_t*)(s->data); resp_words = 1; }')
        c.append('            else if (s->type == ORPHEUS_VALUE_STRING) {')
        c.append('                const char* text = s->data;')
        c.append('                size_t cap = s->size * s->count;')
        c.append('                size_t n = 0;')
        c.append('                while (n < cap && text[n] != 0) ++n;')
        c.append('                size_t bytes = n + 1;')
        c.append('                size_t padded = (bytes + 3) & ~(size_t)3;')
        c.append('                if (n == cap || padded > out_cap - sizeof(OrpheusMessageHeader)) resp_flags = ORPHEUS_MSG_FLAG_ERROR;')
        c.append('                else { memset(out + sizeof(OrpheusMessageHeader), 0, padded); memcpy(out + sizeof(OrpheusMessageHeader), text, n); resp_words = (uint32_t)(padded / 4); }')
        c.append('            }')
        c.append('            else resp_flags = ORPHEUS_MSG_FLAG_ERROR;')
        c.append('        }')
        c.append('    }')
        c.append('    if (resp_words > ORPHEUS_MSG_MAX_PAYLOAD_WORDS || out_cap < sizeof(OrpheusMessageHeader) + resp_words * 4) {')
        c.append('        resp_flags |= ORPHEUS_MSG_FLAG_ERROR;')
        c.append('        resp_words = 0;')
        c.append('    }')
        c.append('    OrpheusMessageHeader* rh = (OrpheusMessageHeader*)out;')
        c.append('    rh->route_id = route;')
        c.append('    rh->bits = ORPHEUS_MSG_MAKE(ORPHEUS_MSG_RESPONSE, resp_flags, call_id, resp_words);')
        c.append('    *out_len = sizeof(OrpheusMessageHeader) + resp_words * 4;')
        c.append('    return 0;')
        c.append('}')
        (src_dir / "orpheus_control.c").write_text("\n".join(c) + "\n", encoding="utf-8")

    def _generate_cmake(self, plan: ExecutionPlan, implementations: dict[str, dict[str, Any]],
                        output_dir: Path) -> None:
        component_ids = sorted(implementations)
        lines: list[str] = []
        lines.append('cmake_minimum_required(VERSION 3.16)')
        lines.append('project(orpheus_generated C)')
        lines.append('set(CMAKE_C_STANDARD 11)')
        lines.append('set(CMAKE_C_STANDARD_REQUIRED ON)')
        lines.append("")
        lines.append('include_directories(${CMAKE_CURRENT_SOURCE_DIR}/include)')
        lines.append('include_directories(${CMAKE_CURRENT_SOURCE_DIR}/components)')
        # 依赖闭包组件的 include 目录全局可见（父组件头文件可 include 子组件头）
        for cid in component_ids:
            comp_target = self._component_target_name(cid)
            lines.append(f'include_directories(${{CMAKE_CURRENT_SOURCE_DIR}}/components/{comp_target}/include)')
        lines.append('add_definitions(-DORPHEUS_API=)')
        lines.append("")
        # MSVC 必须按 UTF-8 读取源码（中文注释/字符串），与主构建保持一致
        lines.append('if(MSVC)')
        shutil.copy2(self.project_root / "cmake" / "OrpheusMsvcDeps.cmake", output_dir / "OrpheusMsvcDeps.cmake")
        lines.append('  include(${CMAKE_CURRENT_SOURCE_DIR}/OrpheusMsvcDeps.cmake)')
        lines.append('  add_compile_options(/utf-8 /experimental:c11atomics)')
        lines.append('endif()')
        lines.append("")

        for cid in component_ids:
            info = self.registry.get(cid)
            comp_target = self._component_target_name(cid)
            implementation = implementations[cid]
            if implementation["kind"] == "binary":
                suffix = Path(implementation["artifact"]).suffix.lower()
                lines.append(f'add_library({comp_target} STATIC IMPORTED)')
                lines.append(f'set_target_properties({comp_target} PROPERTIES IMPORTED_LOCATION '
                             f'"${{CMAKE_CURRENT_SOURCE_DIR}}/components/{comp_target}/prebuilt{suffix}")')
                continue
            lines.append(f'add_library({comp_target} STATIC)')
            for src in implementation["sources"]:
                lines.append(f'target_sources({comp_target} PRIVATE "components/{comp_target}/{Path(src).as_posix()}")')
            lines.append(f'target_include_directories({comp_target} PUBLIC components/{comp_target}/include)')
            if info is not None and "interfaces" in info.manifest:
                lines.append(
                    f'target_include_directories({comp_target} PRIVATE '
                    f'components/{comp_target}/generated components/{comp_target}/user)')
            lines.append("")

        graph_sources = "src/orpheus_graph.c"
        for bridge_source in (
            "bridge_endpoint.c", "bridge_bulk.c", "bridge_stdio.c", "bridge_transport.c",
            "bridge_pipe.c", "bridge_tcp.c", "bridge_serve.c",
            "orpheus_bridge_generated.c",
        ):
            if (output_dir / "src" / bridge_source).exists():
                graph_sources += f" src/{bridge_source}"
        if (output_dir / "src" / "platform_io.c").exists():
            graph_sources += " src/platform_io.c"
        if (output_dir / "src" / "platform_hooks.c").exists():
            graph_sources += " src/platform_hooks.c"
        if (output_dir / "src" / "orpheus_id_map.c").exists():
            graph_sources += " src/orpheus_id_map.c"
        if (output_dir / "src" / "orpheus_control.c").exists():
            graph_sources += " src/orpheus_control.c"
        if (output_dir / "src" / "orpheus_sport.c").exists():
            graph_sources += " src/orpheus_sport.c"
        if (output_dir / "src" / "olink.c").exists():
            graph_sources += " src/olink.c"
        for f in sorted((output_dir / "src").glob("orpheus_link_*.c")):
            graph_sources += f" src/{f.name}"
        libs = " ".join(self._component_target_name(cid) for cid in component_ids)
        lines.append(f'add_library(orpheus_graph STATIC {graph_sources})')
        lines.append('target_include_directories(orpheus_graph PUBLIC "${CMAKE_CURRENT_SOURCE_DIR}/include")')
        lines.append(f'target_link_libraries(orpheus_graph PUBLIC {libs})')
        lines.append('if(NOT MSVC)')
        lines.append('  target_link_libraries(orpheus_graph PUBLIC m)')
        lines.append('endif()')
        lines.append('if(WIN32)')
        lines.append('  target_link_libraries(orpheus_graph PUBLIC ws2_32)')
        lines.append('endif()')
        if (output_dir / "src" / "host_win.c").exists():
            lines.append('add_executable(orpheus_generated_app src/host_win.c)')
            lines.append('target_link_libraries(orpheus_generated_app PRIVATE orpheus_graph)')
            # win 实时宿主：miniaudio 在 Windows 需要的系统库（与 rt_host 一致）
            lines.append('if(WIN32)')
            lines.append('  target_link_libraries(orpheus_generated_app PRIVATE ole32 oleaut32 uuid winmm)')
            lines.append('endif()')
        else:
            lines.append('add_executable(orpheus_generated_app src/main.c)')
            lines.append('target_link_libraries(orpheus_generated_app PRIVATE orpheus_graph)')
            if (output_dir / "src" / "host_cli.c").exists():
                lines.append('add_executable(orpheus_generated_cli src/host_cli.c)')
                lines.append('target_link_libraries(orpheus_generated_cli PRIVATE orpheus_graph)')
                lines.append('if(NOT WIN32)')
                lines.append('  target_link_libraries(orpheus_generated_cli PRIVATE pthread)')
                lines.append('endif()')
        if self.uart_bridges(plan):
            # 冒烟 harness 的 stdio 链路默认实现；上设备时移除该定义并实现自己的 send
            lines.append('target_compile_definitions(orpheus_graph PRIVATE ORPHEUS_LINK_STDIO)')
            lines.append('if(NOT WIN32)')
            lines.append('  target_link_libraries(orpheus_graph PUBLIC pthread)')
            lines.append('endif()')

        with open(output_dir / "CMakeLists.txt", "w", encoding="utf-8") as f:
            f.write("\n".join(lines))
