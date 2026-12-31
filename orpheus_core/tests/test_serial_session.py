"""SerialSession（L4 串口设备会话）测试：内存管道 + 模拟设备，不依赖真实串口。

模拟设备行为对齐生成代码 orpheus_control_message 语义：
CALL 写（有 payload）/读（无 payload）→ RESPONSE；CUSTOM/只读拒写 → ERROR flag；
可注入丢帧（测试超时重发）与主动 NOTIFICATION（探针上行）。
"""
from __future__ import annotations

import queue
import struct
import threading
import time

import pytest

from orpheus_core.bridge import (
    AsyncFileLogSink,
    BridgeCapabilities,
    BridgeSession,
    DuplexMode,
    OlinkCodec,
)
from orpheus_core.bridge.identity import fnv1a64, wire_map_entries
from orpheus_core.link import message, olink
from orpheus_core.server.serial_session import SerialSession

# 模拟设备的 id_map（对齐 compiler 产出形状：kind/form 大写字符串）
GAIN_ID = 0x00040002
RMS_ID = 0x20040003
COEFS_ID = 0x10050008
INTEGER_BULK_ID = 0x10050009
ID_MAP = [
    {"id": GAIN_ID, "node": "front__trim", "key": "gain_db", "kind": "RTC",
     "form": "SCALAR", "type": "float", "count": 1, "name": "增益"},
    {"id": RMS_ID, "node": "front__mon", "key": "rms", "kind": "PROBE",
     "form": "SCALAR", "type": "float", "count": 1, "name": "电平"},
    {"id": COEFS_ID, "node": "front__eq__bq", "key": "bq0.coefs", "kind": "TUNE",
     "form": "BULK", "type": "float", "count": 5, "name": "系数"},
    {"id": INTEGER_BULK_ID, "node": "delay", "key": "delays_i32", "kind": "TUNE",
     "form": "BULK", "type": "int", "count": 3, "name": "整数样本延迟"},
]
ID_MAP_HASH = fnv1a64(b"".join(
    struct.pack("<8I", *entry) for entry in wire_map_entries(ID_MAP)
))


class PipeTransport:
    """会话侧传输：write 进设备 decoder，设备应答进 rx 队列供 read。"""

    def __init__(self):
        self.rx: queue.Queue[bytes] = queue.Queue()
        self.on_write = None  # 设备侧回调
        self.closed = False

    def write(self, data: bytes) -> int:
        if self.on_write:
            self.on_write(data)
        return len(data)

    def read(self, n: int) -> bytes:  # noqa: ARG002
        try:
            return self.rx.get(timeout=0.05)
        except queue.Empty:
            return b""

    def close(self) -> None:
        self.closed = True


class BlockingWriteTransport(PipeTransport):
    """放大并发发送窗口，检测两个编码帧是否同时进入 Transport。"""

    def __init__(self):
        super().__init__()
        self._write_guard = threading.Lock()
        self.overlapped_writes = 0

    def write(self, data: bytes) -> int:
        if not self._write_guard.acquire(blocking=False):
            self.overlapped_writes += 1
            self._write_guard.acquire()
        try:
            time.sleep(0.03)
            return super().write(data)
        finally:
            self._write_guard.release()


