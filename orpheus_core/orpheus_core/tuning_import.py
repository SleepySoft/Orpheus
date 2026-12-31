"""Read-only model-aware tuning inspection and normalized transaction planning."""
from copy import deepcopy
from dataclasses import dataclass
import hashlib
import json
import math
import struct
from .compiler import GraphCompiler
from .component_definition import configuration_conditions_match
from .parameter_catalog import kind_of
from .subgraph import flatten_project_with_sources
from .tuning_package import decode_package, select_groups, parse_package, TuningPackage

class TuningImportError(ValueError):
    pass


def digest(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(',', ':'),
                                     ensure_ascii=False, allow_nan=False).encode()).hexdigest()


def refs(obj):
    if isinstance(obj, str):
        return {obj[6:]} if obj.startswith('param:') else set()
    if isinstance(obj, dict):
        return set(obj.get('when', {}) if isinstance(obj.get('when'), dict) else ()) | set().union(*(refs(v) for v in obj.values()))
    if isinstance(obj, (tuple, list)):
        return set().union(*(refs(v) for v in obj))
    return set()


@dataclass
class ModelBinding:
    compatibility: dict
    slots: list
    plan: object
    flat: object
    sources: dict
    registry: object
    target: object
    backend: str

    def describe(self):
        return {'compatibility': self.compatibility, 'target': self.plan.target,
                'backend': self.backend, 'slots': self.slots}

    def host_plan(self):
        # Unmodified compiled plan plus trusted source-path to existing Data ID map.
        # The native host must still resolve/check actual prepared runtime slots.
        return {**self.plan.__dict__, 'tuning_binding': self.describe()}


