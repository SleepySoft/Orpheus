"""ADR-0007：独立的本机调试会话。仅调试宿主能接触图；服务层不读写活动 DSP 状态。"""

from __future__ import annotations

import ipaddress
import json
import queue
import secrets
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from fastapi import HTTPException, Request, Response

from orpheus_core.compiler import CompileError, ExecutionPlan, GraphCompiler
from orpheus_core.server.edit_lease import EDIT_HEADER, LEASE_SECONDS
from orpheus_core.server.manager import ProjectError, ProjectRecord
from orpheus_core.subgraph import flatten_project

# 与 orpheus_debug_host 的能力取交集。新组件即使自称 realtime_safe 也不能默认接入。
_SAFE_COMPONENTS = frozenset("orpheus.builtin." + name for name in (
    "device_in device_out null_sink gain mute delay delay_line square biquad biquad_bank "
    "iir iir_bank fir fir_bank probe_peak probe_rms probe_waveform limiter channel_router "
    "channel_selector linear_gain soft_clipper"
).split())
_MOVES = {"step_into", "step_over", "step_out", "step_delivery", "step_tick",
          "continue", "return_live"}
_KINDS = {"ENTER", "PUBLISH", "RETURN", "TICK_BEGIN", "TICK_END", "FAULT", ""}
_MAX_ID = (1 << 53) - 1
_REPLY_SECONDS = 5
_CLOSE_SECONDS = 2
_MAX_REPLY = 2 * 1024 * 1024


def debug_owner(request: Request, response: Response) -> str:
    """GET 也可能包含麦克风片段。不能只依赖拦截写请求的中间件。"""
    peer = request.client.host if request.client else ""
    try:
        local = ipaddress.ip_address(peer).is_loopback
    except ValueError:
        local = False
    if not local:
        raise HTTPException(403, "仅允许通过本机回环地址调试")
    owner = request.headers.get(EDIT_HEADER)
    if not request.app.state.edit_lease.owns(owner):
        raise HTTPException(409, "调试需要当前编辑租约")
    response.headers["Cache-Control"] = "no-store"
    return owner


def _integer(value: Any, key: str, lo: int = 0, hi: int = _MAX_ID) -> int:
    if type(value) is not int or not lo <= value <= hi:
        raise HTTPException(400, f"{key} 必须是 {lo}..{hi} 的整数")
    return value


def _keys(body: dict, allowed: set[str]) -> None:
    if body.keys() - allowed:
        raise HTTPException(400, "调试请求包含不支持的字段")


def _compile(root: Path, rec: ProjectRecord, registry, seconds: int) -> ExecutionPlan:
    """只编译已保存的工程快照，不能覆盖用户的 .plan.json 或启动其它宿主。"""
    project = rec.project
    if project.target not in ("auto", "win") or len(project.tasks) > 1:
        raise HTTPException(400, "调试仅支持本机 Windows 单 Task 工程")
    registry = project.registry or registry
    try:
        flat = flatten_project(project)
        if len(flat.tasks) > 1 or flat.bridges or flat.sport_bindings or flat.trigger_groups:
            raise HTTPException(400, "调试不支持多 Task、外部触发或访问桥")
        plan = GraphCompiler(registry).compile(flat, target="win", backend="dynamic")
    except CompileError as exc:
        raise HTTPException(400, f"调试编译失败：{exc}") from exc
    schedule = plan.schedule or {}
    if (len(plan.tasks) != 1 or schedule.get("multi_clock")
            or schedule.get("tick") != plan.block_size or len(plan.entry_nodes) != 1
            or plan.target != "win" or plan.bridges or plan.declarations or plan.ignored_nodes
            or plan.clock_domains or plan.sport_bindings or plan.trigger_groups):
        raise HTTPException(400, "需要单入口、单时钟、固定整拍的本机图，不支持裁剪或外部资源")
    if not (8000 <= plan.sample_rate <= 192000 and 1 <= plan.block_size <= 4096):
        raise HTTPException(400, "调试仅支持 8000..192000 Hz，块长 1..4096")
    for node, cfg in plan.node_configs.items():
        cid = cfg["component"]
        if (cid not in _SAFE_COMPONENTS or plan.implementations.get(cid) != {"kind": "source"}
                or cfg.get("host_ports")):
            raise HTTPException(400, f"节点 {node} 不在可隔离调试的内置组件范围内：{cid}")
        if (cfg["sample_rate"] != plan.sample_rate or cfg["frames"] != plan.block_size
                or cfg["period"] != 1 or cfg["divisor"] != 1):
            raise HTTPException(400, f"节点 {node} 不是单拍同速处理")
        info = registry.get(cid)
        expected = root / "components" / "orpheus" / "builtin" / cid.rsplit(".", 1)[-1]
        if not info or info.manifest_path.resolve() != expected / "component.yaml":
            raise HTTPException(400, "调试不能加载工程自带的实现或替代库")
        if cid in ("orpheus.builtin.device_in", "orpheus.builtin.device_out"):
            params = cfg["params"]
            if params.get("device") or params.get("source", "microphone") != "microphone":
                raise HTTPException(400, "调试仅支持默认采集/播放设备，不支持指定设备或环回")
            _integer(params.get("channels", 2), "channels", 1, 32)
    sources = [n for n, c in plan.node_configs.items() if c["component"] == "orpheus.builtin.device_in"]
    outputs = [n for n, c in plan.node_configs.items() if c["component"] == "orpheus.builtin.device_out"]
    if sources != plan.entry_nodes or len(outputs) > 1:
        raise HTTPException(400, "调试需要唯一 device_in 入口，最多一个 device_out")
    channels = plan.node_configs[sources[0]]["output_port_channels"]["out"]
    if channels * seconds * plan.sample_rate * 4 > 128 * 1024 * 1024:
        raise HTTPException(400, "原始输入录波超过 128 MiB，请缩短窗口")
    return plan


