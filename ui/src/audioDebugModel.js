// 只能使用宿主给出的源实例链。含 "__" 的普通名字不具备路径语义。
// 每一层都在进入调试时的原图中核对；同一地址多次绑定宁可留空。
export function sourceBindings(views, nodes = []) {
  const byId = new Map();
  const byPath = new Map();
  const duplicates = new Set();
  for (const item of nodes) {
    const path = item.source_path;
    if (!Array.isArray(path) || !path.length || !path.every((x) => typeof x === 'string' && x)) continue;
    const trail = [{ viewKey: 'main' }];
    let viewKey = 'main';
    for (const id of path.slice(0, -1)) {
      const child = views[viewKey]?.nodes.find((n) => n.id === id)?.data.component;
      if (!child?.startsWith('sub:') || !views[child]) break;
      viewKey = child;
      trail.push({ viewKey: child, nodeId: id });
    }
    const leaf = path[path.length - 1];
    if (path.length !== trail.length || !views[viewKey]?.nodes.some((n) =>
      n.id === leaf && n.data.component === item.component)) continue;
    const key = JSON.stringify(path);
    if (byPath.has(key)) duplicates.add(key);
    const address = { id: item.id, path, trail, leaf, viewKey };
    byId.set(item.id, address);
    byPath.set(key, address);
  }
  duplicates.forEach((key) => byPath.delete(key));
  for (const [id, a] of byId) if (!byPath.has(JSON.stringify(a.path))) byId.delete(id);
  return { byId, byPath };
}

// 只在主图或明确进入的实例路径上选取。共享定义的默认搜索路径不是执行现场。
export function sourcePick(prefix, node) {
  return node?.id ? { path: prefix && [...prefix, node.id] } : null;
}

const fixtureParams = { float_value: '浮点值', int_value: '整数值', bool_value: '开关值' };

export function fixtureFieldsAt(views, path) {
  if (!path?.length) return [];
  let view = views.main;
  let node;
  for (const id of path) {
    node = view?.nodes.find((item) => item.id === id);
    if (!node) return [];
    view = views[node.data.component];
  }
  const resolve = (current, address, param, seen) => {
    const component = current.data.component;
    if (component === 'orpheus.builtin.parameter_fixture') {
      return Object.prototype.hasOwnProperty.call(fixtureParams, param) ? { path: address, param } : null;
    }
    if (seen.has(component)) return null;
    const output = current.data.parameters?.find((p) => p.id === param && p.direction === 'output');
    const [leaf, innerParam] = output?.maps_to?.split(':') || [];
    const child = views[component]?.nodes.find((item) => item.id === leaf);
    return child && resolve(child, [...address, leaf], innerParam, new Set([...seen, component]));
  };
  const fields = node.data.component === 'orpheus.builtin.parameter_fixture'
    ? Object.entries(fixtureParams).map(([id, name]) => ({ id, name })) : node.data.parameters || [];
  return fields.flatMap(({ id, name }) => {
    const field = resolve(node, path, id, new Set());
    return field ? [{ ...field, label: name || id, id }] : [];
  });
}

export const stateNames = {
  closed: '未建立', READY_PAUSED: '就绪 · 待启动', RUNNING: '运行中', PAUSED: '已暂停',
  DRAINING: '正在结束旧段', RESYNCING: '正在重新同步', STOPPING: '正在停止', STOPPED: '已停止',
};
export const boundaries = {
  HOST_SUBMIT_FAILED: '宿主输入提交失败', TASK_FAILED: '本拍任务执行失败', HOST_READ_FAILED: '宿主输出读取失败',
  QUEUE_OVERRUN: '交接队列过载 · 需回到现场开始新段', WORKER_FAILED: '执行线程故障 · 请结束调试',
  WAIT_INPUT: '等待连续输入，尚未收齐下一块', END: '段末 · 已无下一块',
  GAP: '缺口 · 不跨越缺块', INCOMPATIBLE: '输入不匹配 · 无法续拍',
};
export const eventNames = {
  BEFORE_BIND: '绑定前',
  ENTER: '进入调用', PUBLISH: '发布', RETURN: '调用返回', RESUME: '续调返回',
  TICK_BEGIN: '拍首', TICK_END: '拍末', FAULT: '调用故障',
};
export const stopPhaseChoices = [
  ['BEFORE_BIND', '绑定前'], ['ENTER', '绑定后／处理前'], ['PUBLISH', '输出发布'], ['RETURN', '调用完成'],
];
export function stopPhase(event, reason, portType) {
  if (!event?.kind) return '';
  if (reason === 'FAULT' || event.kind === 'FAULT') return '处理异常';
  if (event.kind === 'ENTRY_REJECTED') return '入口被拒绝';
  if (event.kind === 'BEFORE_BIND') return event.port ? `绑定前 · ${event.port}` : '绑定前';
  if (event.kind === 'ENTER') return event.port ? `入口 ${event.port}` : '入口';
  if (event.kind === 'PUBLISH') {
    const phase = portType === 'trigger' ? '触发'
      : portType === 'audio' ? (event.valid_frames === 0 ? '空块' : '输出') : '发布';
    return event.port ? `${phase} ${event.port}` : phase;
  }
  if (event.kind === 'RETURN') return '调用完成';
  return eventNames[event.kind] || event.kind;
}

