"""统一 BridgeSession：半双工基线与全双工能力升级。"""

from __future__ import annotations

import json
import secrets
import math
import struct
import threading
import time
from collections import deque
from contextlib import nullcontext
from dataclasses import dataclass
from enum import Enum
from typing import Any

from orpheus_core.bridge.codec import FrameCodec
from orpheus_core.bridge.log_sink import LogSink, NullLogSink
from orpheus_core.bridge.transport import ByteTransport
from orpheus_core.link import message

MAX_LOG_LINES = 500
# A UI observation is best effort; do not queue a live snapshot for 30 s
# when its task has stopped or no longer reaches a publication boundary.
LIVE_PROBE_BULK_TIMEOUT = 0.25


class DuplexMode(str, Enum):
    HALF = "half"
    FULL = "full"


@dataclass(frozen=True)
class BridgeCapabilities:
    """协商后的会话能力；半双工且单 outstanding CALL 是最低基线。"""

    duplex: DuplexMode = DuplexMode.HALF
    unsolicited: bool = False
    pipelined_calls: bool = False
    flow_control: bool = False
    max_frame: int = 8 + 1023 * 4
    bulk_fragment: bool = False

    def __post_init__(self) -> None:
        if self.max_frame < 8:
            raise ValueError("Bridge max_frame 不能小于消息头长度")
        if self.unsolicited and self.duplex is not DuplexMode.FULL:
            raise ValueError("主动 NOTIFICATION 需要全双工 Transport")
        if self.pipelined_calls and self.duplex is not DuplexMode.FULL:
            raise ValueError("流水化 CALL 需要全双工 Transport")