def _wire_command(body: dict, plan: ExecutionPlan) -> dict:
    """重新构造白名单协议，不把路径、原始报文或由浏览器指定的传输序号喂给子进程。"""
    op = body.get("op")
    if not isinstance(op, str):
        raise HTTPException(400, "缺少调试命令")
    args = {"op": op}
    if op == "status":
        args.update(since=_integer(body.get("since", 0), "since"),
                    limit=_integer(body.get("limit", 64), "limit", 1, 128))
    elif op == "history":
        args.update(start_frame=_integer(body.get("start_frame"), "start_frame"),
                    count=_integer(body.get("count"), "count", 1, 1024))
        if "capture_run_id" in body:
            args["capture_run_id"] = _integer(body["capture_run_id"], "capture_run_id", 1)
    elif op in ("watch", "breakpoint"):
        node, port = body.get("node", ""), body.get("port", "")
        if any(not isinstance(s, str) or len(s) > 256 for s in (node, port)):
            raise HTTPException(400, "实例或端口标识无效")
        cfg = plan.node_configs.get(node)
        if node and cfg is None:
            raise HTTPException(400, "实例不属于本次调试计划")
        if op == "breakpoint":
            kind = body.get("kind")
            if not isinstance(kind, str) or kind not in _KINDS:
                raise HTTPException(400, "不支持的断点阶段")
            if port and (kind != "PUBLISH" or not cfg or port not in cfg["output_ports"]):
                raise HTTPException(400, "只有 PUBLISH 断点可以指定输出端口")
            args["kind"] = kind
        if port and (not cfg or port not in cfg["input_ports"] + cfg["output_ports"]):
            raise HTTPException(400, "端口不属于所选实例")
        args.update(node=node, port=port)
    elif op not in _MOVES | {"start", "pause", "stop"}:
        raise HTTPException(400, "不支持的调试命令")
    for key in ("run_id", "pause_id"):
        if key in body or op in _MOVES:
            args[key] = _integer(body.get(key), key)
    _keys(body, set(args) | {"session_id", "command_id", "expected_state_revision"})
    return args