def _inspect(flat, sources, registry, target, backend, compiled_plan=None):
    flat.debug_mode = False
    compiler = GraphCompiler(registry)
    plan = compiled_plan if compiled_plan is not None else compiler.compile(flat, target=target, backend=backend)
    if plan.model_releases or plan.model_port_sources:
        sources = dict(sources)
        for node, path in plan.model_port_sources.items():
            if node not in plan.node_configs or sources.setdefault(node, tuple(path)) != tuple(path):
                raise TuningImportError('invalid or ambiguous instance mapping')
        for release in plan.model_releases:
            sources[release["root"]] = (release["instance"], "@port/" + release["target"])
            sources[release["sink"]] = (release["instance"], "@port/" + release["release"])
    if plan.ignored_nodes or len(set(sources.values())) != len(sources) or any(n not in sources for n in plan.node_configs):
        raise TuningImportError('invalid or ambiguous instance mapping')
    ids = {(r['node'], r['key']): r for r in plan.id_map}
    if len(ids) != len(plan.id_map) or len({r['id'] for r in plan.id_map}) != len(ids):
        raise TuningImportError('ambiguous slot identity')
    bound = {(r['dst_node'], r['dst_param']) for r in plan.control_links}
    bound.update((r['dst_node'], r['dst_slot']) for r in plan.control_links if r.get('dst_slot'))
    bound.update((n, p['slot']) for n, c in plan.node_configs.items() for p in c.get('host_ports', []))
    # 快照目标由任务边界独占，不能作为独立标定值或就绪信号写入。
    for cfg in plan.node_configs.values():
        for key in ('snapshot_request', 'snapshot_response'):
            spec = cfg.get(key)
            if spec:
                bound.update((spec['dst'], spec[field]) for field in ('write', 'ready'))
    uncertain = {r['node'] for r in plan.graph_parameter_slots}
    for edge in flat.graph.connections:
        n, p = edge.to_ref.node_id, edge.to_ref.port_id
        sig = plan.node_configs.get(n, {}).get('port_signatures', {}).get(p, {})
        if sig.get('type') == 'bulk' and sig.get('timing') == 'latest':
            uncertain.add(n)
    excluded, slots, effective_bulk_policies, unapproved_nonpersistent = {}, [], {}, set()
    flattened_bulk = {}
    for module in plan.modules:
        for point in compiler._module_data_points(plan, module):
            n, k = point['node'], point['id']; row = ids[n, k]
            cid = plan.node_configs[n]['component']; manifest = registry.get(cid).manifest
            init = point.get('initialization') or {}; role = kind_of(point)
            dtype = {'float':'f32', 'int':'i32', 'bool':'bool', 'f32':'f32', 'i32':'i32'}.get(point.get('type', 'float'))
            count = row['count']; shape = list(point.get('shape') or ([count] if row['form'] == 'BULK' else []))
            policy = point.get('update_policy', init.get('update_policy', 'immediate'))
            # A private prepare-time initializer and its registered numeric
            # resource have different lifecycle contracts. Keep the established
            # v1 compatibility projection (initializer policy), but publish
            # explicit live resource policy for the actual host binder below.
            bulk_policy = (init.get('bulk') or {}).get('update_policy') if shape else None
            if bulk_policy is not None:
                effective_bulk_policies[n, k] = bulk_policy
                policy = init.get('update_policy', 'immediate')
            elif shape and init.get('persistent') is False:
                unapproved_nonpersistent.add((n,k))
            structural = refs(manifest)
            reason = None
            if role not in ('setting','bulk') or row['kind'] not in ('TUNE','RTC') or point.get('access') == 'read' or init.get('access') == 'read':
                reason = 'not a writable setting or coefficient slot'
            elif point.get('affects_signature') or init.get('affects_signature') or k in structural or init.get('id') in structural:
                reason = 'structural parameter'

            elif point.get('options') or init.get('options') or (policy == 'restart_required' and dtype in ('i32','bool') and not shape):
                reason = 'configuration selector or restart-required integer/boolean'
            elif n in plan.model_port_sources or (n,k) in bound or (n,init.get('id')) in bound or n in uncertain:
                reason = 'graph or host bound; independent ownership not proven'
            elif not dtype or policy not in ('immediate','block_boundary','smoothed','transactional','restart_required'):
                reason = 'unsupported dtype or policy'
            elif len(shape) > 1:
                reason = 'multi-axis catalog v1 shape not supported by prepared runtime dispatcher'
            elif shape and (any(type(x) is not int or x < 1 for x in shape) or math.prod(shape) != count):
                reason = 'unresolved shape'
            runtime_discovery = bool(point.get('runtime') and not (isinstance(init.get('bulk'), dict) and init['bulk'].get('auto_register') is True))
            host_candidate = reason is None
            requires_runtime_discovery = bool(host_candidate and runtime_discovery)
            # A valid declared flat storage resource may expose row-major
            # data for an original multidimensional catalog after the old v1
            # identity has been calculated. No extra reason may be bypassed.
            if (reason == 'multi-axis catalog v1 shape not supported by prepared runtime dispatcher'
                    and bulk_policy in ('immediate','block_boundary','smoothed','transactional')
                    and dtype in ('f32','i32') and all(type(x) is int and x>0 for x in shape)
                    and math.prod(shape)==count and point.get('runtime')):
                flattened_bulk[n,k] = (shape,runtime_discovery)
            if requires_runtime_discovery:
                reason = 'active BULK registration must be confirmed by prepared runtime'
            category = {'TUNE':'tuning','RTC':'runtime','PROBE':'probe','STATE':'state','CUSTOM':'custom'}[row['kind']]
            startup = k if not reason and not point.get('runtime') and role == 'setting' and not shape else None
            slots.append(dict(instance_path=list(sources[n]), node=n, slot=k, component=cid, data_id=row['id'], dtype=dtype,
                              count=count, shape=shape, kind=role, id_kind=row['kind'], category=category, policy=policy, access=point.get('access'),
                              host_candidate=host_candidate, requires_runtime_discovery=requires_runtime_discovery,
                              range=point.get('range', init.get('range')), initializer=init.get('id'), startup_key=startup,
                              double_bank=row['double_bank'], eligible=reason is None, reason=reason))
            if host_candidate:
                excluded.setdefault(n,set()).add(init.get('id') or k)
    slots.sort(key=lambda r:(r['instance_path'],r['slot']))
    # Bridge graph/plan hashes intentionally include configured values, unlike tuning compatibility.
    # Recompute from the structural plan; do not reuse those value-sensitive hashes.
    structure={k:v for k,v in plan.__dict__.items() if k not in ('backend','implementations','warnings','id_map','node_configs','bridge_identity','execution_environment','execution_project_revision')}
    # 路径已纳入 graph_sha256，不重复写入计划指纹，保持旧工程兼容。
    structure.pop('model_port_sources', None)
    # 没有模型释放的已有工程保持原有调音包指纹。
    if not plan.model_releases:
        structure.pop('model_releases', None)
    structure['node_configs']={n:{**c,'params':{k:v for k,v in c['params'].items() if k not in excluded.get(n,set())}} for n,c in plan.node_configs.items()}
    idmap=[{k:v for k,v in r.items() if k != 'name'} for r in plan.id_map]
    compatibility=dict(graph_sha256=digest({'schema':1,'paths':sources,'slots':slots,'plan':structure,'id_map':idmap}),plan_sha256=digest(structure),id_map_sha256=digest(idmap))
    # Keep the established version-1 fingerprint projection stable. Replay
    # admission is a lifecycle contract, not a new graph/slot identity.
    # Scalar restart_required settings may be read, but cannot be replayed
    # after Runtime prepare; BULK uses its existing registered writer.
    for slot in slots:
        if (slot['node'], slot['slot']) in effective_bulk_policies:
            slot['policy'] = effective_bulk_policies[slot['node'], slot['slot']]
        if slot['shape']:
            slot['hot_bulk_declared'] = (slot['node'], slot['slot']) in effective_bulk_policies
            slot['hot_bulk_candidate'] = (slot['node'], slot['slot']) not in unapproved_nonpersistent
        flat_projection=flattened_bulk.get((slot['node'],slot['slot']))
        if flat_projection is not None:
            original_shape, runtime_discovery=flat_projection
            slot.update(catalog_shape=list(original_shape),shape=[slot['count']],storage_order='row_major',
                        host_candidate=True,requires_runtime_discovery=runtime_discovery,eligible=not runtime_discovery,
                        reason='active BULK registration must be confirmed by prepared runtime' if runtime_discovery else None)
        if slot['host_candidate'] and slot['policy'] == 'restart_required' and not slot['shape']:
            slot.update(host_candidate=False, eligible=False, startup_key=None,
                        requires_runtime_discovery=False,
                        reason='prepare-time scalar configuration; not replayable after Runtime prepare')
        if not slot['shape']:
            cfg = plan.node_configs[slot['node']]
            manifest = registry.get(cfg['component']).manifest
            definitions = {p['id']: p for p in manifest.get('parameters', [])}
            condition = definitions.get(slot['initializer'] or slot['slot'], {}).get('replay_when', {})
            if condition:
                slot['replay_when'] = dict(condition)
            if slot['host_candidate'] and condition and not configuration_conditions_match(condition, definitions, cfg['params']):
                slot.update(host_candidate=False, eligible=False, startup_key=None,
                            requires_runtime_discovery=False,
                            reason='inactive scalar for current component configuration')
    return ModelBinding(compatibility,slots,plan,flat,sources,registry,target,backend)


