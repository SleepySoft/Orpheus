"""Project-scoped editor tuning selection and captured Runtime snapshots.

No graph/YAML writes; only server-owned ignored build directories and actual native
receipts/snapshot files. A parsed package is never reported as applied.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
import re
from pathlib import Path
import tempfile
import threading
import uuid
from typing import NamedTuple

from ..link import message as bridge_contract

from ..tuning_dump import decode_runtime_dump, encode_runtime_dump, CAP
from ..tuning_import import TuningImportError, preflight, bind_package
from ..tuning_package import decode_package, encode_binary, encode_json, parse_package, select_groups, TuningPackage

MAX_UPLOAD = CAP + 20
SEMANTICS = "Registered persistent setting targets (when provided by Runtime); other scalar accessor values; active numeric BULK. Not live pointer memory."


class EditorTuningError(ValueError):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status_code = status


def _now():
    return datetime.now(timezone.utc).isoformat()


def _mtime(path):
    return datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat()


def _atomic(path, data):
    fd, temp = tempfile.mkstemp(prefix=".tuning-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


def _display_filename(filename):
    name = (filename or "tuning-package").replace("\\", "/").rsplit("/", 1)[-1]
    return "".join(c for c in name if ord(c)>=32 and c!="\x7f")[:180] or "tuning-package"


def _compatible(package, binding):
    return all(binding.compatibility.get(k)==v for k,v in package.compatibility.items())


def _receipt_match(match):
    # Historic receipts need counts, not potentially large untrusted path strings.
    if not match:return None
    return {k:v for k,v in match.items() if k not in ("skipped","skipped_truncated","empty_groups")}


def _read_bound(path, cap=MAX_UPLOAD):
    with open(path,"rb") as f:
        data=f.read(cap+1)
    if len(data)>cap:
        raise EditorTuningError("调音文件超过大小限制")
    return data


@dataclass
class Launch:
    key: str
    directory: Path
    generation: str
    run_id: str
    binding: object
    selected: list[str]
    package_path: Path | None
    prepare_only: bool = False
    match: dict | None = None
    # Actual startup ORPHDUMP is produced by this prepared host. It proves a
    # resource is registered/readable, not writable/persistent at a later time.
    registered_runtime_slots: frozenset[tuple[tuple[str, ...], str]] | None = None
    defaults_only: bool = False
    project_revision: str | None = None

    @property
    def plan(self): return self.directory/"host.plan.json"
    @property
    def start(self): return self.directory/"startup.opdump"
    @property
    def end(self): return self.directory/"post-run.opdump"
    @property
    def receipt(self): return self.directory/"receipt.txt"

    def arguments(self, *, prepare=False, post=False, device=False):
        args=[]
        if self.package_path is not None and self.selected:
            args += ["--load-tuning",str(self.package_path),"--tuning-receipt",str(self.receipt)]
            for gid in self.selected:
                args += ["--tuning-group",gid]
        args += ["--dump-category","all"]
        if prepare and not device:
            args += ["--dump-tuning",str(self.start)]
        else:
            args += ["--snapshot-start",str(self.start)]
            if prepare and device: args += ["--prepare-only"]
        if post: args += ["--snapshot-end",str(self.end)]
        return args


@dataclass
class HotLaunch:
    key: str
    path: Path
    generation: str
    session_id: str
    run_id: str
    group_id: str
    filename: str
    expected_entries: int
    bulk_slots: int = 0
    match: dict | None = None


class HotPreflight(NamedTuple):
    raw: bytes
    count: int
    scalar_slots: int
    bulk_slots: int
    numeric_bytes: int
    transaction_bytes: int
    flat_layouts: list
    match: dict

    def summary(self):
        return {"slots":self.count,"scalar_slots":self.scalar_slots,"bulk_slots":self.bulk_slots,
                "numeric_bytes":self.numeric_bytes,"transaction_bytes":self.transaction_bytes,
                "flat_layouts":self.flat_layouts,"match":self.match}


def _hot_selection(binding, package, ids, *, bulk_supported=False, registered_runtime_slots=None):
    """Bound and prove candidate slots; only the host validates live storage.

    The legacy capability admits scalar settings only. The extended capability
    opts into a single mixed transaction; runtime inventory evidence is required
    for BULK in addition to the compiled binding and online policy.
    """
    if len(ids) != 1:
        raise EditorTuningError('热切换时必须且只能选择一个调音组。', 409)
    # Ordinary package provenance is advisory. Keep the Bridge ingress strictly
    # bound to the actual live plan by staging a private current-identity package.
    report = preflight(binding, package, ids, allow_runtime_discovery=True)
    selected = bind_package(package, report)
    raw = encode_binary(selected)
    if len(raw) > bridge_contract.HOT_MAX_PACKAGE_BYTES:
        raise EditorTuningError('Hot package exceeds 1 MiB limit.', 409)
    ops = report["operations"]
    vectors = sum(bool(op["shape"]) for op in ops)
    if vectors and not bulk_supported:
        raise EditorTuningError('Current host supports scalar switching only; BULK requires transaction capability.', 409)

    scalar_slots = len(ops) - vectors
    if (not 1 <= len(ops) <= (bridge_contract.HOT_MIXED_MAX_SLOTS if bulk_supported else bridge_contract.HOT_SCALAR_MAX_SLOTS)
            or scalar_slots > bridge_contract.HOT_SCALAR_MAX_SLOTS):
        raise EditorTuningError('热切换槽数超限：最多 1024 个总槽（其中标量最多 128 个）；旧宿主仅 128 个标量。',409)
    catalog={(tuple(s['instance_path']),s['slot']):s for s in binding.slots}
    numeric_bytes = staging_bytes = backup_bytes = 0
    flat_layouts = []
    align8=lambda n:(n+7)&~7
    for op in ops:
        key=(tuple(op["instance_path"]),op["slot"])
        slot=catalog[key]
        # Native scalar transaction storage is a 32-bit cell (including
        # bool); each staging/backup slot starts at an 8-byte boundary.
        width=op['byte_length'] if op['shape'] else 4
        numeric_bytes += width
        staging_bytes=align8(staging_bytes)+width
        backup_bytes=align8(backup_bytes)
        if op["shape"]:
            if (slot.get("kind") not in {"setting","bulk"} or not slot.get("host_candidate")
                    or slot.get('hot_bulk_candidate') is False
                    or op["dtype"] not in {"f32","i32"}
                    or op["policy"] not in {"immediate","block_boundary","smoothed","transactional"}):
                raise EditorTuningError(f'{key}: BULK 非在线可写数值槽；结构、重启或未获在线写入授权的槽不可热切换。',409)
            if registered_runtime_slots is None or key not in registered_runtime_slots:
                raise EditorTuningError(f'{key}: 启动宿主未确认该实际数值槽注册、可读取或兼容；禁止热切换。',409)
            # Allow one or two active banks; budget their entire pre-write
            # values and a conservative fixed pending/bank state allowance.
            backup_bytes += width*2+1 if slot.get('double_bank') else width
            if slot.get('catalog_shape'):
                flat_layouts.append(dict(instance_path=list(key[0]),slot=key[1],catalog_shape=slot['catalog_shape'],
                                         shape=slot['shape'],storage_order=slot['storage_order']))
        else:
            if (op["policy"] not in {"immediate","block_boundary","smoothed"}
                    or op["startup_key"] is None):
                raise EditorTuningError(f'{key}: 不是在线标量设置；结构/重启或标量事务参数需冷启动。',409)
            backup_bytes += width
    transaction_bytes = staging_bytes + backup_bytes
    if staging_bytes>bridge_contract.HOT_MAX_TARGET_BYTES or transaction_bytes>bridge_contract.HOT_MAX_TRANSACTION_BYTES:
        raise EditorTuningError('热切换预算超限：目标数值最多 64 KiB、准备数据与回滚备份合计最多 256 KiB。',409)
    return HotPreflight(raw,len(ops),scalar_slots,vectors,numeric_bytes,transaction_bytes,flat_layouts,report["match"])


class EditorTuning:
    def __init__(self, root):
        self.root=Path(root)/"build"/"editor_tuning"
        self.lock=threading.RLock()
        self.active=set()

    def _key(self, rec):
        return sha256(str(rec.path.resolve()).encode("utf-8")).hexdigest()

    def _dir(self, rec):
        directory=self.root/self._key(rec)
        directory.mkdir(parents=True,exist_ok=True)
        # Refuse pre-existing symlink/junction redirect outside server workspace.
        if directory.resolve()!=directory.absolute() or self.root.resolve()!=self.root.absolute():
            raise EditorTuningError("调音缓存目录不安全",409)
        return directory

    def _state(self, rec):
        directory=self._dir(rec)
        path=directory/"state.json"
        if path.exists():
            if path.is_symlink():
                raise EditorTuningError("调音状态文件不安全",409)
            try: return json.loads(_read_bound(path,1024*1024).decode("utf-8"))
            except Exception as e: raise EditorTuningError("调音状态无法读取，请清除后重试",409) from e
        return {"generation":"initial","selected_group_ids":[],"package":None,"last_application":None,
                "snapshot":None,"snapshot_error":None}

    def _save(self,rec,state):
        _atomic(self._dir(rec)/"state.json",json.dumps(state,ensure_ascii=False,allow_nan=False).encode("utf-8"))

    def _package_path(self,rec,state):
        info=state.get("package")
        if not info:return None
        path=self._dir(rec)/info["path"]
        if path.parent!=self._dir(rec) or path.is_symlink() or path.resolve()!=path.absolute():
            raise EditorTuningError("调音文件路径不安全",409)
        return path

    def _package(self,rec,state):
        path=self._package_path(rec,state)
        return decode_package(_read_bound(path)) if path else None

    def _check_idle(self,rec):
        if self._key(rec) in self.active: raise EditorTuningError("调音准备或运行正在进行，请稍后重试",409)

    def selected(self,rec):
        with self.lock:return bool(self._state(rec).get("selected_group_ids"))

    def guard_unsupported(self,rec,mode):
        if self.selected(rec):
            raise EditorTuningError(f"{mode} 暂不支持启动调音包；请取消组选择后运行",409)

    def status(self,rec,binding=None,binding_error=None,support=None,live=None,registered_runtime_slots=None):
        with self.lock:
            state=self._state(rec)
            package_info=state.get("package")
            error=None; valid=False; groups=[]; package=None
            hot_valid=False; hot_error=None; hot_summary=None; selected_match=None
            selected=state.get("selected_group_ids",[])
            if package_info:
                try:
                    package=self._package(rec,state)
                    for g in package.to_dict()["groups"]:
                        item={k:g[k] for k in ("id","name","metadata")}
                        item["entry_count"]=len(g["entries"])
                        groups.append(item)
                    if binding is None: raise EditorTuningError(binding_error or "当前工程无法生成调音绑定")
                    if package_info["format"]=="dump" and not _compatible(package,binding):
                        raise EditorTuningError("Dump/model fingerprint mismatch; convert using the original plan.")
                    for group,original_group in zip(groups,package.groups):
                        report=preflight(binding,TuningPackage(package.compatibility,(original_group,)),allow_runtime_discovery=True,allow_empty=True)
                        group["match"]=report["match"]
                    if selected:
                        checked_selection=preflight(binding,package,selected,allow_runtime_discovery=True,allow_empty=True)
                        selected_match=checked_selection["match"]
                        valid=checked_selection["status"]=="preflight_ok"
                        if valid and live and live.get("supported"):
                            try:
                                checked=_hot_selection(binding, package, selected,
                                    bulk_supported=live.get("bulk_supported",False),
                                    registered_runtime_slots=registered_runtime_slots)
                                hot_valid=True;hot_summary=checked.summary()
                            except Exception as exc:
                                hot_error=str(exc)
                except Exception as exc: error=str(exc)
            def snapshot_status(key):
                snap=state.get(key)
                error=state.get(key+"_error")
                if not snap:
                    return {"available":False,"formats":[],"categories":[],"error":error}
                public={k:v for k,v in snap.items() if k not in ("directory","file")}
                stale=(binding is None or snap.get("compatibility")!=binding.compatibility
                       or self._snapshot_is_stale(rec,state,snap,key)
                       or (key=="snapshot" and bool(live and live.get("hot_switched"))
                           and snap.get("run_id")==live.get("run_id")))
                return {**public,"available":True,"stale":stale,"error":error}
            snapshot=snapshot_status("snapshot")
            default_snapshot=snapshot_status("default_snapshot")
            return {"project_id":rec.name,"generation":state["generation"],
                    "project_revision":rec.revision,"status":"invalid" if error else ("ready" if package_info else "empty"),
                    "package":({"filename":package_info["filename"],"format":package_info["format"],
                                "compatibility":dict(package.compatibility) if package else package_info.get("compatibility"),"groups":groups}
                               if package_info else None),
                    "selected_group_ids":selected,"selected_valid":valid,"selected_match":selected_match,"error":error,
                    "binding_error":binding_error,"busy":self._key(rec) in self.active,
                    "supported_run":support or {"offline":True,"paced":True,"device":True,"debug":False,"generated":False,"serial":False},
                    "last_application":state.get("last_application"),"snapshot":snapshot,
                    "default_snapshot":default_snapshot,
                    "live":live or {"running":False,"supported":False},
                    "hot_selection_valid":hot_valid,"hot_selection_error":hot_error,"hot_selection_summary":hot_summary,
                    "last_hot_application":state.get("last_hot_application")}

    def import_file(self,rec,binding,filename,data,generation=None):
        if not data or len(data)>MAX_UPLOAD: raise EditorTuningError("调音文件为空或超过大小限制",413)
        try:
            if data.startswith(b"ORPHDUMP"):
                package=decode_runtime_dump(data,binding.host_plan()); fmt="dump"
            else:
                package=decode_package(data); fmt="binary" if data.startswith(b"ORPHTUNE") else "json"
            canonical=encode_binary(package)
            # Preserve all original groups, including zero-match alternatives; they
            # may become applicable again after a later model edit.
            first_ok=False
            for i,group in enumerate(package.groups):
                report=preflight(binding,TuningPackage(package.compatibility,(group,)),allow_runtime_discovery=True,allow_empty=True)
                if i==0:first_ok=report["status"]=="preflight_ok"
                if fmt=="dump" and report["match"]["skipped"]:
                    raise EditorTuningError("Dump contains non-replayable entries.")
        except EditorTuningError: raise
        except Exception as exc: raise EditorTuningError(str(exc)) from exc
        with self.lock:
            self._check_idle(rec)
            state=self._state(rec)
            if generation is not None and generation!=state["generation"]:raise EditorTuningError("调音选择已更新，请刷新",409)
            generation=uuid.uuid4().hex
            path=self._dir(rec)/(generation+".ophtune")
            _atomic(path,canonical)
            state.update(generation=generation,package={"filename":_display_filename(filename),"format":fmt,
                          "path":path.name,"compatibility":dict(package.compatibility)},
                         selected_group_ids=[package.groups[0].id] if len(package.groups)==1 and first_ok else [],
                         last_application=None)
            self._save(rec,state)

    def select(self,rec,binding,ids,generation=None):
        if not isinstance(ids,list) or any(not isinstance(x,str) or not x for x in ids) or len(ids)!=len(set(ids)):
            raise EditorTuningError("无效或重复的调音组 ID")
        with self.lock:
            self._check_idle(rec);state=self._state(rec)
            if generation is not None and generation!=state["generation"]:raise EditorTuningError("调音选择已更新，请刷新",409)
            package=self._package(rec,state)
            if not package:raise EditorTuningError("尚未导入调音文件",409)
            if ids:
                if state["package"]["format"]=="dump" and not _compatible(package,binding):
                    raise EditorTuningError("Dump/model fingerprint mismatch; convert using the original plan.")
                try:preflight(binding,package,ids,allow_runtime_discovery=True)
                except Exception as exc:raise EditorTuningError(str(exc)) from exc
                ids=[g.id for g in package.groups if g.id in ids]
            state.update(generation=uuid.uuid4().hex,selected_group_ids=ids,last_application=None)
            self._save(rec,state)

    def clear(self,rec,generation=None):
        with self.lock:
            self._check_idle(rec);state=self._state(rec)
            if generation is not None and generation!=state["generation"]:raise EditorTuningError("调音选择已更新，请刷新",409)
            state.update(generation=uuid.uuid4().hex,package=None,selected_group_ids=[],last_application=None)
            self._save(rec,state)

    def begin_hot(self,rec,binding,*,session_id,run_id,generation,bulk_supported=False,registered_runtime_slots=None):
        with self.lock:
            self._check_idle(rec)
            state=self._state(rec)
            if not isinstance(generation,str) or generation!=state["generation"]:
                raise EditorTuningError("Tuning selection changed; refresh before applying.",409)
            package=self._package(rec,state)
            ids=state.get("selected_group_ids",[])
            if not package:
                raise EditorTuningError("No imported tuning package.",409)
            if state["package"]["format"]=="dump" and not _compatible(package,binding):
                raise EditorTuningError("Dump/model fingerprint mismatch; convert using the original plan.",409)
            try:
                checked=_hot_selection(binding,package,ids,bulk_supported=bulk_supported,
                                       registered_runtime_slots=registered_runtime_slots)
            except EditorTuningError:
                raise
            except Exception as exc:
                raise EditorTuningError(str(exc),409) from exc
            # Server-generated absolute path only. Keep staged files as evidence
            # during uncertain transport failure: the host could still open them.
            path=self._dir(rec)/("hot-"+uuid.uuid4().hex+".ophtune")
            _atomic(path,checked.raw)
            launch=HotLaunch(self._key(rec),path,generation,session_id,run_id,
                             ids[0],state["package"]["filename"],checked.count,checked.bulk_slots,checked.match)
            state["last_hot_application"]={"session_id":session_id,"run_id":run_id,
                "generation":generation,"group_id":ids[0],"filename":launch.filename,
                "status":"pending","timestamp":_now(),"error":None,"bulk_slots":launch.bulk_slots,"match":_receipt_match(launch.match)}
            self._save(rec,state)
            self.active.add(launch.key)
            return launch

    def finish_hot(self,rec,launch,*,result=None,error=None):
        with self.lock:
            try:
                state=self._state(rec)
                if state["generation"]!=launch.generation:
                    raise EditorTuningError("Tuning selection changed during host transaction.",409)
                statuses={0:"applied",1:"rejected",2:"rolled_back",3:"fault_muted"}
                outcome=result.get("outcome") if result else None
                state["last_hot_application"]={"session_id":launch.session_id,"run_id":launch.run_id,
                    "generation":launch.generation,"group_id":launch.group_id,"filename":launch.filename,
                    "status":statuses.get(outcome,"unknown"),
                    "timestamp":_now(),"error":error,
                    "written":result.get("written") if result else None,
                    "verified":result.get("verified") if result else None,"bulk_slots":launch.bulk_slots,"match":_receipt_match(launch.match)}
                if outcome in (0,3,None) and state.get('snapshot') and state['snapshot'].get('run_id')==launch.run_id:
                    state['snapshot']['hot_stale']=True
                self._save(rec,state)
                # A terminal verified receipt means the host is finished with the
                # input. On transport uncertainty retain it for diagnostics.
                if result is not None:
                    try:launch.path.unlink()
                    except OSError:pass
            finally:
                self.active.discard(launch.key)

    def begin(self,rec,binding,*,prepare=False,run_id=None,generation=None,defaults_only=False):
        if defaults_only and not prepare:
            raise EditorTuningError("Default snapshots require an isolated prepare-only run.")
        with self.lock:
            self._check_idle(rec); state=self._state(rec)
            # Default capture does not select, load, replace or clear the user's tuning group.
            selected=[] if defaults_only else state.get("selected_group_ids",[])
            if generation is not None and generation!=state["generation"]:raise EditorTuningError("调音选择已更新，请刷新",409)
            package_path=None; match=None; staged=None
            if selected:
                package=self._package(rec,state)
                if state["package"]["format"]=="dump" and not _compatible(package,binding):
                    raise EditorTuningError("Dump/model fingerprint mismatch; convert using the original plan.",409)
                try:
                    report=preflight(binding,package,selected,allow_runtime_discovery=True)
                    match=report["match"]
                    staged=encode_binary(bind_package(package,report))
                except Exception as exc:
                    raise EditorTuningError(str(exc),409) from exc
            directory=Path(tempfile.mkdtemp(prefix="run-",dir=self._dir(rec)))
            if staged is not None:
                package_path=directory/"selected.ophtune"
                _atomic(package_path,staged)
            launch=Launch(self._key(rec),directory,state["generation"],run_id or uuid.uuid4().hex,binding,
                          list(selected),package_path,prepare,match,defaults_only=defaults_only,
                          project_revision=rec.revision)
            _atomic(launch.plan,json.dumps(binding.host_plan(),ensure_ascii=False,allow_nan=False).encode("utf-8"))
            if selected and not prepare:
                state["last_application"]={"run_id":launch.run_id,"generation":launch.generation,
                                           "status":"pending","timestamp":_now(),"error":None}
                self._save(rec,state)
            self.active.add(launch.key)
            return launch

    def finish(self,rec,launch,*,error=None,post=False):
        if launch is None:return
        with self.lock:
            try:
                state=self._state(rec)
                if state["generation"]!=launch.generation:return
                if launch.selected and not launch.prepare_only:
                    receipt=""
                    if launch.receipt.is_file():receipt=_read_bound(launch.receipt,64*1024).decode("utf-8",errors="replace")
                    status,_,report=receipt.partition("\n")
                    loaded=status=="loaded"
                    # New native receipts expose actual matched/readback counts;
                    # do not confuse the static candidate report with live proof.
                    verified=re.search(r"\breadbacks=(\d+)\b",report) if loaded else None
                    actual_matched=re.search(r"\bmatched=(\d+)\b",report) if loaded else None
                    state["last_application"]={"run_id":launch.run_id,"generation":launch.generation,
                        "status":"loaded" if loaded else "failed","timestamp":_mtime(launch.receipt) if receipt else _now(),
                        "error":None if loaded else report.strip() or error or "未收到原生调音成功回执",
                        "report":report.strip() if loaded else None,"match":_receipt_match(launch.match),
                        "verified":int(verified.group(1)) if verified else None,
                        "actual_matched":int(actual_matched.group(1)) if actual_matched else None}
                snapshot_name="default_snapshot" if launch.defaults_only else "snapshot"
                error_name=snapshot_name+"_error"
                state[error_name]=None
                start_kind="prepare_defaults" if launch.defaults_only else ("prepare_only" if launch.prepare_only else "cold_start")
                candidates=[(launch.end,"post_run"),(launch.start,start_kind)] if post else [(launch.start,start_kind)]
                found=False
                for path,kind in candidates:
                    if not path.is_file():continue
                    try:
                        plan=json.loads(_read_bound(launch.plan).decode("utf-8"))
                        package=decode_runtime_dump(_read_bound(path),plan)
                        catalog={(tuple(s["instance_path"]),s["slot"]):s for s in launch.binding.slots}
                        present={(e.instance_path,e.slot) for g in package.groups for e in g.entries}
                        if kind=="cold_start":
                            launch.registered_runtime_slots=frozenset(present)
                        categories=sorted({catalog[k]["category"] for k in present})
                        omitted=[]; reasons={}
                        for key,row in catalog.items():
                            if key in present:continue
                            reason=row.get("reason") if not row.get("host_candidate") else "Runtime 未注册或不可重放的数值槽"
                            reason=reason or "不属于可重放调音数据"
                            reasons[reason]=reasons.get(reason,0)+1
                            if len(omitted)<100:omitted.append({k:row[k] for k in ("instance_path","slot","data_id","category")}|{"reason":reason})
                        metadata=package.to_dict()["groups"][0]["metadata"]
                        state[snapshot_name]={"directory":launch.directory.name,"file":path.name,
                            "captured_at":_mtime(path),"run_id":launch.run_id,"kind":kind,
                            "project_revision":launch.project_revision,
                            "categories":categories+["all"],"formats":["json","binary","dump"],
                            "compatibility":dict(package.compatibility),"entry_count":sum(len(g.entries) for g in package.groups),
                            "value_semantics":SEMANTICS,"selected_group_ids":launch.selected,
                            "target_reads":metadata.get("target_reads"),"effective_reads":metadata.get("effective_reads"),
                            "omitted_count":sum(reasons.values()),"omitted_reason_counts":reasons,"omitted":omitted,
                            "omitted_truncated":sum(reasons.values())>len(omitted),
                            "selection_generation":launch.generation}
                        found=True;break
                    except Exception as exc:state[error_name]=str(exc)
                if not found and not state[error_name]:
                    state[error_name]=error or "原生宿主未产生可导出的数值快照（可能无可用注册槽）"
                self._save(rec,state)
            finally:self.active.discard(launch.key)

    @staticmethod
    def _snapshot_is_stale(rec,state,snap,key):
        # Historic dumps may lack project_revision. They remain readable but
        # cannot assert they represent current defaults/configuration.
        return (snap.get("project_revision")!=rec.revision or getattr(rec,"dirty",False)
                or (key=="snapshot" and (snap.get("hot_stale",False)
                    or snap.get("selection_generation")!=state.get("generation"))))

    @staticmethod
    def _snapshot_key(source):
        if source=="current":return "snapshot"
        if source=="default":return "default_snapshot"
        raise EditorTuningError("Unknown snapshot source.")

    def _snapshot_data(self,rec,source,*,expected_run_id=None):
        # Caller holds self.lock. Never resolve fragment identities against a
        # fresh mutable graph: the dump is bound to the captured trusted plan.
        key=self._snapshot_key(source)
        state=self._state(rec);snap=state.get(key)
        if not snap:raise EditorTuningError("暂无实际 Runtime 快照，请先准备读取或运行",409)
        if expected_run_id is not None and expected_run_id!=snap.get("run_id"):
            raise EditorTuningError("快照已更新，请刷新数据片段列表。",409)
        directory=self._dir(rec)/snap["directory"]
        path=directory/snap["file"];plan_path=directory/"host.plan.json"
        if (directory.parent!=self._dir(rec) or directory.resolve()!=directory.absolute()
                or path.parent!=directory or path.resolve()!=path.absolute() or plan_path.resolve()!=plan_path.absolute()):
            raise EditorTuningError("快照路径不安全",409)
        raw=_read_bound(path);plan=json.loads(_read_bound(plan_path).decode("utf-8"))
        package=decode_runtime_dump(raw,plan)
        return snap,plan,package,self._snapshot_is_stale(rec,state,snap,key)

    @staticmethod
    def _fragment_reason(entry,slot):
        # decode_runtime_dump already confirms the original registration,
        # identity, dtype/shape and finite values. Range is only enforced by
        # ordinary package preflight, so avoid offering an out-of-range value
        # as a replayable fragment.
        if not slot.get("host_candidate"):return slot.get("reason") or "not replayable"
        values=entry["value"] if entry["shape"] else [entry["value"]]
        limits=slot.get("range")
        if limits and any(not limits[0]<=v<=limits[1] for v in values):
            return "value outside declared range"
        return None

    def fragment_catalog(self,rec,source="current"):
        with self.lock:
            snap,plan,package,stale=self._snapshot_data(rec,source)
            catalog={(tuple(s["instance_path"]),s["slot"]):s for s in plan["tuning_binding"]["slots"]}
            rows=[]
            for entry in package.to_dict()["groups"][0]["entries"]:
                slot=catalog[(tuple(entry["instance_path"]),entry["slot"])]
                reason=self._fragment_reason(entry,slot)
                # Bounded preview; coefficients remain complete in the export.
                value=entry["value"]
                rows.append({k:entry[k] for k in ("instance_path","slot","dtype","shape")} |
                    {"data_id":slot["data_id"],"category":slot["category"],"count":slot["count"],
                     "component":slot["component"],"policy":slot["policy"],
                     "preview":value[:6] if entry["shape"] else value,
                     "selectable":reason is None,"reason":reason})
            return {"project_id":rec.name,"source":source,
                    "snapshot":{k:v for k,v in snap.items() if k not in ("directory","file")} |
                               {"stale":stale},
                    "rows":rows,"eligible_count":sum(r["selectable"] for r in rows)}

    def export_fragment(self,rec,fmt,source,expected_run_id,entries):
        if fmt not in {"json","binary"}:
            raise EditorTuningError("Data fragments use portable JSON or ORPHTUNE.")
        if not isinstance(expected_run_id,str) or not expected_run_id:
            raise EditorTuningError("Data fragment export requires a snapshot run ID.")
        if not isinstance(entries,list) or not 1<=len(entries)<=65536:
            raise EditorTuningError("Select at least one actual data ID (maximum 65536).")
        keys=set()
        for row in entries:
            if (not isinstance(row,dict) or set(row)!={"instance_path","slot"}
                    or not isinstance(row["instance_path"],list) or not row["instance_path"]
                    or not isinstance(row["slot"],str) or not row["slot"]
                    or any(not isinstance(x,str) or not x for x in row["instance_path"])):
                raise EditorTuningError("Invalid data fragment instance path or slot.")
            key=(tuple(row["instance_path"]),row["slot"])
            if key in keys:raise EditorTuningError("Duplicate selected data ID.")
            keys.add(key)
        with self.lock:
            snap,plan,package,_=self._snapshot_data(rec,source,expected_run_id=expected_run_id)
            obj=package.to_dict();g=obj["groups"][0]
            catalog={(tuple(s["instance_path"]),s["slot"]):s for s in plan["tuning_binding"]["slots"]}
            chosen=[]
            for entry in g["entries"]:
                key=(tuple(entry["instance_path"]),entry["slot"])
                if key not in keys:continue
                reason=self._fragment_reason(entry,catalog[key])
                if reason:raise EditorTuningError(f"{key}: {reason}",409)
                chosen.append(entry)
            if len(chosen)!=len(keys):
                raise EditorTuningError("Selected data ID not present in the captured Runtime snapshot.",409)
            g["entries"]=chosen
            g["id"]="runtime-fragment"
            g["name"]="Runtime data fragment"
            if "array_layouts" in g["metadata"]:
                g["metadata"]["array_layouts"]=[row for row in g["metadata"]["array_layouts"]
                    if (tuple(row["instance_path"]),row["slot"]) in keys]
            g["metadata"].update({"category":"selected","snapshot_kind":snap["kind"],
                "snapshot_run_id":snap["run_id"],"captured_at":snap["captured_at"],
                "source_entry_count":snap["entry_count"],"exported_entry_count":len(chosen),
                "selected_group_ids":snap.get("selected_group_ids",[])})
            package=parse_package(obj)
            if fmt=="json":return encode_json(package),"data-fragment.json","application/json"
            return encode_binary(package),"data-fragment.ophtune","application/octet-stream"

    def export(self,rec,fmt,category,source="current"):
        if fmt not in {"json","binary","dump"} or category not in {"tuning","runtime","all"}:
            raise EditorTuningError("未知调音文件格式或类别")
        with self.lock:
            snap,plan,package,_=self._snapshot_data(rec,source)
            obj=package.to_dict();g=obj["groups"][0]
            if category!="all":
                catalog={(tuple(s["instance_path"]),s["slot"]):s["category"] for s in plan["tuning_binding"]["slots"]}
                g["entries"]=[e for e in g["entries"] if catalog[(tuple(e["instance_path"]),e["slot"])]==category]
                if not g["entries"]:raise EditorTuningError("该类别没有实际注册数值槽",409)
                g["metadata"]["category"]=category
            # Keep catalog-axis metadata scoped to the exported entries.
            if 'array_layouts' in g['metadata']:
                keys={(tuple(e['instance_path']),e['slot']) for e in g['entries']}
                g['metadata']['array_layouts']=[row for row in g['metadata']['array_layouts']
                    if (tuple(row['instance_path']),row['slot']) in keys]
            g["metadata"].update({
                "category":category,"snapshot_kind":snap["kind"],"captured_at":snap["captured_at"],
                "source_entry_count":snap["entry_count"],"exported_entry_count":len(g["entries"]),
                "omitted_count":snap.get("omitted_count",0),"omitted_reason_counts":snap.get("omitted_reason_counts",{}),
                "selected_group_ids":snap.get("selected_group_ids",[]),
            })
            package=parse_package(obj)
            if fmt=="json":return encode_json(package),"runtime-tuning.json","application/json"
            if fmt=="binary":return encode_binary(package),"runtime-tuning.ophtune","application/octet-stream"
            return encode_runtime_dump(package,plan),"runtime-tuning.opdump","application/octet-stream"
