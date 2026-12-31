/** Conversion between project documents (with subcomponents) and React Flow views. */
import { PLACEHOLDER_ID, placeholderPorts } from './placeholder';
import { t as $t } from './i18n';

export const SUB_PREFIX = 'sub:';

export const isSubRef = (component) => component?.startsWith(SUB_PREFIX);
export const subIdOf = (component) => component.slice(SUB_PREFIX.length);
export const subViewKey = (subId) => `${SUB_PREFIX}${subId}`;

const graphToViewDocument = (graph, subIds) => ({
  ...(graph || { nodes: [], connections: [] }),
  nodes: (graph?.nodes || []).map((node) => ({
    ...node,
    component: subIds.has(node.component) ? subViewKey(node.component) : node.component,
  })),
});

/** Default parameter values from a component manifest's parameter schema. */
export function defaultParams(component) {
  const params = {};
  for (const p of component.parameters || []) {
    if (p.default !== undefined) params[p.id] = p.default;
  }
  return params;
}

/** 宿主交付握手由完整 PCM 提交原子更新，不是可编辑的设计配置。 */
export function isHostDeliveryStatus(parameter, data) {
  return [...(data.manifestPorts || []), ...(data.ports || [])]
    .some((port) => port.host_binding?.access === 'write'
      && port.host_binding.status === parameter.id);
}

export function designParams(data) {
  const params = { ...(data.params || {}) };
  for (const parameter of data.parameters || []) {
    if (isHostDeliveryStatus(parameter, data) && Object.prototype.hasOwnProperty.call(params, parameter.id))
      params[parameter.id] = false;
  }
  return params;
}

/** Resolve a manifest expression like 'param:channels' against node params. */
export function resolveExprValue(expr, params, component) {
  if (typeof expr === 'string' && expr.startsWith('param:')) {
    const pid = expr.slice(6);
    if (params && params[pid] !== undefined) return params[pid];
    const p = (component?.parameters || []).find((sp) => sp.id === pid);
    return p?.default;
  }
  return expr;
}

/** 控制链路 handle id 前缀：ctl:<paramId>（与音频端口 handle 严格区分）。 */
export const CTL_PREFIX = 'ctl:';
export const AUTO_PARAMETER_HANDLE = `${CTL_PREFIX}@auto`;
export const isParameterValueSource = (id) => id === 'orpheus.builtin.parameter_source';
export const scalarParameterHandle = (type) => ['float', 'int', 'bool'].includes(type) ? `${CTL_PREFIX}${type}_value` : null;
export const BRIDGE_COMPONENT = 'orpheus.builtin.access_bridge';
export const LEGACY_UART_COMPONENT = 'orpheus.builtin.uart_link';
export const isControlHandle = (h) => typeof h === 'string' && h.startsWith(CTL_PREFIX);
export const ctlParamId = (h) => (isControlHandle(h) ? h.slice(CTL_PREFIX.length) : h);

export const DRIVE_IN = 'drv:in';
export const DRIVE_OUT = 'drv:out';
export const isDriveHandle = (handle) => typeof handle === 'string' && handle.startsWith('drv:');
export const isDriveEdge = (edge) => edge.type === 'drive'
  || isDriveHandle(edge.sourceHandle) || isDriveHandle(edge.targetHandle);

/** 执行引脚由框架提供；复合组件边界同样可调用，配置节点不参与。 */
export function driveHandles(data, flowMode) {
  if (flowMode !== 'task_sequence' || !data || data.missing || data.bridgeConfig
    || data.declaredInterfaces
    || data.component === LEGACY_UART_COMPONENT
    || data.component === BRIDGE_COMPONENT || data.component === PLACEHOLDER_ID
    || data.packageType === 'placeholder') return [];
  return data.clockSource ? [DRIVE_OUT] : [DRIVE_IN, DRIVE_OUT];
}

/** 第一阶段仅允许无环执行图；根是否为时钟源由编译器做最终校验。 */
export function validateDriveConnection(nodes, edges, params, flowMode) {
  const source = nodes.find((node) => node.id === params.source);
  const target = nodes.find((node) => node.id === params.target);
  if (params.sourceHandle !== DRIVE_OUT || params.targetHandle !== DRIVE_IN)
    return $t('执行引脚只能从执行输出连接到执行输入，不能与数据或控制引脚混连');
  if (!driveHandles(source?.data, flowMode).includes(DRIVE_OUT)
    || !driveHandles(target?.data, flowMode).includes(DRIVE_IN))
    return $t('执行连接仅支持任务驱动模式下的可执行节点；时钟源没有执行输入');
  if (!source.data.clockSource)
    return $t('入口箭头必须从驱动源本体发出；普通组件沿数据连接自动传播驱动');
  const driveEdges = edges.filter(isDriveEdge);
  if (driveEdges.some((edge) => edge.source === params.source && edge.target === params.target))
    return $t('执行连接已存在');
  if (driveEdges.some((edge) => edge.target.startsWith(`${params.target}__`)))
    return $t('目标组件已有内部驱动入口，请修改现有汇总线，不能重复启动内部实例');
  const pending = [params.target];
  const visited = new Set();
  while (pending.length) {
    const id = pending.pop();
    if (id === params.source) return $t('执行连接不能形成循环（当前阶段仅支持执行 DAG）');
    if (visited.has(id)) continue;
    visited.add(id);
    driveEdges.filter((edge) => edge.source === id).forEach((edge) => pending.push(edge.target));
  }
  return null;
}

