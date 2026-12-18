"""本地工程原输入调试：保留图调度，限制可执行组件和文件边界。"""

from pathlib import Path
from stat import S_ISREG
from struct import error as StructError, unpack

from fastapi import HTTPException

from orpheus_core.bridge.identity import build_identity

_PREFIX = "orpheus.builtin."
_FILE = _PREFIX + "wav_in"
_TASK = _PREFIX + "task_source"
_TONE = _PREFIX + "host_tone"
_HOST = _PREFIX + "host_audio"
_WAV_OUT = _PREFIX + "wav_out"
_ENTRIES = {_FILE, _TASK}
# ENT 将这些纯计算包迁入项目，但保留原内置 ID。不能用此例外覆盖 IO 或时钟。
_PROJECT_MIGRATED_BUILTINS = frozenset(
    _PREFIX + name for name in (
        "fade", "indexed_tone", "level_tracker", "piecewise_soft_clipper",
        "sequence_envelope_state", "slc_matrix_mul",
    )
)
_MAX_INPUT_BYTES = 128 * 1024 * 1024
_MAX_WAV_OUTPUT_SAMPLES = 16 * 1024 * 1024
_WINDOW_SECONDS = 10

# 与独立设备/回放模式隔离。不默认放行新的内置组件（设备、终端、编解码和桥尤其如此）。
_BUILTINS = frozenset(_PREFIX + n for n in """
    audio_bulk_snapshot audio_reblock audio_reblock_fifo audio_sample biquad biquad_bank
    bulk_constant bulk_db bulk_deinterleave bulk_guarded_slew bulk_interleave bulk_math bulk_one_pole
    bulk_ring_delay bulk_scale bulk_slice bulk_subtract bulk_sum channel_router channel_selector
    circular_buffer complementary_coefficients complex_gain_split complex_power deinterleave delay
    delay_line delta_hold dual_trapezoid_smooth exponential_gain fade fir fir_bank frame_energy
    gain gain_ramper halfcomplex_decode halfcomplex_encode host_audio host_tone ifft iir iir_bank
    indexed_tone input_select interleave level_detect level_tracker limiter linear_gain matrix_mul
    mixer mute n_way_mux negate null_sink one_pole_envelope overlap_add parameter_source
    piecewise_soft_clipper pool_delay probe_peak probe_rms probe_waveform rational_resample resample rfft
    same_tick_mux sample_product scalar_math scalar_memory scalar_to_i32 sequence_envelope_state
    sine_mod slc_matrix_mul slot_gain soft_clipper square task_source trapezoid_ratio trigger_divider
    trigger_selector wav_in wav_out window
""".split())


def native_source(plan):
    if plan.entry_nodes:
        component = plan.node_configs[plan.entry_nodes[0]]["component"]
        if component in _ENTRIES:
            return "workspace-graph"
    return "graph"