class FakeDevice:
    """极简生成代码侧：id->4 字节标量 / bulk 数组，CALL→RESPONSE。"""

    def __init__(self, transport: PipeTransport):
        self.t = transport
        self.decoder = olink.Decoder()
        self._lock = threading.Lock()
        self.scalars = {GAIN_ID: struct.pack("<f", 0.0)}
        self.probes = {RMS_ID: struct.pack("<f", 0.0)}
        self.bulks = {COEFS_ID: [1.0, 0.0, 0.0, 0.0, 0.0], INTEGER_BULK_ID: [0, 0, 0]}
        self.drop_next = 0  # 丢弃接下来 N 个 CALL（模拟线路丢帧）
        self.response_delay = 0.0
        self.inflight = 0
        self.max_inflight = 0
        transport.on_write = self._on_bytes

    def _on_bytes(self, data: bytes) -> None:
        with self._lock:
            responses = [self._handle(frame) for frame in self.decoder.feed(data)]
        for response in responses:
            if response is None:
                continue
            with self._lock:
                self.inflight += 1
                self.max_inflight = max(self.max_inflight, self.inflight)

            def send_response(frame=response):
                self.t.rx.put(olink.encode(frame))
                with self._lock:
                    self.inflight -= 1

            if self.response_delay > 0:
                threading.Timer(self.response_delay, send_response).start()
            else:
                send_response()

    def _handle(self, frame: bytes) -> bytes | None:
        msg = message.parse_frame(frame)
        if self.drop_next > 0:
            self.drop_next -= 1
            return None
        route, cid, payload = msg["route"], msg["call_id"], msg["payload"]
        write = len(payload) > 0
        error = False
        resp_payload = b""
        if route == message.ROUTE_HELLO:
            resp_payload = struct.pack(
                "<6I", message.BRIDGE_PROTOCOL_VERSION, 4,
                message.CAP_HALF_DUPLEX | message.CAP_MAP | message.CAP_STOP,
                4100, 3, 0,
            )
        elif route == message.ROUTE_IDENTITY:
            resp_payload = struct.pack(
                "<3Q4I", 0x11, 0x22, ID_MAP_HASH, 48000, 128, len(ID_MAP),
                message.IDENTITY_WRITABLE,
            )
        elif route == message.ROUTE_MAP:
            entries = wire_map_entries(ID_MAP)
            resp_payload = struct.pack("<4I", 0, len(entries), len(entries), 0)
            resp_payload += b"".join(struct.pack("<8I", *entry) for entry in entries)
        elif route == message.ROUTE_STATS:
            resp_payload = struct.pack("<4Q", 1, 0, 0, 0)
        elif route == message.ROUTE_STOP:
            resp_payload = b""
        elif route in self.scalars:
            if write:
                self.scalars[route] = payload[:4]
            else:
                resp_payload = self.scalars[route]
        elif route in self.bulks:
            element = "i" if route == INTEGER_BULK_ID else "f"
            if write:
                n = len(payload) // 4
                vals = list(struct.unpack(f"<{n}{element}", payload))
                if n > len(self.bulks[route]):
                    error = True
                else:
                    self.bulks[route][:n] = vals
            else:
                resp_payload = struct.pack(f"<{len(self.bulks[route])}{element}", *self.bulks[route])
        elif route == RMS_ID:
            if write:
                error = True
            else:
                resp_payload = self.probes[route]
        else:
            error = True
        flags = message.FLAG_ERROR if error else 0
        return message.make_frame(route, cid, message.RESPONSE, resp_payload, flags)

    def emit_probe(self, value: float) -> None:
        frame = message.make_frame(RMS_ID, 0, message.NOTIFICATION, struct.pack("<f", value))
        self.t.rx.put(olink.encode(frame))


@pytest.fixture()
def session():
    t = PipeTransport()
    dev = FakeDevice(t)
    s = SerialSession(t, ID_MAP, call_timeout=0.15, call_retries=1)
    s.connect(expected_id_map_hash=ID_MAP_HASH, expected_graph_hash=0x11)
    yield s, dev
    s.close()


def test_write_then_read_scalar(session):
    s, dev = session
    s.write_id(GAIN_ID, -6.0)
    assert struct.unpack("<f", dev.scalars[GAIN_ID])[0] == pytest.approx(-6.0)
    assert s.read_id(GAIN_ID) == pytest.approx(-6.0)


def test_set_parameter_by_node_key(session):
    s, dev = session
    s.set_parameter("front__trim", "gain_db", 3.5)
    assert struct.unpack("<f", dev.scalars[GAIN_ID])[0] == pytest.approx(3.5)


def test_set_parameter_rejects_probe(session):
    s, _ = session
    with pytest.raises(RuntimeError, match="只读"):
        s.set_parameter("front__mon", "rms", 1.0)


def test_bulk_write_read(session):
    s, dev = session
    s.write_bulk("front__eq__bq", "bq0.coefs", [1.0, 2.0, 3.0, 4.0, 5.0])
    assert dev.bulks[COEFS_ID] == [1.0, 2.0, 3.0, 4.0, 5.0]
    assert s.read_bulk(node="front__eq__bq", key="bq0.coefs") == [1.0, 2.0, 3.0, 4.0, 5.0]
    assert s.read_bulk(data_id=COEFS_ID) == [1.0, 2.0, 3.0, 4.0, 5.0]