export function resolvedDriveEdges(nodes, edges) {
  const calls = edges.filter(isDriveEdge);
  const inferred = [];
  const endpointKey = (edge) => JSON.stringify([
    edge.source, edge.sourceHandle, edge.target, edge.targetHandle,
  ]);
  const endpoints = new Set(calls.map(endpointKey));
  const explicitTargets = new Set(calls.map((edge) => edge.target));
  const pairs = new Set(calls.map((edge) => `${edge.source}:${edge.target}`));
  const byId = new Map(nodes.map((node) => [node.id, node]));
  for (const edge of edges) {
    if (isDriveEdge(edge) || edge.type === 'control'
      || edge.data?.propagate_drive === false) continue;
    const sourcePort = byId.get(edge.source)?.data.ports?.find((port) => port.id === edge.sourceHandle);
    const targetPort = byId.get(edge.target)?.data.ports?.find((port) => port.id === edge.targetHandle);
    if (byId.get(edge.source)?.data.declaredInterfaces || sourcePort?.drive_port_no !== undefined) {
      if (sourcePort?.drive_port_no !== undefined && targetPort?.process === true
        && !endpoints.has(endpointKey(edge))) {
        inferred.push({
          source: edge.source, target: edge.target,
          sourceHandle: edge.sourceHandle, targetHandle: edge.targetHandle,
        });
        endpoints.add(endpointKey(edge));
      }
      continue;
    }
    if (targetPort?.process === false || explicitTargets.has(edge.target)
      || pairs.has(`${edge.source}:${edge.target}`)) continue;
    const propagates = (port) => port
      && (port.propagate_drive ?? ['audio', 'bulk'].includes(port.type));
    if (!propagates(sourcePort) || !propagates(targetPort)) continue;
    inferred.push({ source: edge.source, target: edge.target });
    pairs.add(`${edge.source}:${edge.target}`);
  }
  return [...inferred, ...calls];
}

/** 圆点表示声明可达的入口/分频域，不表示本拍执行或会合去重。 */
export function driveMemberships(nodes, edges, flowMode, entryDomains = []) {
  const memberships = Object.fromEntries(nodes.map((node) => [node.id, []]));
  if (flowMode !== 'task_sequence') return memberships;
  const calls = resolvedDriveEdges(nodes, edges);
  const outgoing = new Map(nodes.map((node) => [node.id, []]));
  calls.forEach((edge) => outgoing.get(edge.source)?.push(edge));
  const pending = nodes.filter((node) => node.data.clockSource).map((node) => ({
    node: node.id, source: node, every: 1, phase: 0, path: [],
  }));
  entryDomains.forEach(({ node, domain }) => pending.push({
    node, source: { id: domain.sourceId, data: { label: domain.sourceLabel } },
    every: domain.every, phase: domain.phase, path: [],
  }));
  const seen = new Set();
  while (pending.length) {
    const current = pending.pop();
    if (!memberships[current.node] || current.path.includes(current.node)) continue;
    const domainId = `${current.source.id}:${current.every}:${current.phase}`;
    const key = `${current.node}:${domainId}`;
    if (seen.has(key)) continue;
    seen.add(key);
    let hash = 0;
    for (const char of domainId) hash = (hash * 31 + char.charCodeAt(0)) >>> 0;
    memberships[current.node].push({
      id: domainId, color: `hsl(${hash % 360}, 75%, 55%)`,
      label: $t("{0} · 每{1}拍 · 相位{2}", [current.source.data.label || current.source.id, current.every, current.phase]),
      sourceId: current.source.id, sourceLabel: current.source.data.label || current.source.id,
      every: current.every, phase: current.phase,
    });
    for (const edge of outgoing.get(current.node) || []) {
      const every = edge.data?.every ?? 1;
      const phase = edge.data?.phase ?? (every - 1);
      pending.push({
        node: edge.target, source: current.source,
        every: current.every * every, phase: current.phase + current.every * phase,
        path: [...current.path, current.node],
      });
    }
  }
  return memberships;
}

function flattenedDriveMemberships(views, flowMode) {
  const instances = new Map();
  const flatNodes = [];
  const flatEdges = [];
  const contexts = [];
  const childView = (node) => isSubRef(node.data.component || '')
    ? node.data.component : subViewKey(node.data.component || '');
  const visit = (viewId, prefix, lineage, stack) => {
    if (stack.includes(viewId)) return;
    const view = views[viewId];
    contexts.push({ view, prefix });
    for (const node of view.nodes) {
      const id = prefix + node.id;
      const path = [...lineage, { viewId, nodeId: node.id }];
      const childId = childView(node);
      instances.set(id, { node, path, childId: views[childId] ? childId : null });
      if (views[childId]) visit(childId, `${id}__`, path, [...stack, viewId]);
      else flatNodes.push({ ...node, id });
    }
  };
  visit('main', '', [], []);
  const endpoint = (id, portId, seen = []) => {
    const instance = instances.get(id);
    if (!instance || seen.includes(`${id}:${portId}`)) return null;
    const port = instance.node.data.ports?.find((entry) => entry.id === portId);
    if (!instance.childId) return { id, portId, blocked: port?.propagate_drive === false };
    if (!port?.maps_to) return null;
    const separator = port.maps_to.indexOf(':');
    const inner = endpoint(`${id}__${port.maps_to.slice(0, separator)}`,
      port.maps_to.slice(separator + 1), [...seen, `${id}:${portId}`]);
    return inner && { ...inner, blocked: inner.blocked || port.propagate_drive === false };
  };
  const driveTargets = (id, direction) => {
    const instance = instances.get(id);
    if (!instance) return [];
    if (!instance.childId) return [id];
    const mapped = (instance.node.data.ports || []).filter((port) => port.direction === direction)
      .map((port) => endpoint(id, port.id)?.id).filter(Boolean);
    if (mapped.length) return [...new Set(mapped)];
    const view = views[instance.childId];
    const occupied = new Set(view.edges.filter((edge) => edge.type !== 'control')
      .map((edge) => direction === 'input' ? edge.target : edge.source));
    return view.nodes.filter((node) => !occupied.has(node.id))
      .flatMap((node) => driveTargets(`${id}__${node.id}`, direction));
  };
  for (const { view, prefix } of contexts) {
    for (const edge of view.edges) {
      if (edge.type === 'control') continue;
      const source = prefix + edge.source;
      const target = prefix + edge.target;
      if (isDriveEdge(edge)) {
        for (const from of driveTargets(source, 'output')) {
          for (const to of driveTargets(target, 'input')) {
            flatEdges.push({ ...edge, source: from, target: to });
          }
        }
      } else {
        const from = endpoint(source, edge.sourceHandle);
        const to = endpoint(target, edge.targetHandle);
        if (from && to) flatEdges.push({
          ...edge, source: from.id, target: to.id,
          sourceHandle: from.portId, targetHandle: to.portId,
          data: { ...edge.data, propagate_drive: edge.data?.propagate_drive !== false
            && !(from.blocked || to.blocked) },
        });
      }
    }
  }
  const flatMarks = driveMemberships(flatNodes, flatEdges, flowMode);
  const marks = Object.fromEntries(Object.entries(views).map(([id, view]) =>
    [id, Object.fromEntries(view.nodes.map((node) => [node.id, []]))]));
  for (const node of flatNodes) {
    for (const { viewId, nodeId } of instances.get(node.id).path) {
      for (const domain of flatMarks[node.id]) {
        if (!marks[viewId][nodeId].some((entry) => entry.id === domain.id))
          marks[viewId][nodeId].push(domain);
      }
    }
  }
  return marks;
}