def _pcm_frames(path: Path, expected_rate: int, channels: int) -> int:
    """只读有界 RIFF 元数据；支持 wav_in 原生核支持的 PCM16/32、IEEE float32。"""
    size = path.stat().st_size
    with path.open("rb") as stream:
        head = stream.read(12)
        if len(head) != 12 or head[:4] != b"RIFF" or head[8:] != b"WAVE":
            raise ValueError("只支持 RIFF/WAVE")
        end = unpack("<I", head[4:8])[0] + 8
        if not 12 <= end <= size:
            raise ValueError("WAV 文件不完整")
        offset, fmt, payload = 12, None, None
        for _ in range(4096):
            if offset == end:
                break
            if end - offset < 8:
                raise ValueError("无效 WAV 数据块")
            stream.seek(offset)
            ident, length = unpack("<4sI", stream.read(8))
            following = offset + 8 + length + (length & 1)
            if following > end:
                raise ValueError("WAV 数据块被截断")
            if ident == b"fmt ":
                if fmt is not None or length < 16:
                    raise ValueError("WAV 格式块无效或重复")
                fmt = unpack("<HHIIHH", stream.read(16))
            elif ident == b"data":
                if payload is not None:
                    raise ValueError("WAV 数据块重复")
                payload = length
            offset = following
        if offset != end or fmt is None or payload is None:
            raise ValueError("WAV 缺少有效格式或数据块")
    kind, file_channels, rate, byte_rate, align, bits = fmt
    if ((kind, bits) not in {(1, 16), (1, 32), (3, 32)}
            or not file_channels or align != file_channels * (bits // 8)
            or byte_rate != rate * align or not payload or payload % align):
        raise ValueError("需要非空、整帧的 PCM16/32 或 Float32 WAV")
    if rate != expected_rate:
        raise ValueError(f"文件为 {rate} Hz，工程输入为 {expected_rate} Hz；调试不会自动重采样")
    frames = payload // align
    if payload + frames * channels * 4 > _MAX_INPUT_BYTES:
        raise ValueError("WAV 原始与解码数据合计超过 128 MiB")
    return frames


def configure_workspace_graph(root, project, registry, plan):
    """只处理已编译的临时计划，不改工程、文件或音频拓扑。"""
    source = plan.entry_nodes[0]
    root_cfg = plan.node_configs[source]
    directory = project.root_dir.resolve() if project.root_dir else None
    workspace = (root / "workspace").resolve()
    if directory is None or not directory.is_relative_to(workspace):
        raise HTTPException(400, "原输入调试仅允许加载已保存的本地 workspace 工程")
    builtin_dir = (root / "components" / "orpheus" / "builtin").resolve()
    sinks = []
    for node, cfg in plan.node_configs.items():
        cid = cfg["component"]
        info = registry.get(cid)
        manifest = info.manifest_path.resolve() if info else None
        if (not manifest or plan.implementations.get(cid) != {"kind": "source"}):
            raise HTTPException(400, f"调试节点 {node} 必须使用本机源码构建，不加载替代库")
        if cid.startswith(_PREFIX):
            expected = builtin_dir / cid[len(_PREFIX):] / "component.yaml"
            migrated = (directory != workspace and cid in _PROJECT_MIGRATED_BUILTINS
                        and manifest == directory / "components" / cid[len(_PREFIX):] / "component.yaml")
            if cid not in _BUILTINS or (manifest != expected and not migrated):
                raise HTTPException(400, f"节点 {node} 的内置组件不支持原输入调试：{cid}")
        elif (directory == workspace or not manifest.is_relative_to(directory) or not str(cid).isascii()
              or not all(part and all(c.isalnum() or c in "_-" for c in part)
                         for part in cid.split("."))):
            raise HTTPException(400, f"调试节点 {node} 必须使用工程目录内的源码组件：{cid}")
        if cid in _ENTRIES and node != source:
            raise HTTPException(400, "原输入调试只支持一个输入时钟节点")
        params = cfg["params"]
        if cfg.get("host_ports") or cid in {_HOST, _TONE}:
            if cid == _HOST and params.get("mode") != 1:
                raise HTTPException(400, f"宿主输入 {node} 没有连续供数；请切换工程自带的正弦输入或使用合成宿主回放")
            if cid not in {_HOST, _TONE} or params.get("ready") or params.get("valid"):
                raise HTTPException(400, f"调试节点 {node} 含活动外部宿主绑定")
            bindings = cfg.get("host_ports") or []
            expected = ("write", "in", "ready") if cid == _TONE else ("read", "out", "valid")
            if (len(bindings) != 1 or
                    tuple(bindings[0].get(key) for key in ("access", "port", "status")) != expected
                    or bindings[0].get("slot") != "samples"
                    or bindings[0].get("sample_format") != "f32"
                    or bindings[0].get("connected")
                    or (cid == _HOST and plan.call_graph.get(node))):
                raise HTTPException(400, f"调试节点 {node} 没有可隔离的宿主音频端口")
        if cid == _WAV_OUT:
            sinks.append(cfg)
            params["file_path"] = ""
    quantum = plan.block_size
    limit = plan.sample_rate * _WINDOW_SECONDS
    if root_cfg["component"] == _FILE:
        raw = root_cfg["params"].get("file_path")
        if not isinstance(raw, str) or not raw:
            raise HTTPException(400, "原图 WAV 输入未配置文件；请在输入节点选择工程内的 WAV")
        try:
            wave = (directory / raw).resolve(strict=True)
            if (not wave.is_relative_to(directory) or not S_ISREG(wave.stat().st_mode)
                    or wave.suffix.lower() != ".wav" or len(str(wave).encode("utf-8")) >= 512):
                raise ValueError("请输入工程目录内的 WAV 文件（不支持外部路径）")
            channels = root_cfg["params"]["channels"]
            frames = _pcm_frames(wave, root_cfg["sample_rate"], channels)
        except FileNotFoundError:
            raise HTTPException(400, f"原图找不到 WAV 素材：{Path(raw).name}；请在输入节点选择素材") from None
        except (OSError, RuntimeError, StructError, ValueError) as exc:
            raise HTTPException(400, f"无法使用原图 WAV 输入：{exc}") from exc
        root_cfg["params"]["file_path"] = str(wave)
        plan.duration_frames = min(((frames + quantum - 1) // quantum) * quantum, (limit // quantum) * quantum)
    else:
        plan.duration_frames = (min(plan.duration_frames or limit, limit) // quantum) * quantum
    if plan.duration_frames <= 0:
        raise HTTPException(400, "原输入调试需要至少一个完整的音频块")
    if any(plan.duration_frames * c["params"].get("channels", 2) > _MAX_WAV_OUTPUT_SAMPLES for c in sinks):
        raise HTTPException(400, "原输入调试超过 WAV 输出观测容量")
    plan.bridge_identity = build_identity(plan)
