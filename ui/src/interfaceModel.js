import { isControlHandle, ctlParamId, isDriveEdge, isDriveHandle, isHostDeliveryStatus, resolveExprValue } from './graphUtils';
import { t as $t } from './i18n';

export const accessText = (resource) => ({
  read: $t('只读'), write: $t('只写'), read_write: $t('可读写'),
}[resource.access] || $t('权限未显式声明'));

export const canEditParameter = (parameter) => parameter.access !== 'read' && !parameter.readonly;
export const canEditDesignParameter = (parameter, data) => canEditParameter(parameter)
  && !isHostDeliveryStatus(parameter, data);

export const isInitializationParameter = (parameter) => parameter.update_policy === 'restart_required'
  || !!parameter.affects_signature;

export function componentDataPoints(component = {}) {
  const slots = component.bulk_slots || [];
  const slotIds = new Set(slots.map((slot) => slot.id));
  const initializers = new Map((component.parameters || [])
    .filter((parameter) => slotIds.has(parameter.bulk?.slot_key))
    .map((parameter) => [parameter.bulk.slot_key, parameter]));
  const initializationIds = new Set([...initializers.values()].map((parameter) => parameter.id));
  return [
    ...(component.parameters || []).filter((parameter) => !initializationIds.has(parameter.id)),
    ...slots.map((slot) => ({
      ...slot, runtime: true,
      ...(initializers.has(slot.id) ? { initialization: initializers.get(slot.id) } : {}),
    })),
  ];
}

// Port roles describe presentation only. Unknown or missing declarations are
// primary so old layouts, plugin ports and newly resolved ports stay usable.
export const isPrimaryPort = (port) => port.ui_role !== 'auxiliary';

// Persist only explicit auxiliary selections, never the automatic primary set.
export function initialInterfaceUi() {
  return { exposedPorts: [] };
}

/** 参数只因实际连线强制显露；公开映射不决定画布显示，也不授予连接权限。 */
export function interfaceState(node, edges = []) {
  const data = node.data;
  const lockedParameters = new Set();
  const lockedPorts = new Set(Object.keys(data.exportedAudioPorts || {}));
  const connectedControlSources = new Set();
  const connectedControlTargets = new Set();
  const upstreamPorts = new Set();
  for (const edge of edges) {
    if (isDriveEdge(edge) && (isDriveHandle(edge.sourceHandle) || isDriveHandle(edge.targetHandle))) continue;
    for (const [endpoint, handle, source] of [[edge.source, edge.sourceHandle, true], [edge.target, edge.targetHandle, false]]) {
      if (endpoint !== node.id) continue;
      if (edge.type === 'control' && isControlHandle(handle)) {
        lockedParameters.add(ctlParamId(handle));
        (source ? connectedControlSources : connectedControlTargets).add(ctlParamId(handle));
      }
      else lockedPorts.add(handle);
    }
    if (edge.target === node.id && edge.type !== 'control') upstreamPorts.add(edge.targetHandle);
  }
  const requiredPorts = (data.ports || []).filter((port) => port.id && isPrimaryPort(port)).map((port) => port.id);
  const temporaryPorts = [
    ...(data.highlightedEndpoint?.kind === 'audio' ? [data.highlightedEndpoint.id] : []),
    ...(data.stepCandidatePorts || []),
    ...(data.debugVisiblePorts || []),
  ];
  return {
    lockedParameters: [...lockedParameters], lockedPorts: [...lockedPorts], requiredPorts,
    connectedControlSources: [...connectedControlSources], connectedControlTargets: [...connectedControlTargets],
    upstreamPorts: [...upstreamPorts],
    exposedParameters: [...new Set([...(data.interfaceUi?.exposedParameters || []), ...lockedParameters])],
    exposedPorts: [...new Set([...requiredPorts, ...(data.interfaceUi?.exposedPorts || []), ...lockedPorts, ...temporaryPorts])],
    exposedBulkSlots: data.interfaceUi?.exposedBulkSlots || [],
  };
}

// Wire locks and temporary highlights never become explicit layout choices.
export function updateInterfaceUi(node, edges, field, id, exposed) {
  const previous = node.data.interfaceUi || {};
  const state = interfaceState(node, edges);
  if (field === 'exposedPorts' && (state.requiredPorts.includes(id) || state.lockedPorts.includes(id))) return previous;
  const values = new Set(previous[field] || []);
  if (exposed) values.add(id); else values.delete(id);
  return { ...previous, [field]: [...values] };
}