export const nextAudioStep = ['next_audio', '下一处音频结果', '停在音频发布或音频终点'];
export const nextCallStep = ['next_call', '到下一节点', '到本拍下一个实际入口，遇停点或拍末先停'];
export const publishStep = ['step_delivery', '下一次发布', '停在本拍下一次发布，不等于下游已收到'];
export const tickStep = ['step_tick', '逐拍', '先到本拍末；已在拍末则执行下一完整块'];
export const continueStep = ['continue', '继续调试', '保持静音，推进到下一停点或缓存耗尽'];
export const callSteps = [
  ['step_into', '进入', '进入下一层调用；无子调用则停在返回处'],
  ['step_over', '越过', '停在当前调用返回处'],
  ['step_out', '跳出', '停在父调用恢复处'],
];

export function stepReason(s, op) {
  if (!s?.capabilities?.stepping) return '端点未提供真单步';
  if (s.state !== 'PAUSED' || !s.paused || s.draining || s.pause_id == null || s.run_id == null) return '请先暂停执行';
  if (boundaries[s.reason] && s.reason !== 'WAIT_INPUT') return boundaries[s.reason];
  if (s.host_replay?.terminal) return '本次宿主调试已结束';
  const current = s.current || {};
  if (op === 'step_tick' || op === 'continue') return '';
  if ((current.kind === 'TICK_END' || s.reason === 'WAIT_INPUT')
      && !(op === 'next_audio' && s.capabilities.next_audio_across_ticks)) return '拍末不可执行此拍内操作';
  if (op === 'next_call' || op === 'next_audio') return s.capabilities[op] && current.seq ? '' : '宿主未提供此单步操作';
  if (op === 'step_delivery') return current.seq ? '' : '尚未发生交付事件';
  if (current.kind === 'TICK_BEGIN' && op === 'step_into') return '';
  if (op === 'step_out') return current.parent_call_id && current.parent_emit_id ? '' : '没有父续调';
  if (!['ENTER', 'PUBLISH', 'RESUME'].includes(current.kind)) return '没有活动调用';
  return '';
}

// 旧宿主仅有单块摘要；未记录内容时不能声称是静音、未连接或受观察过滤。
export function inspectPorts(event, side) {
  if (!event) return [];
  if (event.inspection) return event.inspection[side] || [];
  if (!event.port && !event.samples?.length) return [];
  return [{ ...event, status: event.samples?.length ? 'captured' : 'unavailable' }];
}

function copyInspection(data) {
  const ports = (items = []) => items.map((p) => ({ ...p, samples: [...(p.samples || [])] }));
  return data && { ...data, driver: { ...data.driver }, inputs: ports(data.inputs), outputs: ports(data.outputs),
    state: { ...data.state }, settings: { ...data.settings } };
}

// 一个发布可能派发到多个子调用。必须用实际的父调用和发布标识，不能拿最近的全局输出。
export function parentPublication(events, child) {
  if (!child?.parent_emit_id || !child.parent_call_id) return null;
  const matches = events.filter((event) => event.kind === 'PUBLISH' && event.tick === child.tick
    && event.seq < child.seq && event.emit_id === child.parent_emit_id && event.call_id === child.parent_call_id
    && (!child.parent_publish_seq || event.seq === child.parent_publish_seq));
  return matches.length === 1 ? matches[0] : null;
}

// 执行游标与查看游标分开。相同事件绝不因重复轮询而再追加一次。
export function mergeTrace(previous, next) {
  if (!next?.session_id) return [];
  const events = new Map(previous.map((e) => [e.seq, e]));
  const remember = (event) => {
    if (!event?.kind || !Number.isSafeInteger(event.seq) || events.has(event.seq)) return;
    events.set(event.seq, { ...event, inspection: copyInspection(event.inspection),
      samples: [...(event.samples || [])], values: { ...event.values } });
  };
  (next.events || []).forEach(remember);
  remember(next.current);
  return Array.from(events.values()).sort((a, b) => a.seq - b.seq).slice(-128);
}

export function commandFields(s, op, fields, commandId) {
  return { ...fields, op, session_id: s.session_id, run_id: s.run_id, pause_id: s.pause_id, command_id: commandId,
    expected_state_revision: op === 'stop' || op === 'history' ? undefined : s.state_revision };
}
