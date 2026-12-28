import { clockPreviewScope, resolveViewPath, retainChainTabs } from './viewHierarchy';

const node = (id, component) => ({ id, data: { component } });
const views = {
  main: { nodes: [node('a', 'sub:outer'), node('b', 'sub:outer')] },
  'sub:outer': { nodes: [node('child', 'sub:inner')] },
  'sub:inner': { nodes: [] },
  'sub:unused': { nodes: [node('loop', 'sub:unused')] },
};

test('保留实际进入的实例路径；删除实例后重找有效路径', () => {
  const trail = [{ viewKey: 'main' }, { viewKey: 'sub:outer', nodeId: 'b' },
    { viewKey: 'sub:inner', nodeId: 'child' }];
  expect(resolveViewPath(views, 'sub:inner', trail)).toEqual(trail);
  const edited = { ...views, main: { nodes: [views.main.nodes[0]] } };
  expect(resolveViewPath(edited, 'sub:inner', trail)).toEqual([
    trail[0], { viewKey: 'sub:outer', nodeId: 'a' }, trail[2],
  ]);
});

test('未实例化的定义不伪造主图路径', () => {
  expect(resolveViewPath(views, 'sub:unused')).toEqual([{ viewKey: 'sub:unused' }]);
});

test('收起非当前链标签，保留已有祖先与主图，不额外打开已关闭的祖先', () => {
  const tabs = ['main', 'sub:unused', 'sub:outer', 'sub:inner'];
  const trail = [{ viewKey: 'main' }, { viewKey: 'sub:outer', nodeId: 'b' },
    { viewKey: 'sub:inner', nodeId: 'child' }];
  expect(retainChainTabs(tabs, trail)).toEqual(['main', 'sub:outer', 'sub:inner']);
  expect(retainChainTabs(['main', 'sub:inner', 'sub:unused'], trail)).toEqual(['main', 'sub:inner']);
  expect(retainChainTabs(tabs, [{ viewKey: 'main' }])).toEqual(['main']);
  expect(retainChainTabs(tabs, [{ viewKey: 'sub:unused' }])).toEqual(['main', 'sub:unused']);
  expect(tabs).toEqual(['main', 'sub:unused', 'sub:outer', 'sub:inner']);
});

test('时钟树保留同一编译范围的窗口状态，只有切换模型或环境才换作用域', () => {
  const models = new Set(['outer', 'another']);
  const trail = [{ viewKey: 'sub:outer' }, { viewKey: 'sub:inner', nodeId: 'child' }];
  const model = clockPreviewScope('sub:outer', models, null, 'default');
  expect(model).toEqual({ rootView: 'sub:outer', modelId: 'outer', key: 'sub:outer' });
  expect(clockPreviewScope('sub:inner', models, trail, 'default')).toEqual(model);
  expect(clockPreviewScope('sub:another', models, null, 'default')).not.toEqual(model);
  const env = clockPreviewScope('main', models, null, 'default');
  expect(env).toEqual({ rootView: 'main', modelId: null, key: 'env:default' });
  expect(clockPreviewScope('sub:inner', models, null, 'default')).toEqual(env);
  expect(clockPreviewScope('main', models, null, 'another').key).not.toBe(env.key);
  expect(clockPreviewScope('sub:inner', new Set(), trail, null)).toEqual(clockPreviewScope('main', new Set(), null, null));
});