def test_integer_bulk_preserves_signed_words_and_exact_integer_values(session):
    s, dev = session
    expected = [-(2**31), 2**24 + 1, 2**31 - 1]
    s.write_bulk("delay", "delays_i32", expected)
    assert dev.bulks[INTEGER_BULK_ID] == expected
    for result in (s.read_bulk(data_id=INTEGER_BULK_ID),
                   s.read_bulk(node="delay", key="delays_i32")):
        assert result == expected and all(type(value) is int for value in result)
    s.write_bulk_id(INTEGER_BULK_ID, [17])
    assert s.read_bulk(data_id=INTEGER_BULK_ID) == [17, *expected[1:]]


@pytest.mark.parametrize("values", [[1.5], [1.0], [True], ["1"], [2**31], [-(2**31)-1],
                                    [], [0, 1, 2, 3]])
def test_integer_bulk_rejects_invalid_values_without_writing(session, values):
    s, dev = session
    before = list(dev.bulks[INTEGER_BULK_ID])
    with pytest.raises(RuntimeError):
        s.write_bulk_id(INTEGER_BULK_ID, values)
    assert dev.bulks[INTEGER_BULK_ID] == before


def test_bulk_requires_known_array_type_and_preserves_rest_integer_values(session):
    from orpheus_core.server.app import RtBulkRequest, RtWriteBulkRequest

    s, _ = session
    expected = [-(2**31), 2**24 + 1, 2**31 - 1]
    requests = [
        RtBulkRequest(node="delay", key="delays_i32", values=expected),
        RtWriteBulkRequest(id=INTEGER_BULK_ID, values=expected),
    ]
    for request in requests:
        assert request.values == expected and all(type(value) is int for value in request.values)
        s.write_bulk_id(INTEGER_BULK_ID, request.values)
        assert s.read_bulk(data_id=INTEGER_BULK_ID) == expected
    for data_id in (GAIN_ID, 0x12345678):
        with pytest.raises(RuntimeError):
            s.write_bulk_id(data_id, [1])
        with pytest.raises(RuntimeError):
            s.read_bulk(data_id=data_id)


def test_bulk_codec_rejects_malformed_and_unsupported_payloads():
    with pytest.raises(RuntimeError, match="整数倍"):
        message.decode_bulk("int", b"\x00\x01\x02")
    with pytest.raises(RuntimeError, match="不支持"):
        message.decode_bulk("bool", b"\x00\x00\x00\x00")
    with pytest.raises(RuntimeError, match="不支持"):
        message.encode_bulk("string", [1])
    assert message.decode_bulk("float", struct.pack("<2f", 0.25, -0.5)) == [0.25, -0.5]


def test_msg_passthrough_call_id_match(session):
    s, _ = session
    frame = message.make_call(GAIN_ID, 0x1234, struct.pack("<f", -1.0))
    rsp_hex = s.msg(frame.hex(), 0x1234)
    rsp = message.parse_frame(bytes.fromhex(rsp_hex))
    assert rsp["type"] == message.RESPONSE and rsp["call_id"] == 0x1234
    assert rsp["route"] == GAIN_ID and not rsp["error"]


def test_half_duplex_rejects_unsolicited_notification(session):
    s, dev = session
    dev.emit_probe(0.432)
    deadline = time.time() + 1.0
    while time.time() < deadline:
        if any("未协商" in line for line in s.snapshot()["logs"]):
            break
        time.sleep(0.02)
    assert "front__mon" not in s.snapshot()["probes"]


def test_full_duplex_accepts_unsolicited_notification():
    transport = PipeTransport()
    device = FakeDevice(transport)
    bridge = BridgeSession(
        transport,
        OlinkCodec(),
        ID_MAP,
        capabilities=BridgeCapabilities(
            duplex=DuplexMode.FULL,
            unsolicited=True,
            pipelined_calls=True,
        ),
    )
    try:
        device.emit_probe(0.432)
        deadline = time.time() + 1.0
        while time.time() < deadline:
            value = bridge.snapshot()["probes"].get("front__mon", {}).get("rms")
            if value is not None:
                break
            time.sleep(0.02)
        assert bridge.snapshot()["probes"]["front__mon"]["rms"] == pytest.approx(0.432)
    finally:
        bridge.close()


