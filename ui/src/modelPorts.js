import { isSubRef, subIdOf, subViewKey } from './graphUtils';

export function modelDefinitions(doc, subs) {
  const ids = new Set(doc?.models || []);
  for (const sub of subs) if (sub.ports.some(p => p.model_port)) ids.add(sub.id);
  return ids;
}

// 未启用模型的旧工程仍可编辑普通顶层算法图。模型实例是环境图上的引用。
export function placementPolicy(doc, subs, activeView, catalog) {
  const ids = modelDefinitions(doc, subs);
  const separated = !!doc?.models || ids.size > 0;
  const environment = separated && activeView === 'main';
  const allows = component => {
    if (!separated) return true;
    if (isSubRef(component)) return environment ? ids.has(subIdOf(component)) : component !== activeView;
    return !!catalog[component] && (catalog[component].graph_role === 'environment') === environment;
  };
  return { ids, separated, environment, allows };
}

export function staleBindings(subs, view, ids) {
  const instances = new Map();
  for (const node of view.nodes) {
    const key = node.data.component;
    if (!isSubRef(key) || !ids.has(subIdOf(key))) continue;
    const sub = subs.find(s => subViewKey(s.id) === key);
    instances.set(node.id, (sub?.ports || []).filter(p => p.model_port));
  }
  const stale = (id, handle, direction) => instances.has(id)
    && !instances.get(id).some(p => p.id === handle && p.direction === direction);
  return view.edges.filter(e => stale(e.source, e.sourceHandle, 'output') || stale(e.target, e.targetHandle, 'input'));
}

export function withoutPort(ports, id) {
  return ports.filter(p => p.id !== id).map(p => {
    const deps = p.model_port?.requires;
    return deps?.includes(id) ? { ...p, model_port: { ...p.model_port, requires: deps.filter(k => k !== id) } } : p;
  });
}

const keys = ['graph', 'sample_rate', 'block_size', 'buffer_size', 'tasks', 'task_release_routes', 'model_deliveries', 'workbench', 'flow_mode', 'target',
  'debug_mode', 'control_connections', 'drive_connections', 'bridges', 'graph_parameter_slots',
  'clock_domains', 'trigger_groups', 'sport_bindings', 'algorithm_projection', 'active_compile_config', 'double_bank'];
export const environmentName = doc => doc.active_environment || '默认环境';

// 主图始终是当前环境。非活动的图仅保存部署字段，不复制模型定义。
export function switchEnvironment(doc, name, mode = 'switch') {
  const current = environmentName(doc);
  const saved = doc.environments || [];
  if (!name || name === current || (mode !== 'switch' && saved.some(e => e.name === name))) return doc;
  if (mode === 'rename') return { ...doc, active_environment: name };
  const take = Object.fromEntries(keys.filter(k => k in doc).map(k => [k, doc[k]]));
  const layout = Object.fromEntries(['views', 'node_ui', 'edge_labels'].map(k => [k, doc.layout?.[k]?.main]));
  const snapshot = { name: current, settings: take, layout };
  let next = saved.find(e => e.name === name);
  if (mode === 'copy') next = snapshot;
  if (mode === 'new') next = { settings: { graph: { nodes: [], connections: [] }, flow_mode: 'task_sequence',
    sample_rate: doc.sample_rate, block_size: doc.block_size, target: 'auto' } };
  if (!next) return doc;
  const result = { ...doc, active_environment: name, layout: { ...doc.layout },
    environments: [...saved.filter(e => e.name !== name), snapshot] };
  for (const k of keys) delete result[k];
  for (const k of Object.keys(layout)) {
    const value = { ...doc.layout?.[k] };
    if (next.layout?.[k] === undefined) delete value.main;
    else value.main = next.layout[k];
    result.layout[k] = value;
  }
  for (const key of keys) if (key in next.settings) result[key] = next.settings[key];
  return result;
}

