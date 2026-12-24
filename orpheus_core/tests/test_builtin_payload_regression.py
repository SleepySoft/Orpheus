"""ABI 7 回归：区分输入容量、有效载荷和交付前缀，保持既有交错平滑顺序。"""

import ctypes as C
import math
from pathlib import Path

import pytest

from test_filters_delay_interfaces import (
    Buffer, Config, Context, Continuation, Delivery, Emit, Interface, Instance, SR, Value, value,
)


ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def component():
    live = []

    def create(name, **params):
        directory = ROOT / "build" / "components"
        paths = [directory / f"{prefix}orpheus_builtin_{name}.{ext}"
                 for prefix, ext in (("lib", "dll"), ("", "dll"), ("lib", "so"))]
        path = next((p for p in paths if p.is_file()), None)
        assert path, f"请先构建 {name}"
        dll = C.CDLL(str(path))
        dll.orpheus_get_interface.restype = C.POINTER(Interface)
        api = dll.orpheus_get_interface().contents
        desc = api.descriptor().contents
        assert desc.abi_version == 7
        memory = C.create_string_buffer(desc.state_size + desc.alignment)
        address = C.addressof(memory)
        address += (-address) % desc.alignment
        ids = (C.c_char_p * len(params))(*(p.encode() for p in params))
        vals = (Value * len(params))(*(value(v) for v in params.values()))
        for i, v in enumerate(params.values()):
            if isinstance(v, bool):
                vals[i].type, vals[i].b = 2, v
        config = Config(SR, 8, 0, ids, vals, len(params), address)
        state = C.c_void_p()
        assert api.create(C.byref(state), C.byref(config)) == 0
        live.append((api, state, memory, config, dll))
        assert api.prepare(state, C.byref(config)) == 0
        return api, state

    yield create
    for api, state, *_ in live:
        assert api.destroy(state) == 0


def process(instance, inputs, *, frames=4, valid=4, flags=0, legacy=False):
    """每个非空输入指定 (宣称帧数, 内存里实际的样本数组)，用哨兵观察未交付尾部。"""
    api, state = instance
    arrays = []
    for item in inputs:
        if item is None:
            arrays.append(None)
            continue
        count, samples = item
        data = (C.c_float * len(samples))(*samples)
        arrays.append(C.pointer(Buffer(C.cast(data, C.c_void_p), 0, 1, len(samples), count, True)))
    ins = (C.POINTER(Buffer) * len(inputs))(*arrays)
    output = (C.c_float * frames)(*([-123.0] * frames))
    ob = Buffer(C.cast(output, C.c_void_p), 0, 1, frames, 0, True)
    outs = (C.POINTER(Buffer) * 1)(C.pointer(ob))
    delivery = Delivery(ins[0], 8, 1, flags)
    emissions = []

    @Emit
    def emitted(_, port, view):
        d = view.contents
        emissions.append((port, d.buffer.contents.frame_count, d.frame_index, d.timeline_flags))
        return 0

    continuation = Continuation(None, None, 1, emitted)
    ctx = Context(state=state, inputs=ins, outputs=outs, input_count=len(inputs), output_count=1,
                  frame_count=frames, sample_rate=SR, frame_index=8, epoch=1, valid_frames=valid,
                  timeline_flags=flags, continuation=C.pointer(continuation),
                  delivery=None if legacy else C.pointer(delivery))
    rc = api.process(state, C.byref(ctx))
    return rc, list(output), emissions


def selector(component, **params):
    return component("channel_selector", channels_a=1, channels_b=1, channels_out=1, **params)


@pytest.mark.parametrize("channels", [1, 2, 3, 32])
def test_square_reset_preserves_signature(channels):
    instance = Instance("square", channels=channels, frames=4)
    try:
        assert instance.prepare() == 0
        signal = [-0.5, 0.25, 0.0, 1.0] * channels
        for _ in range(2):
            assert instance.api.reset(instance.state) == 0
            assert instance.get("channels") == channels
            assert instance.run(signal, inplace=True) == [v*v for v in signal]
    finally:
        instance.close()