class _Host:
    """单路有界收发；管道读写都放在独立线程，非响应子进程不会卡住关闭或租约检查。"""

    def __init__(self, exe: Path, components: Path, plan: ExecutionPlan, source: str, seconds: int):
        self.directory = tempfile.TemporaryDirectory(prefix="orpheus-debug-")
        self.serial = 0
        self.jobs = queue.Queue(maxsize=1)
        try:
            path = Path(self.directory.name) / "plan.json"
            path.write_text(json.dumps(vars(plan), ensure_ascii=False, allow_nan=False),
                            encoding="utf-8", newline="\n")
            self.proc = subprocess.Popen(
                [str(exe), str(path), str(components), "--source", source,
                 "--capture-seconds", str(seconds)],
                cwd=self.directory.name, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL, encoding="utf-8", bufsize=1,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except (OSError, ValueError) as exc:
            self.directory.cleanup()
            raise HTTPException(503, "无法创建隔离调试宿主或计划") from exc
        self.worker = threading.Thread(target=self._pipe, name="debug-pipe", daemon=True)
        try:
            self.worker.start()
        except RuntimeError as exc:
            self.dispose(graceful=False)
            raise HTTPException(503, "调试宿主通信线程无法启动") from exc

    def _pipe(self) -> None:
        while (job := self.jobs.get()) is not None:
            message, result = job
            try:
                self.proc.stdin.write(message + "\n")
                self.proc.stdin.flush()
                line = self.proc.stdout.readline(_MAX_REPLY + 1)
            except (OSError, ValueError):
                line = ""
            result.put(line)
            if not line:
                break

    def request(self, args: dict, timeout: float | None = None) -> dict:
        self.serial += 1
        result = queue.Queue(maxsize=1)
        try:
            self.jobs.put_nowait((json.dumps({"id": self.serial, **args}), result))
            line = result.get(timeout=timeout or _REPLY_SECONDS)
        except (queue.Empty, queue.Full) as exc:
            raise HTTPException(504, "调试宿主响应超时，已中断本次会话") from exc
        try:
            if not line.endswith("\n") or len(line) > _MAX_REPLY:
                raise ValueError
            reply = json.loads(line)
            json.dumps(reply, allow_nan=False)  # 不接受无法交给浏览器的非有限值
            if not isinstance(reply, dict) or type(reply.get("ok")) is not bool:
                raise ValueError
            if reply.get("ok") is False and self.serial == 1:
                raise HTTPException(503, "调试宿主无法准备此计划，请检查输入和资源预算")
            if type(reply.get("id")) is not int or reply.pop("id") != self.serial:
                raise ValueError
            if reply["ok"] and (reply.get("state") not in (
                    "READY_PAUSED", "RUNNING", "PAUSED", "DRAINING", "RESYNCING", "STOPPING", "STOPPED")
                    or type(reply.get("run_id")) is not int or reply["run_id"] < 1
                    or type(reply.get("pause_id")) is not int or reply["pause_id"] < 0):
                raise ValueError
        except (ValueError, RecursionError) as exc:
            raise HTTPException(503, "调试宿主退出或协议错误，未完整收尾") from exc
        return reply

    def dispose(self, *, graceful: bool) -> bool:
        """先让宿主停采集和退栈。仅在失去协议/超时后终止隔离进程，绝不强杀图线程。"""
        complete = graceful
        try:
            if not graceful and self.proc.poll() is None:
                self.proc.kill()
            try:
                self.proc.wait(timeout=_CLOSE_SECONDS)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(timeout=_CLOSE_SECONDS)
                complete = False
            return complete and self.proc.returncode == 0
        finally:
            if self.worker.is_alive():
                try:
                    self.jobs.put_nowait(None)
                except queue.Full:
                    pass
                self.worker.join(_CLOSE_SECONDS)
            try:
                self.proc.stdin.close()
            except BrokenPipeError:
                pass
            self.proc.stdout.close()
            self.directory.cleanup()


class _Session:
    def __init__(self, owner, rec, plan, source, seconds, host):
        self.owner, self.name, self.plan, self.host = owner, rec.name, plan, host
        self.identity = {
            "ok": True, "session_id": secrets.token_hex(16),
            "source": source, "capture_seconds": seconds,
            "capabilities": {"stepping": True, "history": True, "device": source == "device",
                             "replay": False},
            "nodes": [{"id": n, "component": c["component"], "inputs": c["input_ports"],
                       "outputs": c["output_ports"], "signatures": c["port_signatures"]}
                      for n, c in plan.node_configs.items()],
            # JS 无法精确表示 64 位身份值。
            "plan_hash": str(plan.bridge_identity["plan_hash"]),
            "graph_hash": str(plan.bridge_identity["graph_hash"]),
            "project_revision": rec.revision,
        }
        self.last_seen = time.monotonic()
        self.last = {}
        self.revision = 0
        self.high_water = 0
        self.receipts = {}
        self.lock = threading.Lock()
        self.released = threading.Event()

    def finish(self, *, acknowledged=False, abort=False) -> bool:
        """持有本会话的操作锁；正常停止的末次状态可浏览到 close，不再保留进程或录音区。"""
        host = self.host
        if host is None:
            return self.last.get("complete", False)
        if not acknowledged and not abort and host.proc.poll() is None:
            try:
                stop = host.request({"op": "stop"}, _CLOSE_SECONDS)
                acknowledged = stop["ok"] and stop["state"] == "STOPPED"
            except HTTPException:
                pass
        complete = host.dispose(graceful=acknowledged)
        self.host = None
        if not complete:
            self.last = {"state": "STOPPED", "reason": "调试宿主中断，未完整收尾"}
        self.last["complete"] = complete
        return complete

    def execute(self, body: dict) -> dict:
        args = _wire_command(body, self.plan)
        op = args["op"]
        if "run_id" in args and args["run_id"] != self.last.get("run_id"):
            raise HTTPException(409, "不是当前调试轮次")
        command = body.get("command_id")
        if command is not None:
            command = _integer(command, "command_id", 1)
            if command in self.receipts:
                previous, response = self.receipts[command]
                if body != previous:
                    raise HTTPException(409, "同一命令编号不能更换内容")
                return response
            if command <= self.high_water:
                raise HTTPException(409, "命令编号过期，请重新读取状态")
        if "expected_state_revision" in body:
            if _integer(body["expected_state_revision"], "expected_state_revision") != self.revision:
                raise HTTPException(409, "调试状态已变化，请重新读取")
        if op in _MOVES and args["pause_id"] != self.last.get("pause_id"):
            raise HTTPException(409, "暂停点已变化，请刷新状态")
        if self.host is None:
            if op in ("status", "stop"):
                return {**self.last, **self.identity, "state_revision": self.revision}
            raise HTTPException(409, "调试已停止，请重新打开")
        if command is not None:
            self.high_water = command
        try:
            reply = self.host.request(args)
            if not self.last and (reply.get("state") != "READY_PAUSED"
                                  or reply.get("source") != self.identity["source"]
                                  or reply.get("sample_rate") != self.plan.sample_rate
                                  or reply.get("block_size") != self.plan.block_size):
                raise HTTPException(503, "调试宿主未按所选源和处理格式在首拍前就绪")
        except HTTPException:
            self.finish(abort=True)
            raise
        if not reply["ok"]:
            if reply.get("state") == "STOPPED":
                self.last = {**reply, "reason": reply.get("reason") or "宿主已停止"}
                self.finish(acknowledged=True)
            raise HTTPException(409, str(reply.get("error") or "调试宿主拒绝命令")[:512])
        if op == "history" and "capture_run_id" in args:
            # 旧宿主可能无声忽略额外参数；不能把当前段波形错标为上一段。
            history = reply.get("history")
            if not isinstance(history, dict) or history.get("run_id") != args["capture_run_id"]:
                raise HTTPException(409, "宿主未确认请求的录波代次")
        if op not in ("history", "status") or any(
            reply.get(k) != self.last.get(k)
            for k in ("state", "run_id", "pause_id", "watch_generation", "reason")
        ):
            self.revision += 1
        self.last = {k: v for k, v in reply.items() if k != "history"}
        if op == "stop" or reply["state"] == "STOPPED":
            done = self.finish(acknowledged=reply["state"] == "STOPPED", abort=True)
            if not done:
                raise HTTPException(503, "调试宿主未完整收尾")
            reply["complete"] = True
        result = {**reply, **self.identity, "state_revision": self.revision}
        # 限定回执数量。读取历史不缓存原始录波；过期重试也绝不能重新推进。
        if command is not None and op not in ("history", "status"):
            if len(self.receipts) >= 8:
                del self.receipts[next(iter(self.receipts))]
            self.receipts[command] = (body, {**result, "command_id": command})
            return self.receipts[command][1]
        return result


class DebugSessionManager:
    """服务内仅一个调试宿主。准入锁不跨构建、管道或设备等待；运行进程不复用 Bridge。"""

    def __init__(self, projects, registry, rt_sessions, lease):
        self.projects, self.registry, self.rt_sessions, self.lease = projects, registry, rt_sessions, lease
        self.lock = threading.Lock()
        self.opening = None
        self.starting_devices = 0
        self.session: _Session | None = None
        self.shutdown = False

    def running_names(self) -> list[str]:
        with self.lock:
            return [self.session.name] if self.session and self.session.host is not None else []

    def _conflict(self, name, device):
        current = self.opening or (self.session.name if self.session and self.session.host else None)
        if current and (current.casefold() == name.casefold() or device):
            raise HTTPException(409, "请先停止调试会话，再启动普通运行")

    def check_run(self, name: str) -> None:
        with self.lock:
            self._conflict(name, False)

    @contextmanager
    def starting(self, name: str, device: bool):
        with self.lock:
            self._conflict(name, device)
            if device:
                self.starting_devices += 1
        try:
            yield
        finally:
            if device:
                with self.lock:
                    self.starting_devices -= 1

    def open(self, name, owner, body, build_target, build_components) -> dict:
        _keys(body, {"source", "capture_seconds"})
        source = body.get("source")
        if source not in ("synthetic", "device"):
            raise HTTPException(400, "请明确选择 synthetic 或 device")
        if sys.platform != "win32" and source == "device":
            raise HTTPException(400, "设备调试仅支持本机 Windows")
        seconds = _integer(body.get("capture_seconds", 10), "capture_seconds", 1, 10)
        with self.lock:
            if self.shutdown or self.session or self.opening:
                raise HTTPException(409, "请先关闭已有调试会话")
            rt = self.rt_sessions.get(name)
            if self.starting_devices or self.rt_sessions.has_device_session() or (rt and rt.running):
                raise HTTPException(409, "请先停止普通设备运行或当前工程的实时会话")
            self.opening = name
        host = session = None
        try:
            try:
                rec = self.projects.get(name)
            except ProjectError as exc:
                raise HTTPException(exc.status_code, exc.message) from exc
            root = self.projects.project_root
            plan = _compile(root, rec, self.registry, seconds)
            exe = "orpheus_debug_host" + (".exe" if sys.platform == "win32" else "")
            binary = build_target("orpheus_debug_host", exe)
            build_components(rec, plan)
            if not self.lease.owns(owner):
                raise HTTPException(409, "构建期间调试租约失效")
            host = _Host(binary, root / "build" / "components", plan, source, seconds)
            session = _Session(owner, rec, plan, source, seconds, host)
            status = session.execute({"op": "status"})
            with self.lock:
                if self.shutdown or not self.lease.owns(owner):
                    raise HTTPException(409, "调试启动已取消")
                self.session = session
            threading.Thread(target=self._watch, args=(session,), name="debug-lease", daemon=True).start()
            return status
        except Exception:
            if session is not None:
                self._retire(session)
            elif host is not None:
                host.dispose(graceful=False)
            raise
        finally:
            with self.lock:
                self.opening = None

    def _watch(self, session: _Session) -> None:
        # 即使用户仍在编辑，调试窗口意外失联也不得使采集一直持续。
        while not session.released.wait(1.0):
            with session.lock:
                expired = (not self.lease.owns(session.owner)
                           or time.monotonic() - session.last_seen >= LEASE_SECONDS)
                if not expired and session.host and session.host.proc.poll() is not None:
                    session.finish(abort=True)
            if expired:
                self._retire(session)
                return

    def _retire(self, session: _Session) -> bool:
        with session.lock:
            session.released.set()
            complete = session.finish()
        with self.lock:
            if self.session is session:
                self.session = None
        return complete

    def dispatch(self, name: str, owner: str, body: dict, *, close=False) -> dict:
        with self.lock:
            session = self.session
        closed = {"ok": True, "session_id": None, "state": "closed"}
        if not session or session.name != name:
            if close or body.get("op") == "status":
                return closed
            raise HTTPException(409, "此工程没有活动调试会话")
        if owner != session.owner or not self.lease.owns(owner):
            raise HTTPException(409, "不是当前调试租约持有人")
        if close:
            _keys(body, {"session_id"})
        if body.get("op") != "status" or "session_id" in body:
            if body.get("session_id") != session.identity["session_id"]:
                raise HTTPException(409, "调试会话已变化，请重新读取状态")
        if close:
            return {**closed, "complete": self._retire(session)}
        with session.lock:
            if session.released.is_set() or not self.lease.owns(owner):
                raise HTTPException(409, "调试租约已结束")
            result = session.execute(body)
            if not self.lease.owns(owner):
                raise HTTPException(409, "读取期间调试租约已结束")
            session.last_seen = time.monotonic()
            return result

    def stop_all(self) -> None:
        with self.lock:
            self.shutdown = True
            session = self.session
        if session:
            self._retire(session)
