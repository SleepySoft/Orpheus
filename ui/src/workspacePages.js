import { environmentName, switchEnvironment } from './modelPorts';
import { subViewKey } from './graphUtils';

export const environmentKey = name => 'env:' + name;
export const isEnvironment = key => key.startsWith('env:');
export const environmentOf = key => key.slice(4);

export function environmentNames(doc) {
  const present = new Set([environmentName(doc), ...(doc.environments || []).map(e => e.name)]);
  return [...new Set([...(doc.environment_order || []), ...present])].filter(n => present.has(n));
}

// 画布沿用单图编辑接口。存盘、运行、整机生成统一投影到活动环境，不能改变编辑页。
export function executionDocument(doc, active) {
  if (!active) return doc;
  if (!environmentNames(doc).includes(active)) throw new Error('活动环境已不存在，请重新选择');
  return { ...switchEnvironment(doc, active), active_environment: active, environment_order: environmentNames(doc) };
}

export function editEnvironment(doc, action, name, source) {
  const order = environmentNames(doc);
  if (action === 'delete') {
    if (!order.includes(source) || order.length === 1) throw new Error('至少保留一个环境');
    const next = source === environmentName(doc) ? switchEnvironment(doc, order.find(n => n !== source)) : doc;
    return { ...next, environment_order: order.filter(n => n !== source),
      environments: next.environments.filter(e => e.name !== source) };
  }
  if (!name || order.includes(name)) throw new Error('请填写未使用的环境名称');
  if (action === 'rename') {
    return { ...doc,
      active_environment: source === environmentName(doc) ? name : environmentName(doc),
      environments: (doc.environments || []).map(e => e.name === source ? { ...e, name } : e),
      environment_order: order.map(n => n === source ? name : n) };
  }
  const template = source ? switchEnvironment(doc, source) : doc;
  return { ...switchEnvironment(template, name, action), environment_order: [...order, name] };
}

const cacheKey = name => 'orpheus.pages.v1.' + name;
export function rememberPages(project, state) {
  try { sessionStorage.setItem(cacheKey(project), JSON.stringify(state)); } catch { /* 无会话存储时使用默认页 */ }
}

export function restorePages(project, doc) {
  const envs = environmentNames(doc);
  const keys = new Set([...envs.map(environmentKey), ...(doc.subcomponents || []).map(s => subViewKey(s.id))]);
  let previous;
  try { previous = JSON.parse(sessionStorage.getItem(cacheKey(project))); } catch { /* 忽略无效会话 */ }
  // Disk is authoritative; legacy sessionStorage may contain an editor
  // environment different from the saved execution environment.
  const active = environmentKey(environmentName(doc));
  const page = keys.has(previous?.page) && !isEnvironment(previous.page) ? previous.page : active;
  const tabs = Array.isArray(previous?.tabs) ? previous.tabs.filter(k => keys.has(k)) : [];
  return { page, tabs: Array.from(new Set([...tabs, page])), document: doc };
}

// 环境页 ID 与实际画布 ID 不同：当前环境是实时 main，其他环境是已保存快照。
export function workspacePageNodes(doc, views, key) {
  if (!isEnvironment(key)) return views[key]?.nodes || [];
  const name = environmentOf(key);
  if (name === environmentName(doc)) return views.main?.nodes || [];
  const nodes = doc?.environments?.find(env => env.name === name)?.settings?.graph?.nodes || [];
  return nodes.map(node => ({
    id: node.id, data: { label: node.label || node.id, component: node.component },
  }));
}

export function pageList(doc, subs, models) {
  return [
    ...environmentNames(doc).map(name => ({ key: environmentKey(name), name, kind: 'environment' })),
    ...subs.map(sub => ({ key: subViewKey(sub.id), name: sub.name || sub.id, sub,
      kind: models.has(sub.id) ? 'model' : 'component' })),
  ];
}