@pytest.mark.parametrize("name", ["delay", "mute", "square", "window", "channel_selector", "probe_peak", "probe_rms"])
def test_short_payload_rejected_but_explicit_tail_is_processed(component, name):
    if name == "channel_selector":
        node = selector(component)
    else:
        params = {"delay": {"delay_ms": 0.0}, "window": {"window_size": 2, "coefficients": "1,1"}}
        node = component(name, channels=1, **params.get(name, {}))
    samples = [2.0, 3.0, 91.0, 97.0]
    for count in (0, 2):
        # 即使容量足够，后两个槽也不属于本次输入。失败不得污染输出或发出交付。
        assert process(node, [(count, samples)]) == (-1, [-123.0] * 4, [])
    expected = [4.0, 9.0] if name == "square" else [2.0, 3.0]
    assert process(node, [(2, samples)], valid=2, flags=2) == (
        0, expected + [-123.0] * 2, [(1, 2, 8, 2)])
    if name in ("probe_peak", "probe_rms"):
        api, state = node
        reading = Value()
        key = b"peak" if name == "probe_peak" else b"rms"
        assert api.get(state, key, C.byref(reading)) == 0
        assert reading.f32 == pytest.approx(3.0 if name == "probe_peak" else math.sqrt(6.5))
    assert process(node, [(2, samples)], frames=2, valid=0, legacy=True) == (
        0, expected, [(1, 2, 8, 0)])


def test_rejected_delay_input_does_not_advance_history(component):
    node = component("delay", channels=1, delay_ms=0.0625, mix=1.0)  # 48 kHz 的 3 帧
    assert process(node, [(4, [1, 2, 3, 4])])[1] == [0, 0, 0, 1]
    assert process(node, [(2, [5, 6, 91, 97])])[0] == -1
    assert process(node, [(4, [7, 8, 9, 10])])[1] == [2, 3, 4, 7]


def test_rejected_mute_input_does_not_advance_envelope(component):
    node = component("mute", channels=1, ramp_ms=1.0)
    api, state = node
    assert api.set(state, b"mute", C.byref(value(1.0))) == 0
    assert process(node, [(2, [1, 1, 91, 97])])[0] == -1
    samples = process(node, [(4, [1]*4)])[1]
    assert samples == pytest.approx([math.exp(-i/48) for i in range(1, 5)], abs=1e-6)


def test_selector_uses_only_required_inputs_and_legacy_capacity(component):
    full = (4, [1, 2, 3, 4])
    short = (2, [10, 20, 91, 97])
    inactive = selector(component, enabled=False, accumulate=True)
    assert process(inactive, [short, short, full])[1] == full[1]
    active = selector(component, indices="1")
    assert process(active, [short, full, short])[1] == full[1]
    assert process(active, [full, None])[1] == [0.0]*4
    assert process(active, [full, short]) == (-1, [-123.0]*4, [])
    assert process(active, [full, (0, full[1])], valid=0, legacy=True)[1] == full[1]
    summed = selector(component, accumulate=True)
    assert process(summed, [full, None, short]) == (-1, [-123.0]*4, [])


def test_legacy_window_reset_is_not_an_all_ones_window(component):
    node = component("window", channels=1, window_size=2, mode="repeat", coefficients="0.25,0.5")
    api, state = node
    full = (4, [1.0]*4)
    assert process(node, [full])[1] == [0.25, 0.5, 0.25, 0.5]
    assert api.reset(state) == 0
    assert process(node, [full])[1] == [1.0, 0.0, 1.0, 1.0]


def test_mute_legacy_smoothing_is_per_interleaved_sample():
    for channels in (1, 2):
        instance = Instance("mute", channels=channels, frames=960)
        try:
            assert instance.prepare() == 0
            assert instance.set("mute", 1.0) == 0
            result = instance.run([1.0] * (960 * channels))
            assert result[-1] == pytest.approx(math.exp(-channels), abs=1e-5)
        finally:
            instance.close()


def test_eos_metadata_does_not_replace_buffer_count(component):
    node = component("square", channels=1)
    samples = [1, 2, 3, 4]
    assert process(node, [(4, samples)], valid=0, flags=2) == (0, [1, 4, 9, 16], [(1, 4, 8, 2)])
    assert process(node, [(0, samples)], valid=0, flags=2) == (-1, [-123.0] * 4, [])
    assert process(node, [(0, samples)], frames=0, valid=0, flags=2) == (0, [], [(1, 0, 8, 2)])