export function driveMembershipsForViews(views, flowMode) {
  if (flowMode === 'task_sequence' && views.main?.edges.some((edge) => isDriveEdge(edge)
    && (edge.source.includes('__') || edge.target.includes('__'))))
    return flattenedDriveMemberships(views, flowMode);
  const marks = Object.fromEntries(Object.entries(views).map(([id, view]) =>
    [id, driveMemberships(view.nodes, view.edges, flowMode)]));
  if (flowMode !== 'task_sequence') return marks;
  const parents = {};
  for (const [viewId, view] of Object.entries(views)) {
    for (const node of view.nodes) {
      const component = node.data.component || '';
      const childId = isSubRef(component) ? component : subViewKey(component);
      if (!views[childId]) continue;
      (parents[childId] ||= []).push({
        viewId, nodeId: node.id,
        entries: (node.data.ports || []).filter((port) => port.direction === 'input' && port.maps_to)
          .map((port) => port.maps_to.split(':')[0]),
      });
    }
  }
  for (let pass = 0; pass < Object.keys(views).length; pass++) {
    let changed = false;
    for (const [viewId, references] of Object.entries(parents)) {
      const view = views[viewId];
      const called = new Set(view.edges.filter((edge) => edge.type !== 'control').map((edge) => edge.target));
      const entries = view.nodes.filter((node) => !called.has(node.id) && !node.data.clockSource);
      const entryDomains = references.flatMap(({ viewId: parentId, nodeId, entries: mappedEntries }) =>
        (mappedEntries.length ? mappedEntries : entries.map((node) => node.id)).flatMap((node) =>
          (marks[parentId][nodeId] || []).map((domain) => ({ node, domain }))));
      const next = driveMemberships(view.nodes, view.edges, flowMode,
        entryDomains);
      if (JSON.stringify(next) !== JSON.stringify(marks[viewId])) {
        marks[viewId] = next;
        changed = true;
      }
    }
    if (!changed) break;
  }
  return marks;
}

/** 折叠视图只汇总绘制跨层入口；原始边与声明顺序始终留在工程视图中。 */
export function projectDriveEdgesForView(nodes, edges) {
  const ids = nodes.map((node) => node.id);
  const direct = [];
  const groups = new Map();
  for (const edge of edges) {
    if (!isDriveEdge(edge)) {
      direct.push(edge);
      continue;
    }
    const source = visibleDriveNodeId(edge.source, ids);
    const target = visibleDriveNodeId(edge.target, ids);
    if (source === edge.source && target === edge.target) {
      direct.push(edge);
      continue;
    }
    if (!source || !target || source === target) continue;
    const every = edge.data?.every ?? 1;
    const phase = edge.data?.phase ?? (every - 1);
    const id = `drive-projection-${source}-${target}-${every}-${phase}`;
    if (!groups.has(id)) groups.set(id, {
      ...edge, id, source, target, selectable: false, deletable: false, updatable: false,
      data: { every, phase, entryEdgeIds: [], entryRefs: [] },
    });
    const group = groups.get(id);
    group.data.entryEdgeIds.push(edge.id);
    group.data.entryRefs.push(edge.target);
  }
  return [...direct, ...groups.values()];
}

export function driveTimingFields(data = {}) {
  return {
    ...(data.every !== undefined ? { every: data.every } : {}),
    ...(data.phase !== undefined ? { phase: data.phase } : {}),
    ...(data.call_order !== undefined ? {call_order:data.call_order} : {}),
  };
}

export function driveTimingLabel(data = {}) {
  const every = data.every ?? 1;
  const phase = data.phase ?? (every - 1);
  return every !== 1 || phase !== 0 ? $t("每{0}次·相位{1}", [every, phase]) : '';
}

export function reconnectDriveEdge(edge, params) {
  return {
    ...params, type: 'drive', id: `ed-${params.source}:out-${params.target}:in`,
    ...(edge?.data ? { data: { ...edge.data } } : {}),
  };
}