export function configuredPortValue(port, field, data) {
  let value = port[field] ?? (field === 'sample_format' ? port.format : undefined);
  if (typeof value === 'string' && /^param:[\w]+$/.test(value)) {
    const id = value.slice(6);
    value = data.params?.[id] ?? data.parameters?.find((parameter) => parameter.id === id)?.default;
  }
  if (['channels', 'block_size', 'sample_rate'].includes(field)) {
    return value !== undefined && value !== null && value !== ''
      && ['number', 'string'].includes(typeof value) && Number.isFinite(Number(value))
      && !(field === 'sample_rate' && Number(value) === 0) ? Number(value) : undefined;
  }
  return typeof value === 'string' && !value.includes(':') ? value : undefined;
}

// Resolve the same positive-integer product syntax as the manifest shape
// declaration. Never parse a partial expression as a resolved dimension.
export function bulkDimension(expr, data = {}) {
  if (typeof expr === 'number') return Number.isSafeInteger(expr) && expr > 0 ? expr : undefined;
  const bins = typeof expr === 'string' && /^rfft_bins:(param:[A-Za-z][A-Za-z0-9_]*)$/.exec(expr);
  if (bins) {
    const n = bulkDimension(bins[1], data);
    return Number.isSafeInteger(n) && n >= 2 && n % 2 === 0 ? n / 2 + 1 : undefined;
  }
  if (typeof expr !== 'string' || !/^(?:[1-9]\d*|param:[A-Za-z][A-Za-z0-9_]*)(?:\*(?:[1-9]\d*|param:[A-Za-z][A-Za-z0-9_]*))*$/.test(expr)) return undefined;
  const factors = expr.split('*').map(part => Number(resolveExprValue(part, data.params, data)));
  const value = factors.reduce((a, b) => a * b, 1);
  return factors.every(n => Number.isSafeInteger(n) && n > 0) && Number.isSafeInteger(value) ? value : undefined;
}