def inspect_model(project, registry, *, target=None, backend='dynamic', compiled_plan=None):
    registry=project.registry or registry
    flat,sources=flatten_project_with_sources(deepcopy(project,{id(registry):registry}),registry)
    return _inspect(flat,sources,registry,target,backend,compiled_plan)


def preflight(binding,data,group_ids=None, *, allow_runtime_discovery=False, allow_empty=False):
    """Portable package identities are paths and slot names, not compiled numeric IDs.

    Fingerprints describe the originating model only. Select and validate before
    binding to the destination's current Data IDs; never use source Data IDs.
    """
    package=select_groups(data if isinstance(data,TuningPackage) else decode_package(data),group_ids)
    fingerprint_matches=all(binding.compatibility.get(k)==v for k,v in package.compatibility.items())
    catalog={(tuple(s['instance_path']),s['slot']):s for s in binding.slots}
    if len(catalog)!=len(binding.slots):
        raise TuningImportError('ambiguous slot identity')
    candidates={key for key,s in catalog.items() if s['eligible'] or (allow_runtime_discovery and s['host_candidate'])}
    operations=[]; seen=set(); arena=bytearray(); skipped=[]; file_only=0; incompatible=0
    for group in package.groups:
        for entry in group.entries:
            key=(entry.instance_path,entry.slot); slot=catalog.get(key)
            if key in seen:
                raise TuningImportError(f'duplicate instance/slot {key}')
            seen.add(key)
            reason=None
            if slot is None:
                reason='unknown instance/slot'
                category='file_only'
                file_only+=1
            else:
                category='incompatible'
                if key not in candidates:
                    reason=slot.get('reason') or 'not a writable eligible slot'
                elif (entry.dtype,tuple(entry.shape)) != (slot['dtype'],tuple(slot['shape'])):
                    reason='dtype/shape mismatch'
                else:
                    vals=list(entry.value) if entry.shape else [entry.value]
                    fmt={'f32':'f','i32':'i','bool':'?'}[entry.dtype]; width=struct.calcsize('<'+fmt)
                    try:
                        raw=struct.pack('<'+fmt*len(vals),*vals)
                        vals=list(struct.unpack('<'+fmt*len(vals),raw))
                    except (OverflowError, struct.error, TypeError):
                        reason='value not representable'
                    if not reason and (len(vals)!=slot['count'] or any(type(v) is float and not math.isfinite(v) for v in vals)):
                        reason='count or finite-value violation'
                    limits=slot['range']
                    if not reason and limits and any(not limits[0]<=v<=limits[1] for v in vals):
                        reason='value outside declared range'
                if reason:
                    incompatible+=1
            if reason:
                skipped.append(dict(group_id=group.id,instance_path=list(entry.instance_path),slot=entry.slot,category=category,reason=reason))
                continue
            offset=(len(arena)+width-1)//width*width
            if offset+len(raw)>64*1024*1024:
                raise TuningImportError('packed arena exceeds limit')
            arena.extend(bytes(offset-len(arena))); arena.extend(raw)
            operations.append(dict(group_id=group.id,**{k:slot[k] for k in ('instance_path','node','slot','data_id','dtype','shape','policy','category','startup_key')},value=vals if entry.shape else vals[0],offset=offset,byte_length=len(raw),alignment=width,count=len(vals)))
    model_only=len(candidates-seen)
    matched_groups={op['group_id'] for op in operations}
    empty_groups=[g.id for g in package.groups if g.id not in matched_groups]
    if empty_groups and not allow_empty:
        reasons='; '.join(f"{'/'.join(row['instance_path'])}.{row['slot']}: {row['reason']}" for row in skipped[:3])
        raise TuningImportError('no compatible entries in selected group(s): '+', '.join(empty_groups)+(f' ({reasons})' if reasons else ''))
    match=dict(fingerprint_matches=fingerprint_matches, file_count=len(seen), matched=len(operations),
               file_only=file_only, model_only=model_only, incompatible=incompatible,
               skipped=skipped[:100], skipped_truncated=len(skipped)>100, empty_groups=empty_groups)
    return dict(status='preflight_ok' if not empty_groups else 'no_match',compatibility=binding.compatibility,source_compatibility=dict(package.compatibility),match=match,groups=[g.id for g in package.groups],operations=operations,arena_bytes=len(arena),arena_sha256=hashlib.sha256(arena).hexdigest(),startup_plan_supported=bool(operations) and not empty_groups and all(op['startup_key'] is not None for op in operations),applied=False)


def bind_package(package, report):
    """Build a private, exact-current-binding transaction from a portable selection.
    Original packages/groups are immutable and remain available for future models."""
    if report['status']!='preflight_ok' or not report['operations']:
        raise TuningImportError('no compatible entries to bind')
    selected=select_groups(package,report['groups']).to_dict()
    keys={(op['group_id'],tuple(op['instance_path']),op['slot']) for op in report['operations']}
    selected['compatibility']=report['compatibility']
    for g in selected['groups']:
        g['entries']=[e for e in g['entries'] if (g['id'],tuple(e['instance_path']),e['slot']) in keys]
    return parse_package(selected)


def startup_plan(binding,report):
    if not report['startup_plan_supported'] or report['compatibility']!=binding.compatibility:
        raise TuningImportError('entries require native transaction; no startup plan')
    flat=deepcopy(binding.flat,{id(binding.registry):binding.registry})
    for op in report['operations']:
        flat.graph.nodes[op['node']].params[op['startup_key']]=op['value']
    updated=_inspect(flat,binding.sources,binding.registry,binding.target,binding.backend)
    if updated.compatibility!=binding.compatibility:
        raise TuningImportError('tuning changed structural compatibility')
    return updated.plan