export function flowDriveConnections(edges) {
  return (edges || []).filter((edge) => isDriveEdge(edge) && (
    (edge.sourceHandle === DRIVE_OUT && edge.targetHandle === DRIVE_IN)
    || (edge.sourceHandle && edge.targetHandle
      && !isDriveHandle(edge.sourceHandle) && !isDriveHandle(edge.targetHandle))
  )).map((edge) => ({
    from: `${edge.source}:${edge.sourceHandle === DRIVE_OUT ? 'out' : edge.sourceHandle}`,
    to: `${edge.target}:${edge.targetHandle === DRIVE_IN ? 'in' : edge.targetHandle}`,
    ...driveTimingFields(edge.data),
  }));
}

// Local, resolved declared-port fan-out only. The true compiler call graph
// remains authoritative across alias/composite/macro boundaries. Explicit
// same-endpoint declarations override inferred calls and inherit their rank.
export const physicalDriveHandle = handle => handle===DRIVE_OUT?'out':handle===DRIVE_IN?'in':handle;
export const callOutletKey = (node,port) => JSON.stringify([node,physicalDriveHandle(port)]);
const callEndpointKey = e => JSON.stringify([e.source,physicalDriveHandle(e.sourceHandle),e.target,physicalDriveHandle(e.targetHandle)]);
const validOrder = n=>Number.isInteger(n)&&n>=0&&n<=2147483647;

export function localCallGroups(nodes,edges,{resolvedIds,blockedOutlets=new Set(),inactiveNodes=new Set()}={}) {
  const byId=new Map(nodes.map(n=>[n.id,n]));
  const groups=new Map(), byEdge=new Map(), endpoints=new Map();
  const known=n=>!!n && (!resolvedIds || resolvedIds.has(n.id));
  const lookup=(n,port)=>n?.data.ports?.find(p=>p.id===physicalDriveHandle(port));
  for (const e of edges) {
    if(e.type==='control'||isControlHandle(e.sourceHandle)||isControlHandle(e.targetHandle))continue;
    const src=byId.get(e.source), dst=byId.get(e.target), sp=lookup(src,e.sourceHandle),tp=lookup(dst,e.targetHandle);
    const explicit=isDriveEdge(e);
    const declared=sp?.drive_port_no!==undefined&&tp?.process===true;
    const legacyExplicit=explicit&&e.sourceHandle===DRIVE_OUT&&e.targetHandle===DRIVE_IN;
    if(!explicit && (e.data?.propagate_drive===false || !declared))continue;
    if(!declared&&!legacyExplicit&&!explicit)continue;
    const key=callOutletKey(e.source,e.sourceHandle);
    let g=groups.get(key);
    if(!g){g={source:e.source,port:physicalDriveHandle(e.sourceHandle),rows:[],editable:true,reason:null};groups.set(key,g)}
    if(!known(src)||!known(dst)||(!declared&&!legacyExplicit)||e.data?.entryEdgeIds?.length||
      blockedOutlets.has(key)||inactiveNodes.has(e.source)||inactiveNodes.has(e.target)||isSubRef(dst?.data.component)||dst?.data.packageType==='composite'||!!tp?.maps_to){
      g.editable=false;g.reason='unresolved';
    }
    const endpoint=callEndpointKey(e);
    let row=endpoints.get(endpoint);
    if(!row){row={key:endpoint,ids:[],explicit:null,inferred:null,target:e.target,targetPort:physicalDriveHandle(e.targetHandle)};endpoints.set(endpoint,row);g.rows.push(row)}
    if(explicit){if(row.explicit){g.editable=false;g.reason='conflict'}row.explicit=e}
    else {if(row.inferred){g.editable=false;g.reason='conflict'}row.inferred=e}
    row.ids.push(e.id);
  }
  // An unclassified ordinary edge to an unknown endpoint from the same outlet
  // may become a call when resolved; never renumber its known siblings yet.
  for(const e of edges){
    const key=callOutletKey(e.source,e.sourceHandle),g=groups.get(key);
    if(!g||e.type==='control'||e.data?.propagate_drive===false)continue;
    const target=byId.get(e.target),source=byId.get(e.source);
    const possibleLegacy=!isDriveEdge(e)&&!source?.data.declaredInterfaces&&lookup(source,e.sourceHandle)?.drive_port_no===undefined;
    if(possibleLegacy||!known(target)||!lookup(target,e.targetHandle)&&!isDriveHandle(e.targetHandle)){
      g.editable=false;g.reason='unresolved';
    }
  }
  for(const [key,g] of groups){
    const ranks=new Set();
    for(const row of g.rows){
      row.edge=row.explicit||row.inferred;
      row.rank=row.explicit?.data?.call_order??row.inferred?.data?.call_order;
      const a=row.explicit?.data?.call_order,b=row.inferred?.data?.call_order;
      if(a!==undefined&&b!==undefined&&a!==b||row.rank!==undefined&&(!validOrder(row.rank)||ranks.has(row.rank))){
        g.editable=false;g.reason='conflict';
      }
      if(row.rank!==undefined)ranks.add(row.rank);
    }
    // Inferred in document order, then explicit in their own document order.
    const index=new Map(edges.map((e,i)=>[e.id,i]));
    g.rows.sort((a,b)=>(Number(a.rank===undefined)-Number(b.rank===undefined))||
      ((a.rank??0)-(b.rank??0))||Number(!!a.explicit)-Number(!!b.explicit)||index.get(a.edge.id)-index.get(b.edge.id));
    g.rows.forEach((row,i)=>{
      row.ordinal=g.editable?i+1:null;
      row.groupKey=key;
      row.ids.forEach(id=>byEdge.set(id,{group:g,row,show:id===row.edge.id}));
    });
  }
  return {groups,byEdge};
}

export function reorderLocalCallGroup(edges,group,edgeId,offset){
  if(!group?.editable||![1,-1].includes(offset))return edges;
  const rows=[...group.rows],from=rows.findIndex(row=>row.ids.includes(edgeId)),to=from+offset;
  if(from<0||to<0||to>=rows.length)return edges;
  [rows[from],rows[to]]=[rows[to],rows[from]];
  const ranks=new Map(rows.flatMap((row,i)=>row.ids.map(id=>[id,i])));
  return edges.map(edge=>ranks.has(edge.id)?{...edge,data:{...edge.data,call_order:ranks.get(edge.id)}}:edge);
}