export const modelKinds = [
  ['audio', 'input', '音频输入'], ['audio', 'output', '音频输出'],
  ['trigger', 'input', '驱动输入'], ['trigger', 'output', '驱动输出'], ['trigger', 'output', '任务释放', true],
];
export const kindLabel = p => (p.model_port?.release || p.release) ? '任务释放' : modelKinds.find(([t, d]) => t === p.type && d === p.direction)?.[2];
export const modelNodeId = id => '@port/' + id;
export const portSpec = p => p.type === 'audio' ? [p.channels + ' ch', p.sample_rate + ' Hz', p.block_size + ' 帧'].join(' · ')
  : p.model_port.release ? p.model_port.release.source + ' → ' + p.model_port.release.target
  : p.model_port.drive ? (p.model_port.drive.mode === 'triggered' ? '需触发型 · ' : '主动型 · ') + (p.model_port.drive.kind === 'event' ? '事件' : '周期') + ' · ' + p.model_port.drive.period_frames + ' 帧' : '纯触发';
export function portProjection(sub, nodes, editable) {
  const ports = (sub?.ports || []).filter(p => p.model_port);
  const left = Math.min(...nodes.map(n => n.position.x), 0) - 250;
  const right = Math.max(...nodes.map(n => n.position.x + (n.width || 220)), 0) + 100;
  const result = { nodes: [], edges: [] };
  const offsets = { input: 0, output: 0 };
  ports.forEach(p => {
    const y = offsets[p.direction]++ * 118;
    const id = modelNodeId(p.id);
    const input = p.direction === 'input';
    const [node, handle] = p.maps_to.split(':');
    result.nodes.push({ id, data: p, type: 'modelPort', draggable: editable, selectable: true, connectable: editable,
      deletable: editable, position: p.model_port.position || { x: input ? left : right, y } });
    const release = p.model_port.release;
    const deps = release ? [release.target] : p.model_port.requires || [];
    deps.forEach((key, index) => {
      if (!ports.some(q => q.id === key && q.direction === 'input')) return;
      result.edges.push({ id: 'relation/' + p.id + '/' + key, source: id, target: modelNodeId(key),
        sourceHandle: release ? 'request' : p.id, targetHandle: 'relation', selectable: false,
        deletable: false, updatable: false, label: release ? '释放 ' + key : '发布 ' + (index + 1),
        type: 'smoothstep', style: { stroke: release ? '#db9a4d' : '#2db4a7', strokeDasharray: '5 4' } });
    });
    if (!nodes.some(n => n.id === node)) return;
    const [source, sourceHandle, target, targetHandle] = input ? [id, p.id, node, handle] : [node, handle, id, p.id];
    result.edges.push({ id: 'wire' + id, source, sourceHandle, target, targetHandle, selectable: false,
      deletable: false, updatable: false, style: { stroke: p.type === 'audio' ? '#2db4a7' : '#af88ee', strokeWidth: 2 } });
  });
  return result;
}

export function portBindings(subs, view) {
  return view.nodes.flatMap(n => {
    const sub = subs.find(s => subViewKey(s.id) === n.data.component);
    return (sub?.ports || []).filter(p => p.model_port).map(p => {
      const input = p.direction === 'input';
      const links = view.edges.filter(e => input ? e.target === n.id && e.targetHandle === p.id
        : e.source === n.id && e.sourceHandle === p.id);
      return { sub, instance: n.id, p, links, peers: links.map(e => input
        ? e.source + ':' + e.sourceHandle : e.target + ':' + e.targetHandle) };
    });
  });
}

export function endpointOptions(nodes, direction, type, exclude) {
  return nodes.flatMap(node => node.id === exclude ? [] : (node.data.ports || [])
    .filter(p => p.direction === direction && (p.type || 'audio') === type)
    .map(port => ({ id: node.id + ':' + port.id, node, port })));
}

export function savedPort(port, draft) {
  const { id, name, type, direction, maps_to, channels, sample_rate, block_size, requires, kind, position } = draft;
  const model_port = { ...port?.model_port, name, position };
  if (type === 'trigger' && direction === 'input') {
    model_port.drive = { mode: draft.mode || 'active', kind, reference_rate: sample_rate, period_frames: block_size };
    model_port.requires = requires;
  }
  if (draft.release) model_port.release = { ...port?.model_port?.release, ...draft.snapshots, source: draft.source, target: draft.target };
  return { ...port, id, type, direction, maps_to, model_port,
    ...(type === 'audio' ? { channels, sample_rate, block_size, sample_format: 'f32' } : {}) };
}