// Declared logical elements and physical f32 words are distinct. For AUDIO
// shape describes a single sampling instant; for BULK the entire payload.
export const isComplexPort = port => port?.logical_type === 'complex<f32>';
export const hasWholeBlockPort = port => ['row_major_block','halfcomplex','ri_split_channels'].includes(port?.logical_layout);
export const hasLogicalPort = port => !!(port?.logical_type || port?.semantic || Array.isArray(port?.shape));
export function logicalIndexLabel(index, shape) {
  if (!shape?.length) return '[' + index + ']';
  let rest=index, coords=[];
  for (let i=shape.length-1;i>=0;i--) {
    coords.unshift(rest % shape[i]); rest=Math.floor(rest/shape[i]);
  }
  return '[' + coords.join(',') + ']';
}
export function physicalElementLabel(index, descriptor) {
  const shape=descriptor?.shape;
  if (descriptor?.layout==='halfcomplex' && shape?.length===3) {
    const [batches,bins,ch]=shape, n=2*(bins-1);
    const frame=Math.floor(index/ch), k=frame%n, imaginary=k>n/2;
    return '['+Math.floor(frame/n)+','+(imaginary?n-k:k)+','+(index%ch)+']'+(imaginary?' Im':' Re');
  }
  if (descriptor?.layout==='ri_split_channels' && shape?.length>=2) {
    const ch=shape[shape.length-1], pair=Math.floor(index/(2*ch));
    return logicalIndexLabel(pair*ch+index%ch,shape)+(Math.floor(index/ch)%2?' Im':' Re');
  }
  return descriptor?.complex ? logicalIndexLabel(Math.floor(index / 2), shape) + (index % 2 ? ' Im' : ' Re')
    : logicalIndexLabel(index, shape);
}
export function bulkDescriptor(port, data = {}) {
  const channels = bulkDimension(port.channels, data);
  const frames = bulkDimension(port.frames ?? port.block_size, data);
  const layout=port.logical_layout;
  const wholeBlock=hasWholeBlockPort(port);
  const streaming = !wholeBlock && (port.type === 'audio' || port.signal_type === 'audio');
  const storageCount = streaming ? channels : Number.isInteger(channels) && Number.isInteger(frames) ? channels * frames : undefined;
  const logicalComplex = isComplexPort(port);
  const complex = logicalComplex && !['halfcomplex','ri_split_channels'].includes(layout);
  const wordsPerElement = logicalComplex ? 2 : 1;
  let count = storageCount !== undefined && storageCount % wordsPerElement === 0 ? storageCount / wordsPerElement : undefined;
  const dimensions = Array.isArray(port.shape) ? port.shape.map(dim => bulkDimension(dim, data)) : null;
  const shape = dimensions?.every(Number.isSafeInteger) ? dimensions : null;
  if (wholeBlock && shape) count=shape.reduce((a,b)=>a*b,1);
  const semantic = port.semantic || (count === 1 ? 'scalar' : undefined);
  const label = semantic === 'scalar' ? $t('标量') : semantic === 'vector' ? $t('向量')
    : semantic === 'matrix' ? $t('矩阵') : $t('数据数组');
  const dims = shape?.length ? '[' + shape.join('×') + ']' : '';
  const size = semantic === 'scalar' ? '' : dims || (count === undefined ? $t('尺寸解析中') : $t('{0} 项', [count]));
  const format = port.logical_type || configuredPortValue(port, 'sample_format', data) || port.dtype;
  const physical = complex && storageCount !== undefined ? $t(streaming?'每帧 {0} 个 f32 存储字（Re/Im）':'{0} 个 f32 存储字（Re/Im）', [storageCount]) : '';
  const time = streaming ? [frames === undefined ? $t('块长解析中') : $t('{0}帧', [frames]),
    configuredPortValue(port, 'sample_rate', data) ? configuredPortValue(port, 'sample_rate', data) + 'Hz' : ''].filter(Boolean).join(' · ') : '';
  // Canvas text is mathematical first; physical storage and rate remain in details.
  // For sampled values, shape is the per-sample shape, not the time axis.
  const baseLogicalLabel = logicalComplex
    ? (streaming
      ? semantic === 'scalar' ? $t('复数流') : semantic === 'vector' ? $t('复数向量流') : $t('复数矩阵流')
      : semantic === 'scalar' ? $t('复数标量') : semantic === 'vector' ? $t('复数向量') : $t('复数矩阵'))
    : streaming
      ? semantic === 'scalar' ? $t('标量流') : semantic === 'vector' ? $t('向量流') : $t('矩阵流')
      : label;
  const logicalLabel = layout === 'halfcomplex' ? $t('\u534a\u590d\u6570\u9891\u8c31') :
    layout === 'ri_split_channels' ? (semantic==='matrix'?$t('\u590d\u6570\u77e9\u9635'):$t('\u590d\u6570\u6570\u7ec4')) :
    (layout === 'row_major_block' || semantic === 'tensor') ? (logicalComplex?$t('\u590d\u6570\u6570\u636e\u5757'):$t('\u6570\u636e\u5757')) :
    port.logical_type === 'bool' ? $t('\u5e03\u5c14') + (semantic==='scalar'?'': ' '+label) :
    port.logical_type === 'i32' ? $t('\u6574\u6570') + (semantic==='scalar'?'': ' '+label) : baseLogicalLabel;
  const compactSize = semantic === 'scalar' ? '' : shape?.length ? shape.join('×')
    : hasLogicalPort(port) ? $t('尺寸待定') : size;
  const compactTime = streaming ? frames === undefined ? $t('块长待定') : $t('{0}帧', [frames]) : '';
  const summary = [logicalLabel, compactSize, compactTime, port.unit].filter(Boolean).join(' · ');
  const layoutDetail = wholeBlock ? [layout, storageCount===undefined?'':storageCount+' '+(port.sample_format||port.dtype||'f32')].filter(Boolean).join(' / ') : '';
  return { semantic, shape, count, storageCount, complex, logicalComplex, wholeBlock, layout, axes:port.axes, label: logicalLabel, summary,
    text: [logicalLabel, size, format, time, port.unit, physical, layoutDetail, port.axes?.join('/')].filter(Boolean).join(' · ') };
}

export function portSignature(port, data, brief = false) {
  if (data.portResolution?.status === 'blocked') return $t('未校验：依赖的接口未能解析');
  if (port.type === 'trigger') {
    const error = data.portResolution?.status === 'error' ? $t(' · 解析失败')
      : port.resolution?.status === 'conflict' ? $t(' · 约束冲突') : '';
    return $t("触发（无 PCM）{0}", [error]);
  }
  if (data.portResolution?.status === 'error') return $t("解析失败：{0}", [data.portResolution.message]);
  if (port.type === 'bulk' || (port.type === 'audio' && hasLogicalPort(port))) {
    const descriptor = bulkDescriptor(port, data);
    const text = brief ? descriptor.summary : descriptor.text;
    return text + (port.resolution?.status === 'conflict' ? $t(' · 约束冲突')
      : data.portResolution?.status === 'pending' && !brief ? $t(' · 连线校验中') : '');
  }
  if (data.portResolution?.status === 'pending'
    || !['resolved', 'conflict'].includes(port.resolution?.status)) {
    const type = configuredPortValue(port, 'type', data);
    const format = configuredPortValue(port, 'sample_format', data);
    const channels = configuredPortValue(port, 'channels', data);
    const frames = configuredPortValue(port, 'block_size', data);
    const rate = configuredPortValue(port, 'sample_rate', data);
    if (brief) return $t('配置：{0} · {1} · {2}', [
      type || $t('类型解析中'), format || $t('格式解析中'), channels === undefined ? $t('通道解析中') : channels + 'ch']);
    return $t("配置：{0} · {1} · {2} · {3} · {4} · {5}", [
      type || $t('类型解析中'), format || $t('格式解析中'),
      channels === undefined ? $t('通道解析中') : `${channels}ch`,
      frames === undefined ? $t('块长解析中') : $t("{0}帧", [frames]),
      rate === undefined ? $t('采样率解析中') : `${rate}Hz`, $t('连线校验中')]);
  }
  const actual = `${port.type} · ${port.sample_format} · ${port.channels}ch · `
    + $t("{0}帧 · {1}Hz", [port.frames, port.sample_rate]);
  return port.resolution.status === 'conflict' ? $t("{0} · 约束冲突", [actual]) : actual;
}