export function driveSequenceTargets(nodes, edges, source) {
  const calls = resolvedDriveEdges(nodes, edges);
  const called = new Set(calls.map((edge) => edge.target));
  const upstream = new Set([source]);
  const pending = [source];
  while (pending.length) {
    const id = pending.pop();
    for (const edge of calls) {
      if (edge.target !== id || upstream.has(edge.source)) continue;
      upstream.add(edge.source);
      pending.push(edge.source);
    }
  }
  return nodes.flatMap(({ id, data }) => {
    if (upstream.has(id) || called.has(id) || data.clockSource || data.missing) return [];
    return (data.ports || []).filter((port) => port.direction === 'input' && port.process === true)
      .map((port) => ({ node: id, port: port.id, endpoint: `${id}:${port.id}`, label: `${data.label} · ${port.id}` }));
  });
}

function visibleDriveNodeId(id, ids) {
  if (ids.includes(id)) return id;
  return ids.filter((node) => id.startsWith(`${node}__`))
    .sort((a, b) => b.length - a.length)[0];
}

export function removeFlowEdgesForNodes(nodes, edges, removedIds) {
  const allIds = nodes.map((node) => node.id);
  const removed = new Set(removedIds);
  return edges.filter((edge) => {
    const source = isDriveEdge(edge) ? visibleDriveNodeId(edge.source, allIds) : edge.source;
    const target = isDriveEdge(edge) ? visibleDriveNodeId(edge.target, allIds) : edge.target;
    return !removed.has(source) && !removed.has(target);
  });
}

/** 复制选中子图时保留三类内部连线，粘贴时统一重映射节点与边 ID。 */
export function copyFlowSelection(view, selectedIds) {
  const ids = new Set(selectedIds);
  const allIds = view.nodes.map((node) => node.id);
  return JSON.parse(JSON.stringify({
    nodes: view.nodes.filter((node) => ids.has(node.id)),
    edges: view.edges.filter((edge) => {
      const source = isDriveEdge(edge) ? visibleDriveNodeId(edge.source, allIds) : edge.source;
      const target = isDriveEdge(edge) ? visibleDriveNodeId(edge.target, allIds) : edge.target;
      return ids.has(source) && ids.has(target);
    }),
  }));
}

export function pasteFlowSelection(view, clipboard, offset = 40) {
  const ids = new Set(view.nodes.map((node) => node.id));
  const mapping = {};
  const nodes = clipboard.nodes.map((node) => {
    let id = `${node.id}_copy`;
    let index = 2;
    while (ids.has(id)) id = `${node.id}_copy${index++}`;
    ids.add(id);
    mapping[node.id] = id;
    return { ...node, id, selected: true,
      position: { x: node.position.x + offset, y: node.position.y + offset },
      data: { ...node.data, label: node.data.label === node.id ? id : node.data.label } };
  });
  nodes.forEach((node) => {
    node.data.alters = (node.data.alters || []).filter((id) => mapping[id]).map((id) => mapping[id]);
  });
  const oldIds = clipboard.nodes.map((node) => node.id);
  const edges = clipboard.edges.map((edge) => {
    const remap = (endpoint) => {
      const owner = isDriveEdge(edge) ? visibleDriveNodeId(endpoint, oldIds) : endpoint;
      return mapping[owner] + endpoint.slice(owner.length);
    };
    const source = remap(edge.source);
    const target = remap(edge.target);
    return {
      ...edge,
      id: `copy-${edge.type || 'audio'}-${source}:${edge.sourceHandle}-${target}:${edge.targetHandle}`,
      source, target, selected: false,
    };
  });
  return {
    nodes: [...view.nodes.map((node) => ({ ...node, selected: false })), ...nodes],
    edges: [...view.edges, ...edges],
  };
}

/**
 * 求值形状声明（[int | 'param:xxx', ...]）为具体维度。
 * 返回 int[]（[] 表示标量）；任一元素求值失败（非有限整数）返回 null。
 */
export function resolveShape(shapeList, params, component) {
  if (!Array.isArray(shapeList) || shapeList.length === 0) return [];
  const dims = [];
  for (const el of shapeList) {
    const v = resolveExprValue(el, params, component);
    const n = typeof v === 'number' ? v : parseInt(v, 10);
    if (!Number.isFinite(n)) return null;
    dims.push(n);
  }
  return dims;
}

/** 形状的可读文本：标量 '·'、'[2]'、'[2×2]'；求值失败（null）→ '?'。 */
export function shapeText(shape) {
  if (shape === null || shape === undefined) return '?';
  if (shape.length === 0) return '·';
  return `[${shape.join('×')}]`;
}

/** 两个求值后的形状是否严格相等（null 视为不相等）。 */
export function shapeEquals(a, b) {
  if (a === null || b === null || a === undefined || b === undefined) return false;
  return a.length === b.length && a.every((v, i) => v === b[i]);
}

/**
 * Expand a component's ports for given node params: a port with `count`
 * (e.g. param:channels) is replicated as <id>0..<id>N-1 (variable pins).
 */
export function resolvePorts(component, params) {
  if (component?.id === PLACEHOLDER_ID) return placeholderPorts(params?.interface);
  const ports = [];
  for (const p of component?.ports || []) {
    if (p.count !== undefined) {
      const countValue = parseInt(resolveExprValue(p.count, params, component), 10);
      if (p.optional === true && countValue === 0) continue;
      const n = Math.max(1, countValue || 1);
      for (let i = 0; i < n; i++) {
        const { count, ...rest } = p;
        ports.push({ ...rest, id: `${p.id}${i}`,
          ...(p.drive_port_no === undefined ? {} : { drive_port_no: p.drive_port_no + i }) });
      }
    } else {
      ports.push(p);
    }
  }
  return ports;
}

