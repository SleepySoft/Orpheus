// 编辑器中的“定义”可能有多处挂载，只有从主图进入的完整路径才可匹配运行实例。
export function debugTarget(viewKey, path, node, edge) {
  const id = edge?.source || node?.id;
  if (!id) return null;
  const nested = viewKey !== 'main';
  if (nested && (path?.length < 2 || path?.[0]?.viewKey !== 'main' || path[path.length - 1].viewKey !== viewKey
      || !path.slice(1).every((item) => item.nodeId))) return null;
  return { node: [...(nested ? path.slice(1).map((item) => item.nodeId) : []), id].join('__'),
    port: edge?.type === 'audio' ? edge.sourceHandle || '' : '' };
}

export const stateNames = {
  closed: '未建立', READY_PAUSED: '就绪 · 待启动', RUNNING: '运行中', PAUSED: '已暂停',
  DRAINING: '正在结束旧段', RESYNCING: '正在重新同步', STOPPING: '正在停止', STOPPED: '已停止',
};
export const boundaries = {
  QUEUE_OVERRUN: '交接队列过载 · 需回到现场开始新段', WORKER_FAILED: '执行线程故障 · 请结束调试',
  WAIT_INPUT: '等待连续输入，尚未收齐下一块', END: '段末 · 已无下一块',
  GAP: '缺口 · 不跨越缺块', INCOMPATIBLE: '输入不匹配 · 无法续拍',
};
export const eventNames = {
  ENTER: '进入调用', PUBLISH: '发布', RETURN: '调用返回', RESUME: '续调返回',
  TICK_BEGIN: '拍首', TICK_END: '拍末', FAULT: '调用故障',
};
export const steps = [
  ['step_into', '进入', '进入实际的下一层调用，无子调用则到返回处'],
  ['step_over', '越过', '到当前调用返回，同步下游可能已执行'],
  ['step_out', '跳出', '到父组件本次续调返回，其他分支可能先执行'],
  ['step_delivery', '下一交付', '仅在本拍查找下一次成功发布'],
  ['step_tick', '逐拍', '拍内到本拍末；已在拍末则取紧接的完整块并执行一拍'],
  ['continue', '继续调试', '保持静音，按顺序消费同一段缓存，直到再次命中或无可用输入'],
];

export function stepReason(s, op) {
  if (!s?.capabilities?.stepping) return '端点未提供真单步';
  if (s.state !== 'PAUSED' || !s.paused || s.draining || s.pause_id == null || s.run_id == null) return '请先暂停执行';
  if (boundaries[s.reason] && s.reason !== 'WAIT_INPUT') return boundaries[s.reason];
  const current = s.current || {};
  if (op === 'step_tick' || op === 'continue') return '';
  if (current.kind === 'TICK_END' || s.reason === 'WAIT_INPUT') return '拍末仅可逐拍或继续调试';
  if (op === 'step_delivery') return current.seq ? '' : '尚未发生交付事件';
  if (current.kind === 'TICK_BEGIN' && op === 'step_into') return '';
  if (op === 'step_out') return current.parent_call_id && current.parent_emit_id ? '' : '没有父续调';
  if (!['ENTER', 'PUBLISH', 'RESUME'].includes(current.kind)) return '没有活动调用';
  return '';
}

// 执行游标与查看游标分开。相同事件绝不因重复轮询而再追加一次。
export function mergeTrace(previous, next) {
  if (!next?.session_id) return [];
  const events = new Map(previous.map((e) => [e.seq, e]));
  const remember = (event) => {
    if (!event?.kind || !Number.isSafeInteger(event.seq) || events.has(event.seq)) return;
    events.set(event.seq, { ...event, samples: [...(event.samples || [])], values: { ...event.values } });
  };
  (next.events || []).forEach(remember);
  remember(next.current);
  return Array.from(events.values()).sort((a, b) => a.seq - b.seq).slice(-128);
}

export function commandFields(s, op, fields, commandId) {
  return { ...fields, op, session_id: s.session_id, run_id: s.run_id, pause_id: s.pause_id, command_id: commandId,
    expected_state_revision: op === 'stop' || op === 'history' ? undefined : s.state_revision };
}

export const sampleText = (x) => Number.isFinite(x) ? Number(x.toPrecision(7)).toString() : '非有限';
export const channelSamples = (samples, channels, channel) =>
  channels > 0 ? samples.filter((_, i) => i % channels === channel) : [];