class BridgeSession:
    """与 Transport/Codec 解耦的统一主机侧访问会话。"""

    def __init__(
        self,
        transport: ByteTransport,
        codec: FrameCodec,
        id_map: list[dict[str, Any]],
        *,
        capabilities: BridgeCapabilities | None = None,
        call_timeout: float = 0.3,
        call_retries: int = 2,
        read_chunk: int = 4096,
        log_sink: LogSink | None = None,
        probe_interval: float = 0.0,
        bulk_timeout: float = 30.0,
    ):
        if not math.isfinite(bulk_timeout) or bulk_timeout <= 0:
            raise ValueError("BULK 分片等待超时必须为有限正数")
        self.transport = transport
        self.codec = codec
        self.capabilities = capabilities or BridgeCapabilities()
        self._id_map = list(id_map)
        self._by_id = {entry["id"]: entry for entry in self._id_map}
        self._by_node_key = {
            (entry["node"], entry["key"]): entry for entry in self._id_map
        }
        self._parameter_aliases: dict[tuple[str, str], tuple[dict[str, Any] | None, bool]] = {}
        self._parameter_aliases_bound = False
        self.call_timeout = call_timeout
        self.call_retries = call_retries
        self.bulk_timeout = bulk_timeout
        self._read_chunk = read_chunk
        self._log_sink = log_sink or NullLogSink()
        self._probe_interval = max(0.0, probe_interval)

        self.started_at = time.time()
        self._logs: deque[str] = deque(maxlen=MAX_LOG_LINES)
        self._log_end_seq = 0
        self._probes: dict[str, dict[str, Any]] = {}
        self._probe_meta: dict[str, dict[str, Any]] = {}
        self._probe_generation = 0
        self._faults: list[dict[str, Any]] = []
        self._fault_error: str | None = None
        self._fault_names: list[str] | None = None
        self._faults_ready = False
        self._fault_refresh_lock = threading.RLock()
        self._final_capture_lock = threading.Lock()
        self._final_snapshot_attempted = False
        self._fault_final_complete: bool | None = None
        self._fault_final_error: str | None = None
        self._stopping = False
        self._hot_tuning_uncertain = False
        self.session_id = secrets.token_urlsafe(24)
        self._pending: dict[int, bytes] = {}
        self._inflight: set[int] = set()
        self._condition = threading.Condition()
        self._call_lock = threading.Lock()
        self._call_id_lock = threading.Lock()
        self._transport_write_lock = threading.Lock()
        self._call_sequence = 0
        self._transfer_sequence = 0
        self._closed = threading.Event()
        self._probe_stop = threading.Event()
        self._link_errors = 0
        self.hello: dict[str, Any] | None = None
        self.identity: dict[str, Any] | None = None
        self.identity_verified = False
        self._reader = threading.Thread(target=self._read_loop, daemon=True)
        self._log(
            f"Bridge 会话已建立：duplex={self.capabilities.duplex.value}, "
            f"pipelined_calls={int(self.capabilities.pipelined_calls)}"
        )
        self._reader.start()
        self._probe_thread: threading.Thread | None = None

    def _append_log(self, line: str) -> None:
        # One session-local receive-order ring, shared with native stderr.
        # Sequence numbers identify occurrences, not unique message strings.
        with self._condition:
            self._logs.append(line)
            self._log_end_seq += 1

    def _log(self, line: str) -> None:
        self._append_log(line)
        self._log_sink.emit(line)

    @property
    def running(self) -> bool:
        transport_running = getattr(self.transport, "running", True)
        return not self._closed.is_set() and bool(transport_running)

    def close(self) -> None:
        if self._closed.is_set():
            return
        self._probe_stop.set()
        self._closed.set()
        try:
            self.transport.close()
        finally:
            with self._condition:
                self._condition.notify_all()
            self._reader.join(timeout=max(self.call_timeout * 2, 0.2))
            if self._probe_thread is not None:
                self._probe_thread.join(timeout=max(self.call_timeout * 2, 0.2))
            self._log_sink.close()

    def stop(self, timeout: float = 3.0) -> None:  # noqa: ARG002
        self._capture_final_faults(timeout)
        if self.running and self.hello is not None:
            try:
                self.stop_endpoint()
            except Exception as exc:
                self._log(f"Bridge STOP 失败，关闭 Transport: {exc}")
        self.close()

    def _capture_final_faults(self, timeout: float = 3.0) -> None:
        """先关闭处理入口并等待在途调用完成；不支持/失败保留旧地图并标记。"""
        with self._final_capture_lock:
            if self._final_snapshot_attempted:
                return
            self._final_snapshot_attempted = True
            self._stopping = True
            self._probe_stop.set()
            try:
                if not self.running or not self.hello or not self.hello["capabilities"] & message.CAP_FAULTS:
                    raise RuntimeError("端点未提供可读取的最终错误地图")
                if not self.identity_verified:
                    raise RuntimeError("图身份尚未核对或不匹配，无法取得本工程最终快照")
                with self._fault_refresh_lock:
                    if self.hello["capabilities"] & message.CAP_QUIESCE:
                        response = self.call(message.ROUTE_EXECUTION, struct.pack("<I", 1))
                        self._check_ok(response, "QUIESCE")
                    else:
                        # 旧端点若已完成批处理或初始化失败，也已没有在途处理。
                        if self.execution_state() not in (1, 2):
                            raise RuntimeError("端点不支持停止处理后保留诊断连接")
                    deadline = time.monotonic() + timeout
                    while self.execution_state() not in (1, 2, 3):
                        if time.monotonic() >= deadline:
                            raise RuntimeError("等待处理边界停止超时")
                        time.sleep(0.005)
                    self.poll_faults()
                    with self._condition:
                        self._fault_final_complete = True
                        self._fault_final_error = None
            except Exception as exc:
                with self._condition:
                    self._fault_final_complete = False
                    self._fault_final_error = str(exc)
                self._log(f"最终错误记录不完整，保留已见状态：{exc}")

    def _read_loop(self) -> None:
        while not self._closed.is_set():
            try:
                data = self.transport.read(self._read_chunk)
            except Exception as exc:
                if self._closed.is_set():
                    break
                self._link_errors += 1
                self._log(f"Bridge 读取错误: {exc}")
                time.sleep(0.2)
                continue
            if not data:
                if not self.running:
                    with self._condition:
                        self._condition.notify_all()
                    return
                continue
            for frame in self.codec.feed(data):
                try:
                    self._dispatch(frame)
                except Exception as exc:
                    self._link_errors += 1
                    self._log(f"Bridge 帧分发错误: {exc}")

    def _poll_loop(self) -> None:
        while not self._probe_stop.wait(self._probe_interval):
            if not self.running:
                return
            self.poll_observations()

    def _dispatch(self, frame: bytes) -> None:
        parsed = message.parse_frame(frame)
        if parsed["type"] == message.RESPONSE:
            call_id = parsed["call_id"]
            unmatched = False
            with self._condition:
                if call_id not in self._inflight:
                    unmatched = True
                else:
                    self._pending[call_id] = frame
                    self._condition.notify_all()
            if unmatched:
                self._log(f"忽略无匹配 CALL 的 RESPONSE call_id={call_id}")
        elif parsed["type"] == message.NOTIFICATION:
            if not self.capabilities.unsolicited:
                self._log(
                    "忽略未协商的主动 NOTIFICATION "
                    f"route=0x{parsed['route']:08x}"
                )
                return
            self._handle_notification(parsed)
        else:
            self._log(
                f"忽略非预期帧 type={parsed['type']} route=0x{parsed['route']:08x}"
            )

    def _probe_success(self, node, key, value):
        with self._condition:
            self._probe_generation += 1
            self._probes.setdefault(node, {})[key] = value
            self._probe_meta.setdefault(node, {})[key] = {
                "generation": self._probe_generation, "received": time.monotonic(),
                "stale": False, "error": None,
            }

    def _probe_failed(self, node, key, exc):
        with self._condition:
            meta = self._probe_meta.setdefault(node, {}).setdefault(
                key, {"generation": None, "received": None})
            meta.update(stale=True, error=str(exc)[:512])

    def _handle_notification(self, parsed: dict[str, Any]) -> None:
        entry = self._by_id.get(parsed["route"])
        if entry is None or entry["kind"] != "PROBE":
            self._log(f"未知 NOTIFICATION route=0x{parsed['route']:08x}")
            return
        payload = parsed["payload"]
        try:
            if entry["form"] == "BULK" or entry.get("count", 1) > 1:
                count = entry.get("count", 1)
                if len(payload) != count * 4:
                    raise ValueError("Probe payload length does not match declared shape")
                dtype = "i" if entry["type"] == "int" else "f"
                value = list(struct.unpack(f"<{count}{dtype}", payload))
            else:
                value = message.decode_scalar(entry["type"], payload)
                if entry["type"] == "string":
                    try:
                        value = json.loads(value)
                    except json.JSONDecodeError:
                        pass
        except (ValueError, struct.error, IndexError) as exc:
            self._probe_failed(entry["node"], entry["key"], exc)
            self._log(f"探针帧 payload 长度异常: 0x{parsed['route']:08x}")
            return
        self._probe_success(entry["node"], entry["key"], value)

    def poll_observations(self, *, include_bulk: bool = True, live_bulk: bool = True) -> int:
        """串行读取 Probe，离线录制结束后可跳过需要下一块边界的 BULK。"""
        updated = 0
        if self.identity_verified and self.hello and self.hello["capabilities"] & message.CAP_HOST_AUDIO:
            try:
                response = self.call(message.ROUTE_HOST_AUDIO)
                self._check_ok(response, "HOST AUDIO")
                status = message.decode_host_audio(response["payload"])
                self._probe_success("__host__", "rb", status)
                updated += 1
            except (RuntimeError, ValueError, struct.error) as exc:
                self._probe_failed("__host__", "rb", exc)
                # A failed sample must never retain a stale water level as live.
                with self._condition:
                    self._probes.pop("__host__", None)
        if self.hello and self.hello["capabilities"] & message.CAP_FAULTS:
            try:
                self.poll_faults()
            except (RuntimeError, ValueError, struct.error) as exc:
                with self._condition:
                    self._fault_error = str(exc)
        # Even a probe that fits one frame is a concurrently changing array.
        # Native peers that implement fragments can take its snapshot on the
        # owning task boundary. Completed/quiesced peers are no longer changing
        # and must not wait for a boundary that will never occur.
        has_bulk_probe = include_bulk and any(e["kind"] == "PROBE" and e["form"] == "BULK"
                                               for e in self._id_map)
        live_snapshot = live_bulk and has_bulk_probe and self.capabilities.bulk_fragment
        if live_snapshot and self.hello and self.hello["capabilities"] & message.CAP_QUIESCE:
            try:
                live_snapshot = self.execution_state(timeout=LIVE_PROBE_BULK_TIMEOUT, retries=0) == 0
            except RuntimeError:
                # Keep the safe bounded snapshot path if status is unavailable.
                pass
        for entry in self._id_map:
            if self._stopping and live_bulk:
                break
            if entry["kind"] != "PROBE" or not self.running:
                continue
            try:
                if entry["form"] == "BULK":
                    if not include_bulk:
                        continue
                    if (not live_snapshot and self.capabilities.bulk_fragment
                            and entry["count"] * 4 + 8 > min(self.capabilities.max_frame, 4100)):
                        # No boundary is available for a large finalized probe.
                        # The legacy one-frame route cannot carry it.
                        continue
                    deadline = (time.monotonic() + min(self.bulk_timeout, LIVE_PROBE_BULK_TIMEOUT)
                                if live_snapshot else None)
                    value = self.read_bulk(data_id=entry["id"], snapshot=live_snapshot, deadline=deadline)
                    self._probe_success(entry["node"], entry["key"], value)
                    updated += 1
                    continue
                response = self.call(entry["id"])
                self._check_ok(response, f"POLL 0x{entry['id']:08x}")
                parsed = {
                    "route": entry["id"],
                    "payload": response["payload"],
                }
                self._handle_notification(parsed)
                updated += 1
            except (RuntimeError, ValueError, struct.error, IndexError) as exc:
                self._probe_failed(entry["node"], entry["key"], exc)
                self._log(f"Probe 轮询失败 0x{entry['id']:08x}: {exc}")
        return updated

    def poll_faults(self) -> list[dict[str, Any]]:
        # 串行化整次刷新，而非单个 CALL，防止旧分页在新快照之后提交。
        with self._fault_refresh_lock:
            try:
                return self._poll_faults()
            except Exception as exc:
                with self._condition:
                    self._fault_error = str(exc)
                raise

    def _poll_faults(self) -> list[dict[str, Any]]:
        """所有端点统一分页查询；只在身份匹配时绑定到本工程实例。"""
        if not self.identity_verified:
            raise RuntimeError("Bridge 图身份不匹配，不能映射组件错误")
        if self._fault_names is None:
            names = []
            while True:
                response = self.call(message.ROUTE_FAULT_NAMES, struct.pack("<2I", len(names), 64))
                self._check_ok(response, "FAULT NAMES")
                page = message.decode_fault_names(response["payload"])
                if page["start"] != len(names):
                    raise RuntimeError("实例名称分页起点不匹配")
                names.extend(page["names"])
                if len(names) == page["total"]:
                    break
                if not page["names"]:
                    raise RuntimeError("实例名称分页没有前进")
            self._fault_names = names
        # 稀疏传输仍能重建全图：从未出错的记录视为零，历史错误不被省略。
        entries = [{"index": index, "instance_index": index, "node": name,
                    "flags": 0, "last_flags": 0, "code": 0, "count": 0,
                    "generation": 0, "frame_index": 0, "epoch": 0}
                   for index, name in enumerate(self._fault_names)]
        start = 0
        while True:
            response = self.call(message.ROUTE_FAULTS, struct.pack("<2I", start, 64 | message.FAULT_SPARSE))
            self._check_ok(response, "FAULTS")
            page = message.decode_fault_page(response["payload"])
            if page["start"] != start or page["total"] != len(entries):
                raise RuntimeError("错误地图分页范围与实例名称不匹配")
            previous = start-1
            for entry in page["entries"]:
                index = entry["instance_index"]
                if index <= previous or index >= page["next"]:
                    raise RuntimeError("错误地图实例索引不匹配")
                previous = index
                entry["index"] = index
                entry["node"] = self._fault_names[index]
                entries[index] = entry
            start = page["next"]
            if start == page["total"]:
                break
            if start <= page["start"]:
                raise RuntimeError("错误地图分页没有前进")
        with self._condition:
            self._faults=entries
            self._faults_ready=True
            self._fault_error=None
        return entries

    def _resource_call(self, fingerprint: str, data_id: int, offset: int, size: int,
                       data: bytes | None = None) -> bytes:
        if not self.identity_verified or not self.hello or not self.hello["capabilities"] & message.CAP_RESOURCES:
            raise RuntimeError("资源访问需要已验证的工程和 v2 资源端点")
        if data is not None:
            self._require_write_access()
        if (len(fingerprint) != 64 or any(c not in "0123456789abcdef" for c in fingerprint)
                or not 0 <= data_id < 0x30000000 or not 0 <= offset <= 0xffffffff
                or not 0 < size <= min(4100, self.capabilities.max_frame) - (88 if data is not None else 8)):
            raise ValueError("资源指纹、编号或单帧访问范围无效")
        payload = fingerprint.encode("ascii") + struct.pack("<4I", data_id, offset, size, int(data is not None))
        reply = self.call(message.ROUTE_RESOURCES, payload + (data or b""))
        self._check_ok(reply, "资源 v2（需执行结束或暂停且字典匹配）")
        if len(reply["payload"]) != (0 if data is not None else (size + 3) & ~3):
            raise RuntimeError("资源响应长度不匹配")
        return reply["payload"][:size]

    def read_resource(self, fingerprint: str, data_id: int, offset: int, size: int) -> bytes:
        """按目标字节布局读取一段，调用方选择单帧内的分片。"""
        return self._resource_call(fingerprint, data_id, offset, size)

    def write_resource(self, fingerprint: str, data_id: int, offset: int, data: bytes) -> None:
        """写入一个片段，不隐式提交多项事务。"""
        self._resource_call(fingerprint, data_id, offset, len(data), data)

    def execution_state(self, *, timeout: float | None = None, retries: int | None = None) -> int:
        options = {} if timeout is None and retries is None else {"timeout": timeout, "retries": retries}
        response=self.call(message.ROUTE_EXECUTION, **options)
        self._check_ok(response,"EXECUTION")
        if len(response["payload"])!=4: raise RuntimeError("执行状态长度无效")
        state=struct.unpack("<I",response["payload"])[0]
        if state>3: raise RuntimeError("执行状态值无效")
        return state

    def clear_fault(self,index: int,generation: int,mask: int = 0xFFFFFFFF,
                    *, session_id: str | None = None) -> None:
        """清除请求在所属执行流下次进入时生效；保留历史记录。"""
        with self._fault_refresh_lock:
            if session_id is not None and session_id != self.session_id:
                raise RuntimeError("运行会话已更换，请刷新错误地图后重试")
            self._require_write_access()
            response=self.call(message.ROUTE_FAULTS,struct.pack("<4I",index,generation,mask,0))
            self._check_ok(response,"FAULTS CLEAR")

    def _next_call_id(self) -> int:
        with self._call_id_lock:
            for _ in range(0xFFFF):
                self._call_sequence = (self._call_sequence + 1) & 0xFFFF
                if self._call_sequence == 0:
                    self._call_sequence = 1
                if self._call_sequence not in self._inflight:
                    return self._call_sequence
        raise RuntimeError("Bridge call_id 已耗尽")

    def _write_all(self, data: bytes) -> None:
        with self._transport_write_lock:
            offset = 0
            while offset < len(data):
                written = self.transport.write(data[offset:])
                if written <= 0:
                    raise RuntimeError("Bridge Transport 未能写入数据")
                offset += written

    def call(
        self,
        route: int,
        payload: bytes = b"",
        *,
        call_id: int | None = None,
        timeout: float | None = None,
        flags: int = 0,
        retries: int | None = None,
    ) -> dict[str, Any]:
        """发送 CALL 并等待匹配 RESPONSE；半双工基线串行化全部 CALL。"""
        if not self.running:
            raise RuntimeError("Bridge 会话已关闭")
        if 8 + ((len(payload) + 3) // 4) * 4 > min(self.capabilities.max_frame, 4100):
            raise RuntimeError("Bridge 消息超过协商的 max_frame")

        guard = nullcontext() if self.capabilities.pipelined_calls else self._call_lock
        with guard:
            call_id = call_id if call_id is not None else self._next_call_id()
            with self._condition:
                if call_id in self._inflight:
                    raise RuntimeError(f"Bridge call_id={call_id} 已在使用")
                self._inflight.add(call_id)
                self._pending.pop(call_id, None)
            try:
                frame = message.make_frame(route, call_id, message.CALL, payload, flags)
                wire = self.codec.encode(frame)
                attempts = (self.call_retries if retries is None else retries) + 1
                timeout_s = timeout if timeout is not None else self.call_timeout
                for attempt in range(attempts):
                    try:
                        self._write_all(wire)
                    except Exception as exc:
                        self._link_errors += 1
                        raise RuntimeError(f"Bridge 写入失败: {exc}") from exc
                    deadline = time.time() + timeout_s
                    with self._condition:
                        while True:
                            response = self._pending.pop(call_id, None)
                            if response is not None:
                                parsed = message.parse_frame(response)
                                if parsed["route"] != route:
                                    raise RuntimeError("Bridge RESPONSE route 与 CALL 不一致")
                                parsed["raw"] = response
                                return parsed
                            remaining = deadline - time.time()
                            if remaining <= 0 or not self.running:
                                break
                            self._condition.wait(remaining)
                    if attempt + 1 < attempts:
                        self._log(
                            f"CALL 0x{route:08x} 超时，重发"
                            f"（{attempt + 1}/{self.call_retries}）"
                        )
                self._link_errors += 1
                raise RuntimeError(
                    f"CALL 0x{route:08x} 无响应（{attempts} 次尝试）"
                )
            finally:
                with self._condition:
                    self._inflight.discard(call_id)
                    self._pending.pop(call_id, None)

    @staticmethod
    def _check_ok(parsed: dict[str, Any], operation: str) -> None:
        if parsed["error"]:
            raise RuntimeError(f"{operation} 被 Endpoint 拒绝（ERROR flag）")

    def bind_parameter_aliases(self, aliases: list[dict[str, Any]]) -> None:
        """Freeze host-side names from the exact compiled plan before adoption."""
        if self._parameter_aliases_bound:
            raise RuntimeError("Runtime parameter aliases are already frozen")
        resolved = {}
        for alias in aliases:
            origin = alias["node"], alias["key"]
            target = alias["target_node"], alias["target_key"]
            if origin in resolved or origin in self._by_node_key:
                raise RuntimeError(f"Ambiguous runtime parameter alias {origin}")
            entry = self._by_node_key.get(target)
            if alias["id"] != (entry["id"] if entry else None):
                raise RuntimeError(f"Runtime alias {origin} does not match registered Data ID")
            resolved[origin] = (entry, bool(alias["writable"] and entry and entry["kind"] == "RTC"))
        self._parameter_aliases = resolved
        self._parameter_aliases_bound = True

    def _entry(self, node: str, key: str, *, writable: bool = False) -> dict[str, Any]:
        address = node, key
        if address in self._parameter_aliases:
            entry, can_write = self._parameter_aliases[address]
            if entry is None:
                raise RuntimeError(f"Runtime alias {node}.{key} has no registered Data ID")
            if writable and not can_write:
                raise RuntimeError(f"Runtime alias {node}.{key} is not hot writable")
            return entry
        entry = self._by_node_key.get(address)
        if entry is None:
            raise RuntimeError(f"数据点不存在: {node}.{key}")
        return entry

    def connect(self, *, expected_id_map_hash: int | None = None,
                expected_graph_hash: int | None = None) -> dict[str, Any]:
        with self._fault_refresh_lock:
            return self._connect(expected_id_map_hash=expected_id_map_hash,
                                 expected_graph_hash=expected_graph_hash)

    def _connect(self, *, expected_id_map_hash: int | None,
                 expected_graph_hash: int | None) -> dict[str, Any]:
        """执行标准 HELLO/IDENTITY；hash 不一致时保持只读。"""
        with self._condition:
            self.identity_verified = False
            self._probes.pop("__host__", None)
            self.session_id = secrets.token_urlsafe(24)
            self._faults=[]
            self._faults_ready=False
            self._fault_names=None
        hello_response = self.call(message.ROUTE_HELLO)
        self._check_ok(hello_response, "HELLO")
        hello = message.decode_hello(hello_response["payload"])
        if hello["protocol_version"] != message.BRIDGE_PROTOCOL_VERSION:
            raise RuntimeError(
                f"Bridge 协议版本不匹配: endpoint={hello['protocol_version']} "
                f"host={message.BRIDGE_PROTOCOL_VERSION}"
            )
        capability_bits = hello["capabilities"]
        duplex = (
            DuplexMode.FULL
            if capability_bits & message.CAP_FULL_DUPLEX
            else DuplexMode.HALF
        )
        self.capabilities = BridgeCapabilities(
            duplex=duplex,
            unsolicited=bool(capability_bits & message.CAP_UNSOLICITED),
            pipelined_calls=bool(capability_bits & message.CAP_PIPELINED_CALLS),
            flow_control=bool(capability_bits & message.CAP_FLOW_CONTROL),
            max_frame=hello["max_message"],
            bulk_fragment=bool(capability_bits & message.CAP_BULK_FRAGMENT),
        )
        identity_response = self.call(message.ROUTE_IDENTITY)
        self._check_ok(identity_response, "IDENTITY")
        identity = message.decode_identity(identity_response["payload"])
        self.hello = hello
        self._fault_names=None
        self._faults_ready=False
        self._faults=[]
        self.identity = identity
        self.identity_verified = (
            expected_id_map_hash is not None and expected_graph_hash is not None
            and identity["id_map_hash"] == expected_id_map_hash
            and identity["graph_hash"] == expected_graph_hash
        )
        if (self._probe_thread is None and self._probe_interval > 0
                and (not self.capabilities.unsolicited or capability_bits & (message.CAP_FAULTS | message.CAP_HOST_AUDIO))):
            self._probe_thread = threading.Thread(target=self._poll_loop, daemon=True)
            self._probe_thread.start()
        return {"hello": hello, "identity": identity,
                "identity_verified": self.identity_verified}

    @property
    def hot_tuning_supported(self) -> bool:
        return bool(
            self.running and not self._stopping and not self._hot_tuning_uncertain
            and self.identity_verified and self.identity
            and self.identity["flags"] & message.IDENTITY_WRITABLE
            and self.hello and self.hello["capabilities"] & message.CAP_TUNING_HOT_APPLY
        )

    @property
    def hot_tuning_bulk_supported(self) -> bool:
        return bool(self.hot_tuning_supported and self.hello
                    and self.hello["capabilities"] & message.CAP_TUNING_HOT_BULK)

    def apply_hot_tuning(self, package_path: str, expected_entries: int, *, includes_bulk: bool = False) -> dict[str, Any]:
        """One non-retriable host transaction, never separate scalar/BULK writes."""
        self._require_write_access()
        if not self.hot_tuning_supported:
            raise RuntimeError("Host has no negotiated hot tuning capability")
        if includes_bulk and not self.hot_tuning_bulk_supported:
            raise RuntimeError("Host has no negotiated transactional BULK hot tuning capability")
        max_slots = message.HOT_MIXED_MAX_SLOTS if includes_bulk else message.HOT_SCALAR_MAX_SLOTS
        if type(expected_entries) is not int or not 1 <= expected_entries <= max_slots:
            raise ValueError("Invalid hot tuning slot count")
        payload = message.encode_hot_tuning_path(package_path)
        try:
            response = self.call(message.ROUTE_TUNING_HOT_APPLY, payload, timeout=20.0, retries=0)
            self._check_ok(response, "HOT TUNING")
            result = message.decode_hot_tuning_result(response["payload"])
            if result["written"] > expected_entries or (
                result["outcome"] == 0 and result["verified"] != expected_entries
            ):
                raise RuntimeError("Hot tuning result does not match the request")
            if result["outcome"] == 3:
                self._hot_tuning_uncertain = True
            return result
        except Exception:
            # The host may still be acting after a timeout or malformed response.
            # Never retry writes in this session; STOP is still available.
            self._hot_tuning_uncertain = True
            raise

    def _require_write_access(self) -> None:
        if getattr(self, "_hot_tuning_uncertain", False):
            raise RuntimeError("Hot tuning outcome uncertain; stop and restart the host before writing")
        if self._stopping or not self.running:
            raise RuntimeError("Bridge 会话已停止或正在停止，写操作已禁止")
        if self.identity is None:
            raise RuntimeError("Bridge 尚未完成 HELLO/IDENTITY")
        if not self.identity_verified:
            raise RuntimeError("Bridge 图或 id_map hash 不匹配或未核对，写操作已禁止")
        if not self.identity["flags"] & message.IDENTITY_WRITABLE:
            raise RuntimeError("Bridge Endpoint 为只读")

    def stop_endpoint(self) -> None:
        if self.hello is None:
            raise RuntimeError("Bridge 尚未完成 HELLO/IDENTITY")
        response = self.call(message.ROUTE_STOP)
        self._check_ok(response, "STOP")

    def bridge_stats(self) -> dict[str, int]:
        response = self.call(message.ROUTE_STATS)
        self._check_ok(response, "STATS")
        return message.decode_stats(response["payload"])

    def map_page(self, start: int = 0, limit: int = 0) -> dict[str, Any]:
        response = self.call(
            message.ROUTE_MAP, message.encode_map_request(start, limit))
        self._check_ok(response, "MAP")
        return message.decode_map_page(response["payload"])

    def set_parameter(self, node: str, param: str, value: Any) -> None:
        self._require_write_access()
        entry = self._entry(node, param, writable=True)
        if entry["kind"] in ("PROBE", "STATE"):
            raise RuntimeError(f"{node}.{param} 为只读（{entry['kind']}）")
        response = self.call(
            entry["id"], message.encode_scalar(entry["type"], value)
        )
        self._check_ok(response, f"SET {node}.{param}")

    def write_id(self, data_id: int, value: Any) -> None:
        self._require_write_access()
        entry = self._by_id.get(data_id)
        type_name = entry["type"] if entry else "float"
        response = self.call(data_id, message.encode_scalar(type_name, value))
        self._check_ok(response, f"WRITE 0x{data_id:08x}")

    def read_parameter(self, node: str, key: str) -> dict[str, Any]:
        """Read the registered scalar of a concrete runtime instance."""
        entry = self._entry(node, key)
        if entry.get("form") != "SCALAR":
            raise RuntimeError(f"{node}.{key} is not a scalar")
        try:
            value = self.read_id(entry["id"])
        except (ValueError, IndexError, struct.error) as exc:
            raise RuntimeError(f"{node}.{key} has an invalid scalar readback") from exc
        if isinstance(value, float) and not math.isfinite(value):
            raise RuntimeError(f"{node}.{key} readback is not finite")
        return {"id": entry["id"], "kind": entry["kind"], "value": value,
                "canonical_node": entry["node"], "canonical_key": entry["key"]}

    def read_id(self, data_id: int) -> Any:
        entry = self._by_id.get(data_id)
        type_name = entry["type"] if entry else "float"
        response = self.call(data_id)
        self._check_ok(response, f"READ 0x{data_id:08x}")
        return message.decode_scalar(type_name, response["payload"])

    def _bulk_entry(self, data_id: int) -> dict[str, Any]:
        entry = self._by_id.get(data_id)
        if entry is None:
            raise RuntimeError(f"BULK ID未登记，不能猜测元素类型：0x{data_id:08x}")
        if entry.get("form") != "BULK":
            raise RuntimeError(f"数据项不是BULK：0x{data_id:08x}")
        if entry.get("type") not in ("int", "float"):
            raise RuntimeError(f"BULK暂不支持元素类型：{entry.get('type')}")
        if type(entry.get("count")) is not int or entry["count"] < 1:
            raise RuntimeError(f"BULK元素数量声明无效：0x{data_id:08x}")
        return entry

    def write_bulk(self, node: str, key: str, values: list[int | float]) -> None:
        self._require_write_access()
        self.write_bulk_id(self._entry(node, key, writable=True)["id"], values)

    def write_bulk_id(self, data_id: int, values: list[int | float]) -> None:
        self._require_write_access()
        entry = self._bulk_entry(data_id)
        if len(values) > entry["count"]:
            raise RuntimeError(f"BULK写入超过声明容量：{len(values)} > {entry['count']}")
        payload = message.encode_bulk(entry["type"], values)
        if len(payload) + 8 > min(self.capabilities.max_frame, 4100):
            chunk_size = self._bulk_chunk_size()
            transfer_id = self._next_transfer_id()
            committed = False
            try:
                for offset in range(0, len(values), chunk_size):
                    count = min(chunk_size, len(values) - offset)
                    self._bulk_fragment(
                        data_id, message.BULK_WRITE, transfer_id, offset, count, len(values),
                        payload[offset * 4:(offset + count) * 4],
                    )
                self._bulk_fragment(
                    data_id, message.BULK_COMMIT, transfer_id, 0, 0, len(values),
                )
                committed = True
            finally:
                if not committed:
                    self._cancel_bulk(data_id, transfer_id, len(values))
            return
        response = self.call(data_id, payload)
        self._check_ok(response, f"WRITE_BULK 0x{data_id:08x}")

    def read_bulk(
        self,
        node: str | None = None,
        key: str | None = None,
        data_id: int | None = None,
        *,
        snapshot: bool = False,
        deadline: float | None = None,
    ) -> list[int | float]:
        if data_id is None:
            if node is None or key is None:
                raise RuntimeError("读取 BULK 需要 data_id 或 node/key")
            data_id = self._entry(node, key)["id"]
        entry = self._bulk_entry(data_id)
        oversized = entry["count"] * 4 + 8 > min(self.capabilities.max_frame, 4100)
        if (oversized or snapshot) and self.capabilities.bulk_fragment:
            chunk_size = self._bulk_chunk_size()
            transfer_id = self._next_transfer_id()
            total = 0
            bounded = {"deadline": deadline} if deadline is not None else {}
            try:
                total, _ = self._bulk_fragment(
                    data_id, message.BULK_READ, transfer_id, 0, 0, 0, **bounded,
                )
                if total < 1 or total > entry["count"]:
                    raise RuntimeError("BULK 快照长度超过声明容量")
                chunks = []
                for offset in range(0, total, chunk_size):
                    _, chunk = self._bulk_fragment(
                        data_id, message.BULK_READ, transfer_id, offset,
                        min(chunk_size, total - offset), total, **bounded,
                    )
                    chunks.append(chunk)
                return message.decode_bulk(entry["type"], b"".join(chunks))
            finally:
                self._cancel_bulk(data_id, transfer_id, total, **bounded)
        response = self.call(data_id)
        if oversized and response["error"] and not self.capabilities.bulk_fragment:
            raise RuntimeError("Endpoint 未协商 BULK 分片能力，不能读取超限数组")
        self._check_ok(response, f"READ_BULK 0x{data_id:08x}")
        payload = response["payload"]
        if len(payload) > entry["count"] * 4:
            raise RuntimeError(f"BULK响应超过声明容量：0x{data_id:08x}")
        return message.decode_bulk(entry["type"], payload)

    def _bulk_chunk_size(self) -> int:
        if not self.capabilities.bulk_fragment:
            raise RuntimeError("Endpoint 未协商 BULK 分片能力，不能传输超限数组")
        if self.capabilities.max_frame < 32:
            raise RuntimeError("BULK 分片需要 max_frame 至少为32字节")
        return (min(self.capabilities.max_frame, 4100) - 28) // 4

    def _next_transfer_id(self) -> int:
        with self._call_id_lock:
            if self._transfer_sequence >= 0xFFFFFFFF:
                raise RuntimeError("BULK transfer_id 已耗尽，需要新建 Bridge 会话")
            self._transfer_sequence += 1
            return self._transfer_sequence

    def _bulk_fragment(
        self, data_id: int, operation: int, transfer_id: int, offset: int,
        count: int, total: int, data: bytes = b"",
        *, deadline: float | None = None,
    ) -> tuple[int, bytes]:
        header = message.BULK_FRAGMENT_HEADER.pack(operation, transfer_id, offset, count, total)
        bounded = deadline is not None
        if deadline is None:
            deadline = time.monotonic() + self.bulk_timeout
        while True:
            call_options = {}
            if bounded:
                remaining = deadline - time.monotonic()
                if remaining <= 0 or (self._stopping and operation == message.BULK_READ):
                    raise RuntimeError(f"BULK transfer_id={transfer_id} live snapshot deadline")
                call_options = {"timeout": min(self.call_timeout, remaining), "retries": 0}
            response = self.call(data_id, header + data, flags=message.FLAG_FRAGMENT, **call_options)
            payload = response["payload"]
            if (response["flags"] & ~message.FLAG_ERROR) != message.FLAG_FRAGMENT or len(payload) < 20:
                raise RuntimeError("BULK 分片响应缺少分片标记或扩展头")
            echoed = message.BULK_FRAGMENT_HEADER.unpack_from(payload)
            if echoed[:4] != (operation, transfer_id, offset, count) or (
                echoed[4] != total and not (
                    operation in (message.BULK_READ, message.BULK_CANCEL) and total == 0
                )
            ):
                raise RuntimeError("BULK 分片响应的传输标识、范围或总长度不匹配")
            if response["error"]:
                if len(payload) != 24:
                    raise RuntimeError("BULK 分片错误响应长度无效")
                code = struct.unpack_from("<I", payload, 20)[0]
                if code == message.BULK_BUSY and operation != message.BULK_WRITE:
                    if time.monotonic() >= deadline:
                        raise RuntimeError(f"BULK transfer_id={transfer_id} 等待块边界超时")
                    time.sleep(0.002)
                    continue
                reason = message.BULK_ERRORS.get(code, "未知分片错误")
                raise RuntimeError(f"BULK transfer_id={transfer_id} 失败：{reason}（{code}）")
            expected_size = 20 + (count * 4 if operation == message.BULK_READ else 0)
            if len(payload) != expected_size:
                raise RuntimeError("BULK 分片响应的数据长度不匹配")
            return echoed[4], payload[20:]

    def _cancel_bulk(self, data_id: int, transfer_id: int, total: int, *, deadline: float | None = None) -> None:
        try:
            # Live observation cleanup is also bounded; on loss the endpoint's
            # existing transfer expiry reclaims the slot.
            bounded = ({"deadline": time.monotonic() + 0.1} if deadline is not None else {})
            self._bulk_fragment(data_id, message.BULK_CANCEL, transfer_id, 0, 0, total, **bounded)
        except RuntimeError as exc:
            self._log(f"BULK 事务清理失败（Endpoint 将超时回收）：{exc}")

    def msg(self, msg_hex: str, call_id: int) -> str:
        self._require_write_access()
        frame = bytes.fromhex(msg_hex)
        parsed = message.parse_frame(frame)
        if parsed["route"] == message.ROUTE_TUNING_HOT_APPLY:
            raise RuntimeError("Hot tuning is only available through the validated project package endpoint")
        if parsed["type"] == message.NOTIFICATION:
            self._write_all(self.codec.encode(frame))
            return ""
        response = self.call(
            parsed["route"], parsed["payload"], call_id=call_id, flags=parsed["flags"]
        )
        return response["raw"].hex()

    def resolve(self, data_id: int) -> dict[str, Any]:
        entry = self._by_id.get(data_id)
        if entry is None:
            raise RuntimeError(f"未知数据 ID: 0x{data_id:08x}")
        return {
            "id": data_id,
            "kind": entry["kind"],
            "form": entry["form"],
            "type": entry["type"],
            "count": entry["count"],
            "node": entry["node"],
            "key": entry["key"],
            "name": entry["name"],
            "base": "endpoint",
        }

    def map_all(self) -> list[dict[str, Any]]:
        return [self.resolve(entry["id"]) for entry in self._id_map]

    def snapshot(self, max_logs: int = 200) -> dict[str, Any]:
        with self._condition:
            logs = list(self._logs)[-max_logs:] if max_logs > 0 else []
            log_end_seq = self._log_end_seq
            log_start_seq = log_end_seq - len(logs)
            probes = {node: dict(values) for node, values in self._probes.items()}
            now = time.monotonic()
            probe_meta = {node: {key: {"generation": meta["generation"],
                "age_ms": (now - meta["received"]) * 1000 if meta["received"] is not None else None,
                "stale": meta["stale"] or not self.running, "error": meta["error"]}
                for key, meta in entries.items()} for node, entries in self._probe_meta.items()}
            faults = [dict(entry) for entry in self._faults]
            fault_error = self._fault_error
            fault_ready = self._faults_ready
            fault_final_complete = self._fault_final_complete
            fault_final_error = self._fault_final_error
            session_id = self.session_id
        return {
            "running": self.running,
            "exit_code": None,
            "started_at": self.started_at,
            "logs": logs,
            "log_start_seq": log_start_seq,
            "log_end_seq": log_end_seq,
            "probes": probes,
            "probe_meta": probe_meta,
            "faults": faults,
            "fault_query_error": fault_error,
            "fault_ready": fault_ready,
            "session_id": session_id,
            "fault_final_complete": fault_final_complete,
            "fault_final_error": fault_final_error,
            "endpoint_faulted": bool(self.identity and self.identity["flags"] & 2),
            "fault_supported": bool(self.hello and self.hello["capabilities"] & message.CAP_FAULTS),
            "bridge": {
                "duplex": self.capabilities.duplex.value,
                "pipelined_calls": self.capabilities.pipelined_calls,
                "unsolicited": self.capabilities.unsolicited,
                "flow_control": self.capabilities.flow_control,
                "bulk_fragment": self.capabilities.bulk_fragment,
                "max_frame": self.capabilities.max_frame,
                "link_errors": self._link_errors,
                "log_sink": self._log_sink.stats(),
            },
        }