def test_half_duplex_polls_observations(session):
    bridge, device = session
    device.probes[RMS_ID] = struct.pack("<f", 0.625)
    assert bridge.poll_observations() == 1
    assert bridge.snapshot()["probes"]["front__mon"]["rms"] == pytest.approx(0.625)


def test_probe_read_generation_and_stale_failure(session):
    bridge, device = session
    device.probes[RMS_ID] = struct.pack("<f", 0.625)
    assert bridge.poll_observations() == 1
    first = bridge.snapshot()['probe_meta']['front__mon']['rms']
    same = bridge.snapshot()['probe_meta']['front__mon']['rms']
    assert same['generation'] == first['generation'] and same['age_ms'] >= first['age_ms']
    assert not first['stale'] and first['error'] is None
    bridge._handle_notification({'route':RMS_ID, 'payload':b''})
    stale=bridge.snapshot()
    assert stale['probes']['front__mon']['rms'] == pytest.approx(.625)
    meta=stale['probe_meta']['front__mon']['rms']
    assert meta['stale'] and meta['generation']==first['generation'] and meta['error']
    bridge.poll_observations()
    new=bridge.snapshot()['probe_meta']['front__mon']['rms']
    assert new['generation'] > first['generation'] and not new['stale'] and new['error'] is None


def test_unmatched_response_is_logged_without_blocking(session):
    s, dev = session
    frame = message.make_frame(GAIN_ID, 0x7777, message.RESPONSE)
    dev.t.rx.put(olink.encode(frame))
    deadline = time.time() + 1.0
    while time.time() < deadline:
        if any("无匹配" in line for line in s.snapshot()["logs"]):
            break
        time.sleep(0.02)
    assert any("call_id=30583" in line for line in s.snapshot()["logs"])


def test_timeout_retry_succeeds(session):
    s, dev = session
    dev.drop_next = 1  # 第一帧丢失，重发应成功
    assert s.read_id(GAIN_ID) == pytest.approx(0.0)
    assert any("重发" in line for line in s.snapshot()["logs"])


def test_timeout_exhausted_raises(session):
    s, dev = session
    dev.drop_next = 99
    with pytest.raises(RuntimeError, match="无响应"):
        s.read_id(GAIN_ID)


def test_device_error_flag_raises(session):
    s, _ = session
    with pytest.raises(RuntimeError, match="ERROR"):
        s.write_id(RMS_ID, 1.0)  # PROBE 拒写


def test_resolve_and_map_local(session):
    s, _ = session
    r = s.resolve(GAIN_ID)
    assert r["kind"] == "RTC" and r["node"] == "front__trim" and r["base"] == "endpoint"
    assert len(s.map_all()) == len(ID_MAP)
    with pytest.raises(RuntimeError, match="未知数据 ID"):
        s.resolve(0x7FFFFFFF)


def test_snapshot_shape(session):
    s, _ = session
    snap = s.snapshot()
    assert set(snap) == {"running", "exit_code", "started_at", "logs", "probes", "probe_meta", "bridge",
                         "faults", "fault_ready", "fault_supported", "fault_query_error", "endpoint_faulted",
                         "session_id", "fault_final_complete", "fault_final_error",
                         "log_start_seq", "log_end_seq"}
    assert snap["log_start_seq"] >= 0
    assert snap["log_end_seq"] - snap["log_start_seq"] == len(snap["logs"])
    assert snap["faults"] == [] and not snap["fault_ready"]
    assert not snap["fault_supported"] and snap["fault_query_error"] is None
    assert snap["running"] is True and snap["exit_code"] is None
    assert snap["bridge"]["duplex"] == "half"
    assert snap["bridge"]["pipelined_calls"] is False
    s.stop()
    assert s.snapshot()["running"] is False


@pytest.mark.parametrize(
    ("capabilities", "expected_max_inflight"),
    [
        (BridgeCapabilities(), 1),
        (
            BridgeCapabilities(
                duplex=DuplexMode.FULL,
                unsolicited=True,
                pipelined_calls=True,
            ),
            2,
        ),
    ],
)
def test_duplex_capability_controls_call_pipelining(capabilities, expected_max_inflight):
    transport = PipeTransport()
    device = FakeDevice(transport)
    device.response_delay = 0.08
    bridge = BridgeSession(
        transport,
        OlinkCodec(),
        ID_MAP,
        capabilities=capabilities,
        call_timeout=0.5,
    )
    results: list[float] = []
    threads = [threading.Thread(target=lambda: results.append(bridge.read_id(GAIN_ID)))
               for _ in range(2)]
    try:
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        assert results == [pytest.approx(0.0), pytest.approx(0.0)]
        assert device.max_inflight == expected_max_inflight
    finally:
        bridge.close()


