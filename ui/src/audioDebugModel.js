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
export function sourcePick(prefix, node, edge) {
  const leaf = edge?.source || node?.id;
  if (!leaf) return null;
  return { path: prefix && [...prefix, leaf], port: edge?.type === 'audio' ? edge.sourceHandle || '' : '',
    ...(edge?.target && prefix ? { receiver: [...prefix, edge.target], inlet: edge.targetHandle } : {}) };
}

// 导入后工程可改名。只按已保存主图的演示结构推荐，不代替服务端校验，也不自动启动。
export function isHostReplayDemo(nodes) {
  if (!Array.isArray(nodes)) return false;
  const matches = (id, kind, mode) => nodes.some((node) => node.id === id
    && node.component === 'orpheus.builtin.' + kind && (mode == null || (node.params?.mode ?? 0) === mode));
  return matches('program_clock', 'task_source') && matches('vehicle', 'host_audio', 0)
    && matches('audio_in', 'host_audio', 0) && matches('select_ch0', 'channel_selector')
    && (matches('delay_program', 'delay_line') || nodes.some((n) => n.component === 'orpheus.builtin.audio_reblock_fifo'))
    && !nodes.some((n) => n.component === 'orpheus.builtin.device_in');
}

export function historyChannel(inputs, ch) {
  const source = inputs?.find((x) => ch >= x.channel_offset && ch < x.channel_offset + x.channels);
  return '声道 ' + (ch + 1) + (source ? ' · ' + source.node + ' 第 ' + (ch - source.channel_offset + 1) + ' 路' : '');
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
  ENTER: '进入调用', PUBLISH: '发布', RETURN: '调用返回', RESUME: '续调返回',
  TICK_BEGIN: '拍首', TICK_END: '拍末', FAULT: '调用故障',
};
export const publishStep = ['step_delivery', '下一次发布', '到本拍下一次成功发布；不承诺下游已经收到'];
export const steps = [
  ['step_into', '进入', '进入实际的下一层调用，无子调用则到返回处'],
  ['step_over', '越过', '到当前调用返回，同步下游可能已执行'],
  ['step_out', '跳出', '到父组件本次续调返回，其他分支可能先执行'],
  publishStep,
  ['step_tick', '逐拍', '拍内到本拍末；已在拍末则取紧接的完整块并执行一拍'],
  ['continue', '继续调试', '保持静音，按顺序消费同一段缓存，直到再次命中或无可用输入'],
];

export function stepReason(s, op) {
  if (!s?.capabilities?.stepping) return '端点未提供真单步';
  if (s.state !== 'PAUSED' || !s.paused || s.draining || s.pause_id == null || s.run_id == null) return '请先暂停执行';
  if (boundaries[s.reason] && s.reason !== 'WAIT_INPUT') return boundaries[s.reason];
  if (s.host_replay?.terminal) return '本次宿主调试已结束';
  const current = s.current || {};
  if (op === 'step_tick' || op === 'continue') return '';
  if (current.kind === 'TICK_END' || s.reason === 'WAIT_INPUT') return '拍末仅可逐拍或继续调试';
  if (op === 'next_call') return s.capabilities.next_call && current.seq ? '' : '宿主未提供到下一节点';
  if (op === 'step_delivery') return current.seq ? '' : '尚未发生交付事件';
  if (current.kind === 'TICK_BEGIN' && op === 'step_into') return '';
  if (op === 'step_out') return current.parent_call_id && current.parent_emit_id ? '' : '没有父续调';
  if (!['ENTER', 'PUBLISH', 'RESUME'].includes(current.kind)) return '没有活动调用';
  return '';
}

// 传入的是单一运行段的事件切片。绝不拿本节点的上次调用、下一拍或历史光标之后的发布补缺。
export function inspectCall(trace, item) {
  const prior = item.node && item.call_id > 0 && Number.isSafeInteger(item.tick)
    ? trace.filter((e) => e.seq < item.seq && e.tick === item.tick
      && e.node === item.node && e.call_id === item.call_id) : [];
  const events = [...prior, item];
  const entry = events.find((e) => e.kind === 'ENTER');
  const outputs = events.filter((e) => e.kind === 'PUBLISH');
  const published = item.inspection?.published_count;
  const missing = Number.isSafeInteger(published) && published > outputs.length;
  return { entry, outputs, published, missing };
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

// 只取当前停点以前的本拍证据。后一次发布没有接收记录时，不拿同拍的旧接收补齐。
export function evidenceForPick(events, current, target) {
  if (!target?.node || !current?.seq || !Number.isSafeInteger(current.tick)) return null;
  const recent = events.filter((e) => e.tick === current.tick && e.seq <= current.seq).reverse();
  if (target.port) {
    const publication = recent.find((e) => e.kind === 'PUBLISH' && e.node === target.node && e.port === target.port);
    if (!publication) return null;
    const receiver = target.receiver && target.pick?.inlet && recent.find((e) => e.node === target.receiver
      && e.kind === 'ENTER' && e.inspection?.driver?.port === target.pick.inlet
      && parentPublication(recent, e) === publication);
    return { event: receiver || publication, edge: { publication, receiver: receiver || null, target } };
  }
  const event = current.node === target.node ? current : recent.find((e) => e.node === target.node);
  return event ? { event } : null;
}

export function fifoReadout(node, entry, item) {
  if (node?.component !== 'orpheus.builtin.audio_reblock_fifo') return null;
  const data = item.inspection;
  const { head, level } = data?.state || {};
  const capacity = data?.settings?.capacity_frames ?? node.config?.find((c) => c.name === 'capacity_frames')?.value;
  if (![head, level, capacity].every(Number.isSafeInteger)
    || head < 0 || head >= capacity || level < 0 || level > capacity) return null;
  const start = entry?.inspection?.state?.level;
  const before = item !== entry && Number.isSafeInteger(start) && start >= 0 && start <= capacity ? start : null;
  const port = entry?.inspection?.driver?.port;
  const change = before === null ? null : level - before;
  const transfer = port === 'in' && item.kind === 'RETURN' && item.rc === 0 && change > 0
    ? '写入 ' + change + ' 帧' : port === 'tick' && item.kind === 'PUBLISH' && change < 0
      ? '读出 ' + (-change) + ' 帧' : '';
  return { head, tail: (head + level) % capacity, level, capacity, before, transfer };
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

export const sampleText = (x) => Number.isFinite(x) ? (Number.isInteger(x) ? String(x) : String(Number(x.toPrecision(7)))) : '非有限';
export const channelSamples = (samples, channels, channel) =>
  channels > 0 ? samples.filter((_, i) => i % channels === channel) : [];