export function validateTriggerConnection(nodes, connection, edges = []) {
  const sourceData = nodes.find((node) => node.id === connection.source)?.data;
  const targetData = nodes.find((node) => node.id === connection.target)?.data;
  const source = sourceData?.ports?.find((port) => port.id === connection.sourceHandle);
  const target = targetData?.ports?.find((port) => port.id === connection.targetHandle);
  if (source?.model_port?.release || target?.model_port?.drive?.mode === 'triggered')
    return $t('请在环境面板配置任务释放交付，需触发型入口不能接普通驱动线');
  // 环境可将已绑定音频的同次发布显式接到依赖它的驱动输入。
  if (source?.type === 'audio' && target?.type === 'trigger' && target.model_port?.requires?.some(id =>
    edges.some(e => e.source === connection.source && e.sourceHandle === connection.sourceHandle
      && e.target === connection.target && e.targetHandle === id))) return null;
  if ((source?.type === 'trigger' || target?.type === 'trigger')
    && (source?.type !== 'trigger' || target?.type !== 'trigger')) {
    return $t('纯触发接口不传输 PCM，当前只支持触发 → 触发连接；不能直接连到音频或其它类型接口，也不是旧的虚拟执行引脚');
  }
  // Same policy as compiler: untyped legacy endpoints are wildcards, but
  // declared real shape is not a complex shape even at equal storage width.
  // Leave parameter-dependent dimensions for backend preview when unresolved.
  if (source?.type === target?.type && ['audio','bulk'].includes(source?.type)) {
    const effective = (p,data) => p.logical_type ?? (p.semantic ? configuredPortValue(p,'sample_format',data) : undefined);
    const a=effective(source,sourceData), b=effective(target,targetData);
    if (a!=null && b!=null && source.logical_layout!==target.logical_layout) return $t('\u903b\u8f91\u5e03\u5c40\u4e0d\u5339\u914d');
    if (a!=null && b!=null && a!==b) return $t('逻辑类型不匹配：{0} → {1}',[a,b]);
    for (const key of ['semantic','unit']) {
      if(source[key]!=null&&target[key]!=null&&source[key]!==target[key])
        return $t('逻辑数据声明不匹配：{0} · {1} → {2}',[key,source[key],target[key]]);
    }
    const lhs=bulkDescriptor(source,sourceData).shape, rhs=bulkDescriptor(target,targetData).shape;
    if(lhs!==null&&rhs!==null&&(lhs.length!==rhs.length||lhs.some((v,i)=>v!==rhs[i])))
      return $t('逻辑形状不匹配：{0} → {1}',['['+lhs.join('×')+']','['+rhs.join('×')+']']);
  }
  return null;
}

export function portOrigin(port) {
  return ['resolved', 'conflict'].includes(port.resolution?.status)
    ? $t("引用来源：{0}（{1}）", [port.resolution.endpoint, port.resolution.component])
      + (port.resolution.message ? `${$t('；')}${port.resolution.message}` : '') : '';
}

export function bindingStatus(port, data) {
  const binding = port.host_binding;
  if (!binding) return null;
  const active = Object.entries(binding.when || {}).every(([id, value]) => {
    const actual = data.params?.[id] ?? data.parameters?.find((p) => p.id === id)?.default;
    return String(actual) === String(value);
  });
  if (!active) return $t('当前配置下宿主绑定不生效');
  const hasUpstream = (data.interfaces?.upstreamPorts || []).some((id) => id === port.id
    || (data.ports || []).some((input) => input.id === id && input.direction === 'input'
      && (!input.host_binding || input.host_binding.slot === binding.slot)));
  if (binding.access === 'write' && hasUpstream)
    return $t('上游供数，禁止宿主写入');
  const observed = data.probe?.[binding.status];
  const status = observed === undefined ? $t('未观测交付状态') : `${binding.status}=${String(observed)}`;
  return binding.access === 'write'
    ? $t("无上游时可由宿主交付；宿主写入不触发 Task · {0} · 此面板不提交 PCM", [status])
    : $t("宿主读取 · {0}", [status]);
}