/** Present a subcomponent definition like a catalog component. */
export function subCatalogEntry(sub) {
  return {
    id: subViewKey(sub.id),
    name: sub.name || sub.id,
    description: sub.description || '',
    version: '',
    ports: (sub.ports || []).map((p) => ({ ...p })),
    parameters: (sub.public_parameters || []).map((p) => ({
      ...p,
      ...(p.direction === 'input'
        ? { update_policy: p.update_policy || 'immediate' }
        : { readback: true, access: 'read' }),
    })),
    sub: true,
  };
}

export function mergedCatalog(globalComponents, subsMeta) {
  return [...globalComponents, ...subsMeta.map(subCatalogEntry)];
}

/** alters 按无向关系归并为连通组；忽略不存在节点和单成员组。 */
export function alterGroups(nodes) {
  const byId = new Map((nodes || []).map((node) => [node.id, node]));
  const visited = new Set();
  const groups = [];
  for (const node of nodes || []) {
    if (visited.has(node.id)) continue;
    const members = [];
    const pending = [node.id];
    while (pending.length) {
      const id = pending.pop();
      if (visited.has(id) || !byId.has(id)) continue;
      visited.add(id);
      members.push(id);
      const current = byId.get(id);
      for (const alternate of current.data?.alters || []) pending.push(alternate);
      for (const candidate of nodes || []) {
        if ((candidate.data?.alters || []).includes(id)) pending.push(candidate.id);
      }
    }
    if (members.length > 1) groups.push(members.sort());
  }
  return groups.sort((left, right) => left[0].localeCompare(right[0]));
}

/** 将一个 alter 组的 flow 坐标包围盒转换为当前 viewport 下的屏幕坐标。 */
export function alterGroupScreenBounds(nodes, memberIds, viewport, padding = 18) {
  const members = (nodes || []).filter((node) => memberIds.includes(node.id));
  if (members.length < 2) return null;
  const left = Math.min(...members.map((node) => node.position.x));
  const top = Math.min(...members.map((node) => node.position.y));
  const right = Math.max(...members.map((node) => node.position.x + (node.width || 180)));
  const bottom = Math.max(...members.map((node) => node.position.y + (node.height || 96)));
  const zoom = viewport?.zoom || 1;
  return {
    left: (viewport?.x || 0) + left * zoom - padding,
    top: (viewport?.y || 0) + top * zoom - padding - 22,
    width: (right - left) * zoom + padding * 2,
    height: (bottom - top) * zoom + padding * 2 + 22,
  };
}

/** graph {nodes, connections} + 顶层 control_connections -> { nodes, edges } for React Flow. */
export function graphToFlow(graph, catalogById, controlConnections = [], bridges = [], algorithmProjection = {}, driveConnections = []) {
  const nodes = (graph?.nodes || []).map((n) => {
    const comp = catalogById[n.component];
    return {
      id: n.id,
      type: 'orpheus',
      position: { x: n.position?.x ?? 100, y: n.position?.y ?? 100 },
      data: {
        label: n.label || n.id,
        component: n.component,
        missing: !comp,
        params: n.params || {},
        task: n.task || 'default',
        clockSource: !!comp?.clock_source,
        declaredInterfaces: !!comp?.declared_interfaces,
        ports: resolvePorts(comp, n.params),
        manifestPorts: comp?.ports || [],
        parameters: comp?.parameters || [],
        bulkSlots: comp?.bulk_slots || [],
        packageType: comp?.package_type || 'source',
        blockers: comp?.blockers || [],
        todos: n.todos || [],
        // 替代组声明（同图内节点 id 列表）与组件平台标签，往返保留
        alters: Array.isArray(n.alters) ? n.alters : [],
        compileCondition: n.compile_condition || "",
        platforms: comp?.platforms || [],
        bridgeConfig: !!comp?.bridge_config || n.component === LEGACY_UART_COMPONENT,
      },
    };
  });
  for (const bridge of bridges || []) {
    const comp = catalogById[BRIDGE_COMPONENT];
    nodes.push({
      id: bridge.id,
      type: 'orpheus',
      position: { x: bridge.position?.x ?? 100, y: bridge.position?.y ?? 100 },
      data: {
        label: bridge.id,
        component: BRIDGE_COMPONENT,
        missing: !comp,
        params: {
          transport: bridge.transport,
          codec: bridge.codec || 'olink',
          enabled: bridge.enabled !== false,
          ...(bridge.params || {}),
        },
        task: 'default',
        clockSource: false,
        ports: [],
        parameters: comp?.parameters || [],
        packageType: comp?.package_type || 'source',
        blockers: comp?.blockers || [],
        alters: [],
        platforms: [],
        bridgeConfig: true,
      },
    });
  }
  const edges = (graph?.connections || []).map((c) => {
    const [source, sourceHandle] = c.from.split(':');
    const [target, targetHandle] = c.to.split(':');
    return { id: `e-${c.from}-${c.to}`, source, target, sourceHandle, targetHandle,
      ...(c.propagate_drive === false || c.call_order !== undefined ? { data: { ...(c.propagate_drive===false?{propagate_drive:false}:{}), ...(c.call_order!==undefined?{call_order:c.call_order}:{}) } } : {}) };
  });
  // 控制连接 → 控制边（id 前缀 ec- 避免与音频边冲突；handle 带 ctl: 前缀）
  const controlEdges = (controlConnections || []).map((c) => {
    const [source, srcParam] = c.from.split(':');
    const [target, dstParam] = c.to.split(':');
    return {
      id: `ec-${c.from}-${c.to}`,
      source,
      target,
      sourceHandle: `${CTL_PREFIX}${srcParam}`,
      targetHandle: `${CTL_PREFIX}${dstParam}`,
      type: 'control',
    };
  });
  const driveEdges = (driveConnections || []).map((connection) => {
    const [source, sourcePort] = connection.from.split(':');
    const [target, targetPort] = connection.to.split(':');
    // 与子图展开规则一致，只有旧式 out → in 才可能使用节点级执行引脚。
    // 复合组件没有 declaredInterfaces 标记，具名连接必须保留两端的原始 ID。
    const legacy = sourcePort === 'out' && targetPort === 'in'
      && !nodes.find((node) => node.id === source)?.data.declaredInterfaces;
    return {
      id: `ed-${connection.from}-${connection.to}`,
      source, target,
      sourceHandle: legacy ? DRIVE_OUT : sourcePort,
      targetHandle: legacy ? DRIVE_IN : targetPort,
      type: 'drive',
      data: driveTimingFields(connection),
    };
  });
  return { nodes, edges: [...edges, ...controlEdges, ...driveEdges] };
}

