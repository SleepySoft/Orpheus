import { t as $t } from './i18n';
export const EMPTY_FAULTS = Object.freeze([]);

export function mergeRuntimeSnapshot(previous, snapshot = {}, stopped = false) {
  const changed = snapshot.session_id && previous.sessionId && snapshot.session_id !== previous.sessionId;
  const next = changed ? { logs: [], probes: {}, faults: [] } : { ...previous };
  const keys = { running:'running', starting:'starting', logs:'logs', probes:'probes', probe_meta:'probeMeta', observation:'observation', faults:'faults',
    session_id:'sessionId', log_start_seq:'logStartSeq', log_end_seq:'logEndSeq', execution:'execution', exit_code:'exitCode', fault_supported:'faultSupported', fault_ready:'faultReady',
    endpoint_faulted:'endpointFaulted', fault_query_error:'faultError',
    fault_final_complete:'faultFinalComplete', fault_final_error:'faultFinalError' };
  Object.entries(keys).forEach(([wire, field]) => {
    if (Object.prototype.hasOwnProperty.call(snapshot, wire)) next[field] = snapshot[wire];
  });
  if (stopped) {
    if (!changed && snapshot.fault_final_complete !== true && snapshot.fault_ready !== true) {
      next.faults = previous.faults || next.faults || [];
      next.faultReady = previous.faultReady || next.faultReady;
    }
    next.running = false;
    next.stopping = false;
    next.faultFinalComplete = snapshot.fault_final_complete === true;
    if (!next.faultFinalComplete) next.faultFinalError = snapshot.fault_final_error || $t('未取得最终快照，保留已见记录');
  }
  return next;
}
export const faultHex = (flags) => `0x${(Number(flags) >>> 0).toString(16).padStart(8, '0').toUpperCase()}`;
export function nodeFaults(faults, id, viewKey, path, includeChildren = false) {
  const entered = viewKey === 'main' || (path[0]?.viewKey === 'main'
    && path[path.length - 1]?.viewKey === viewKey && path.slice(1).every((step) => step.nodeId));
  if (!entered) return [];
  const instance = [...path.slice(1).map((step) => step.nodeId), id].join('__');
  return (faults || []).filter((fault) => fault.flags && fault.node
    && (fault.node === instance || (includeChildren && fault.node.startsWith(`${instance}__`))));
}

export function faultDescription(fault) {
  const flags = Number(fault.flags || fault.last_flags) >>> 0;
  const codes = { '-1': $t('参数或接口无效'), '-2': $t('不支持的操作'), '-3': $t('内存或容量不足'), '-4': $t('ABI 不匹配'), '-5': $t('处理失败'), '-6': $t('资源不存在') };
  const parts = [];
  if (flags & 0x20000000) parts.push($t('组件初始化失败'));
  if (flags & 0x80000000) parts.push($t('处理或交付失败'));
  const bits = Array.from({length:28}, (_, bit) => bit).filter((bit) => flags & (1 << bit));
  if (bits.length) parts.push($t("组件自报错误（位 {0}）", [bits.join($t('、'))]));
  if (fault.code && !(fault.code === -5 && (flags & 0x80000000))) parts.push(codes[fault.code] || $t("返回码 {0}", [fault.code]));
  return parts.join(' · ') || $t('组件故障');
}

export function faultInstanceLabel(views, flatId, viewKey = 'main') {
  if (!flatId) return '';
  const nodes = views[viewKey]?.nodes || [];
  const direct = nodes.find((node) => node.id === flatId);
  if (direct) return direct.data.label || direct.id;
  const parent = nodes.filter((node) => node.id && flatId.startsWith(`${node.id}__`))
    .sort((a, b) => b.id.length - a.id.length).find((node) => {
      const component = node.data.component || '';
      return views[component] || views[`sub:${component.replace(/^sub:/, '')}`];
    });
  if (!parent) return flatId;
  const component = parent.data.component;
  const childView = views[component] ? component : `sub:${component.replace(/^sub:/, '')}`;
  return `${parent.data.label || parent.id} / ${faultInstanceLabel(views, flatId.slice(parent.id.length + 2), childView)}`;
}