def test_half_duplex_rejects_pipelined_calls():
    with pytest.raises(ValueError, match="全双工"):
        BridgeCapabilities(duplex=DuplexMode.HALF, pipelined_calls=True)
    with pytest.raises(ValueError, match="全双工"):
        BridgeCapabilities(duplex=DuplexMode.HALF, unsolicited=True)


def test_full_duplex_serializes_frames_on_byte_transport():
    transport = BlockingWriteTransport()
    device = FakeDevice(transport)
    bridge = BridgeSession(
        transport,
        OlinkCodec(),
        ID_MAP,
        capabilities=BridgeCapabilities(
            duplex=DuplexMode.FULL,
            pipelined_calls=True,
        ),
    )
    threads = [threading.Thread(target=bridge.read_id, args=(GAIN_ID,)) for _ in range(2)]
    try:
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        assert transport.overlapped_writes == 0
        assert device.max_inflight >= 1
    finally:
        bridge.close()


def test_async_file_log_sink(tmp_path):
    path = tmp_path / "runtime.log"
    sink = AsyncFileLogSink(path, capacity=4)
    assert sink.emit("LOG runtime ready")
    assert sink.emit("LOG runtime stopped")
    sink.close()
    assert path.read_text(encoding="utf-8").splitlines() == [
        "LOG runtime ready",
        "LOG runtime stopped",
    ]
    assert sink.stats()["written"] == 2


# ------------------------------------------------------------------ REST 端点


def test_link_ports_endpoint_shape():
    from editor_client import EditorClient as TestClient
    from orpheus_core.server.app import create_app
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    with TestClient(create_app(root)) as client:
        r = client.get("/api/link/ports")
        assert r.status_code == 200
        body = r.json()
        assert "ports" in body
        for p in body["ports"]:
            assert set(p) == {"device", "description", "hwid"}


def test_rt_start_serial_requires_port():
    import uuid
    from editor_client import EditorClient as TestClient
    from orpheus_core.server.app import create_app
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    name = f"ser_{uuid.uuid4().hex[:8]}"
    with TestClient(create_app(root)) as client:
        try:
            assert client.post("/api/projects", json={"name": name}).status_code == 201
            r = client.post(f"/api/projects/{name}/rt/start", json={"target": "serial"})
            assert r.status_code == 400 and "port" in r.json()["detail"]
        finally:
            client.delete(f"/api/projects/{name}")


def test_public_parameter_alias_binding_is_frozen_and_checked():
    alias = {"node": "front", "key": "gain", "target_node": "front__trim",
             "target_key": "gain_db", "id": GAIN_ID, "writable": True}
    old = BridgeSession(PipeTransport(), OlinkCodec(), ID_MAP)
    current = BridgeSession(PipeTransport(), OlinkCodec(), ID_MAP)
    try:
        old.bind_parameter_aliases([])
        assert old._entry("front__trim", "gain_db")["id"] == GAIN_ID
        with pytest.raises(RuntimeError):
            old._entry("front", "gain")
        with pytest.raises(RuntimeError, match="already frozen"):
            old.bind_parameter_aliases([alias])
        with pytest.raises(RuntimeError, match="Data ID"):
            current.bind_parameter_aliases([{**alias, "id": RMS_ID}])
        with pytest.raises(RuntimeError, match="Ambiguous"):
            current.bind_parameter_aliases([alias, alias])
        with pytest.raises(RuntimeError, match="Ambiguous"):
            current.bind_parameter_aliases([{**alias, "node": "front__trim", "key": "gain_db"}])
        current.bind_parameter_aliases([alias, {**alias, "key": "read_only", "writable": False}])
        assert current._entry("front", "gain", writable=True) is current._entry("front__trim", "gain_db")
        assert current._entry("front", "read_only")["id"] == GAIN_ID
        with pytest.raises(RuntimeError, match="not hot writable"):
            current._entry("front", "read_only", writable=True)
    finally:
        old.close()
        current.close()