/** React Flow nodes/edges -> graph {nodes, connections}（控制边不进 connections，由 viewsToDoc 单独写回顶层段）。 */
export function flowToGraph(nodes, edges) {
  return {
    nodes: nodes.map((n) => ({
      id: n.id,
      component: isSubRef(n.data.component) ? subIdOf(n.data.component) : n.data.component,
        task: n.data.task || 'default',
      params: designParams(n.data),
      position: { x: Math.round(n.position.x), y: Math.round(n.position.y) },
      ...(n.data.label && n.data.label !== n.id ? { label: n.data.label } : {}),
      // alters 非空数组时写回节点，空则省略
      ...(Array.isArray(n.data.alters) && n.data.alters.length ? { alters: n.data.alters } : {}),
      ...(n.data.compileCondition ? { compile_condition: n.data.compileCondition } : {}),
      ...(n.data.todos?.length ? { todos: n.data.todos } : {}),
    })),
    connections: edges
      .filter((edge) => edge.sourceHandle && edge.targetHandle && edge.type !== 'control'
        && !isControlHandle(edge.sourceHandle) && !isControlHandle(edge.targetHandle)
        && !isDriveEdge(edge))
      .map((e) => ({
        from: `${e.source}:${e.sourceHandle}`,
        to: `${e.target}:${e.targetHandle}`,
        ...(e.data?.propagate_drive === false ? { propagate_drive: false } : {}),
        ...(e.data?.call_order !== undefined ? {call_order:e.data.call_order}:{}),
      })),
  };
}

/**
 * project document -> { views, subsMeta }.
 * views: { main: {nodes, edges}, 'sub:<id>': {nodes, edges}, ... }
 */
function* documentViewEntries(doc, globalComponents) {
  const subsMeta = (doc.subcomponents || []).map((s) => ({
    id: s.id,
    name: s.name || s.id,
    description: s.description || '',
    ports: s.ports || [],
    public_parameters: s.public_parameters || [],
    task_entries: s.task_entries,
    read_only: !!s.read_only,
  }));
  const catalogById = Object.fromEntries(
    mergedCatalog(globalComponents, subsMeta).map((c) => [c.id, c])
  );
  const subIds = new Set(subsMeta.map((sub) => sub.id));
  yield ['main', graphToFlow(
      graphToViewDocument(doc.graph, subIds), catalogById,
      doc.control_connections, doc.bridges, doc.algorithm_projection, doc.drive_connections
    )];
  for (const s of doc.subcomponents || []) {
    yield [subViewKey(s.id), graphToFlow(
      graphToViewDocument(s.graph, subIds), catalogById, [], [], {}, s.graph?.drive_connections
    )];
  }
  return subsMeta;
}

function applyEdgeLabels(view, labels = []) {
  const byEndpoints = new Map(labels.map(({ from, to, label }) => [JSON.stringify([from, to]), label]));
  for (const edge of view.edges) {
    if (edge.type === 'control' || isDriveEdge(edge)) continue;
    const label = byEndpoints.get(JSON.stringify(edgeEndpoints(edge)));
    if (label) edge.data = { ...edge.data, signalLabel: label };
  }
}

function edgeEndpoints(edge) {
  return [`${edge.source}:${edge.sourceHandle}`, `${edge.target}:${edge.targetHandle}`];
}

export function docToViews(doc, globalComponents) {
  const entries = documentViewEntries(doc, globalComponents);
  const views = {};
  let entry = entries.next();
  while (!entry.done) {
    applyNodeUi(entry.value[1], doc.layout?.node_ui?.[entry.value[0]]);
    applyEdgeLabels(entry.value[1], doc.layout?.edge_labels?.[entry.value[0]]);
    views[entry.value[0]] = entry.value[1];
    entry = entries.next();
  }
  return { views, subsMeta: entry.value };
}

export async function docToViewsAsync(doc, globalComponents, { onProgress, signal } = {}) {
  const views = {};
  const total = 1 + (doc.subcomponents || []).length;
  let completed = 0;
  let nodeCount = 0;
  const checkCancelled = () => {
    if (signal?.aborted) throw new DOMException($t('工程载入已取消'), 'AbortError');
  };
  const yieldForPaint = () =>
    new Promise((resolve) => requestAnimationFrame(() => setTimeout(resolve, 0)));
  checkCancelled();
  onProgress?.({ completed, total, nodeCount });
  await yieldForPaint();
  const entries = documentViewEntries(doc, globalComponents);
  let lastYield = performance.now();
  while (true) {
    checkCancelled();
    const entry = entries.next();
    if (entry.done) return { views, subsMeta: entry.value };
    const [key, view] = entry.value;
    applyNodeUi(view, doc.layout?.node_ui?.[key]);
    applyEdgeLabels(view, doc.layout?.edge_labels?.[key]);
    views[key] = view;
    completed += 1;
    nodeCount += view.nodes.length;
    onProgress?.({ completed, total, nodeCount });
    if (performance.now() - lastYield >= 8) {
      await yieldForPaint();
      lastYield = performance.now();
    }
  }
}

