import { isSubRef } from './graphUtils';
import { canEditDesignParameter, isInitializationParameter } from './interfaceModel';
import { t as $t } from './i18n';

// Match the compiler's legacy probe inference unless a declaration gives
// an explicit setting kind/access. Readback alone does not make a writable
// setting read-only.
function liveParameterKind(schema) {
  if (schema.kind) return schema.kind;
  if (schema.access === 'read' || (!schema.access && schema.readback && !schema.persistent && !schema.affects_signature)) return 'probe';
  return 'setting';
}

// A definition tab may have been opened without choosing a concrete instance.
function resolveTarget(views, viewKey, nodeId, key, flatId, trail, writable) {
  if (trail && (trail[0]?.viewKey !== 'main' || trail.at(-1)?.viewKey !== viewKey
      || trail.slice(1).some(({ nodeId, viewKey: child }, i) =>
        !views[trail[i].viewKey]?.nodes.some(n => n.id === nodeId && n.data.component === child)))) {
    throw Error($t('实例路径已失效，请从主图重新进入'));
  }
  const matches = [];
  function visit(view, path, ancestors) {
    if (ancestors.includes(view)) throw Error($t('模块循环引用'));
    for (const node of views[view]?.nodes || []) {
      const ids = [...path, node.id];
      if (view === viewKey && node.id === nodeId && (flatId === undefined || ids.join('__') === flatId)
          && (!trail || (trail.length === ids.length
            && path.every((id, i) => trail[i + 1].nodeId === id)))) matches.push({ node, ids });
      if (isSubRef(node.data.component) && view !== viewKey
          && (!trail || trail[ids.length]?.nodeId === node.id)
          && (!flatId || flatId.startsWith(ids.join('__') + '__'))) {
        visit(node.data.component, ids, [...ancestors, view]);
      }
    }
  }
  visit('main', [], []);
  if (matches.length !== 1) throw Error($t('无法确定实例，请从主图进入目标实例'));
  let { node, ids } = matches[0];
  const origin = { node: ids.join('__'), key };
  const seen = new Set();
  while (node && !seen.has(node)) {
    seen.add(node);
    const schema = node.data.parameters?.find(p => p.id === key);
    if (!schema || schema.form === 'BULK' || schema.kind === 'bulk') break;
    if (writable && (schema.direction === 'output'
        || !['setting', 'command'].includes(liveParameterKind(schema))
        || !canEditDesignParameter(schema, node.data))) break;
    if (writable && isInitializationParameter(schema)) {
      throw Error($t('需重新编译，下次运行生效'));
    }
    const child = node.data.component;
    if (!isSubRef(child) && !schema.maps_to) return { node: ids.join('__'), key, schema, origin };
    const mapping = /^([^:]+):([^:]+)$/.exec(schema.maps_to || '');
    if (!mapping) break;
    ids.push(mapping[1]);
    key = mapping[2];
    node = views[child]?.nodes.find(n => n.id === mapping[1]);
  }
  throw Error($t('参数映射无效或不可在线写入'));
}

export function liveTarget(views, viewKey, nodeId, key, flatId, trail) {
  const target = resolveTarget(views, viewKey, nodeId, key, flatId, trail, true);
  return { node: target.node, key: target.key };
}

export function readTarget(views, viewKey, nodeId, key, flatId, trail) {
  const target = resolveTarget(views, viewKey, nodeId, key, flatId, trail, false);
  return { node: target.node, key: target.key };
}

// The browser may resolve hierarchy for display/cache, but sends the public
// address to the host-side frozen plan for authoritative alias resolution.
export function parameterAddress(views, viewKey, nodeId, key, flatId, trail, writable = false) {
  const target = resolveTarget(views, viewKey, nodeId, key, flatId, trail, writable);
  return { node: target.node, key: target.key, origin: target.origin };
}

export function targetKind(views, viewKey, nodeId, key, flatId, trail) {
  return liveParameterKind(resolveTarget(views, viewKey, nodeId, key, flatId, trail, true).schema);
}

export const runtimeAddress = target => JSON.stringify([target.node, target.key]);
export function matchesRuntimeValue(actual, wanted) {
  if (typeof actual !== typeof wanted) return false;
  if (typeof actual === 'number') return Number.isFinite(actual) && Number.isFinite(wanted)
    && Math.abs(actual-wanted) <= 1e-7 + Math.abs(wanted)*1e-6;
  return actual === wanted;
}

export async function sendLiveParameter(write, project, target, value, sessionId) {
  const reply = await write(project, target.node, target.key, value, sessionId);
  if (reply?.status !== 'sent') throw Error($t('缺少写入回执'));
}