/** views + subsMeta + base document -> full project document. */
export function viewsToDoc(views, subsMeta, baseDoc) {
  const mainNodes = views.main?.nodes || [];
  const isBridgeNode = (node) => node.data.component === BRIDGE_COMPONENT
    || node.data.component === LEGACY_UART_COMPONENT;
  const bridgeNodes = mainNodes.filter(isBridgeNode);
  const graphNodes = mainNodes.filter((node) => !isBridgeNode(node));
  const graphNodeIds = new Set(graphNodes.map((node) => node.id));
  const doc = {
    ...baseDoc,
    graph: flowToGraph(
      graphNodes,
      (views.main?.edges || []).filter(
        (edge) => graphNodeIds.has(edge.source) && graphNodeIds.has(edge.target)
      )
    ),
  };
  // 即使删除最后一个端口，也保留模型身份与所有环境里的旧接线。
  const models = subsMeta.filter(s => baseDoc.models?.includes(s.id) || s.ports.some(p => p.model_port));
  if (models.length || baseDoc.models) doc.models = models.map(s => s.id);
  const nodeUi = {};
  const edgeLabels = {};
  for (const [viewKey, view] of Object.entries(views)) {
    nodeUi[viewKey] = Object.fromEntries(view.nodes.filter((node) => node.data.interfaceUi)
      .map((node) => [node.id, node.data.interfaceUi]));
    const entries = view.edges.flatMap((edge) => {
      if (!edge.data?.signalLabel || edge.type === 'control' || isDriveEdge(edge)) return [];
      const [from, to] = edgeEndpoints(edge);
      return [{ from, to, label: edge.data.signalLabel }];
    });
    if (entries.length) edgeLabels[viewKey] = entries;
  }
  const inlineLayout = { ...baseDoc?.layout };
  delete inlineLayout.file;
  doc.layout = { version: 1, views: {}, ...inlineLayout, node_ui: nodeUi, edge_labels: edgeLabels };
  if (bridgeNodes.length > 0) {
    doc.bridges = bridgeNodes.map((node) => {
      const params = { ...(node.data.params || {}) };
      const legacy = node.data.component === LEGACY_UART_COMPONENT;
      const transport = legacy ? 'uart' : String(params.transport || 'uart');
      const codec = legacy ? 'olink' : String(params.codec || 'olink');
      const enabled = legacy ? true : params.enabled !== false;
      if (!legacy) {
        delete params.transport;
        delete params.codec;
        delete params.enabled;
      }
      return {
        id: node.id,
        transport,
        codec,
        enabled,
        ...(Object.keys(params).length ? { params } : {}),
        position: { x: Math.round(node.position.x), y: Math.round(node.position.y) },
      };
    });
  } else {
    delete doc.bridges;
  }
  // 控制连接只存在于主图：剥掉 ctl: 前缀写回顶层段，空则省略。
  const controlEdges = (views.main?.edges || []).filter(
    (edge) => edge.type === 'control'
      && isControlHandle(edge.sourceHandle)
      && isControlHandle(edge.targetHandle)
  );
  if (controlEdges.length > 0) {
    doc.control_connections = controlEdges.map((edge) => ({
      from: `${edge.source}:${ctlParamId(edge.sourceHandle)}`,
      to: `${edge.target}:${ctlParamId(edge.targetHandle)}`,
    }));
  } else {
    delete doc.control_connections;
  }
  const driveConnections = flowDriveConnections(views.main?.edges);
  if (driveConnections.length) {
    doc.drive_connections = driveConnections;
  } else {
    delete doc.drive_connections;
  }
  if (subsMeta.length > 0) {
    doc.subcomponents = subsMeta.map((sub) => {
      const view = views[subViewKey(sub.id)] || { nodes: [], edges: [] };
      const internalDrive = flowDriveConnections(view.edges);
      return {
        id: sub.id,
        name: sub.name,
        description: sub.description || '',
        ...(sub.read_only ? { read_only: true } : {}),
        ports: sub.ports,
        ...(sub.public_parameters?.length ? { public_parameters: sub.public_parameters } : {}),
        ...(sub.task_entries !== undefined ? { task_entries: sub.task_entries } : {}),
        graph: {
          ...flowToGraph(view.nodes, view.edges),
          ...(internalDrive.length ? { drive_connections: internalDrive } : {}),
        },
      };
    });
  } else {
    delete doc.subcomponents;
  }
  return doc;
}

// Only explicit NodeResizer changes become layout choices. Observer measurements
// (including canvas density changes) never persist an accidental geometry.
export function manualNodeSizes(nodes, changes) {
  const sizes = new Map(changes.filter(change => change.type === 'dimensions'
    && change.updateStyle === true && validNodeSize(change.dimensions))
    .map(change => [change.id, { width: change.dimensions.width, height: change.dimensions.height }]));
  if (!sizes.size) return nodes;
  return nodes.map(node => sizes.has(node.id) ? {
    ...node, data: { ...node.data, interfaceUi: { ...node.data.interfaceUi, size: sizes.get(node.id) } },
  } : node);
}

function validNodeSize(size) {
  return Number.isFinite(size?.width) && size.width > 0
    && Number.isFinite(size?.height) && size.height > 0;
}

function applyNodeUi(view, saved) {
  for (const node of view.nodes) {
    const settings = saved?.[node.id];
    if (!settings) continue;
    node.data.interfaceUi = settings;
    if (validNodeSize(settings.size)) node.style = { ...node.style, ...settings.size };
  }
}
