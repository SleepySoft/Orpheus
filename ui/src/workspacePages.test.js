import { editEnvironment, environmentNames, executionDocument, rememberPages, restorePages, workspacePageNodes } from './workspacePages';

function project() {
  return {
    models: ['demo.amp'], subcomponents: [{ id: 'demo.amp' }], active_environment: '电脑',
    sample_rate: 48000, block_size: 48, graph: { nodes: [{ id: 'shared', position: { x: 100 } }] },
    layout: { node_ui: { main: { shared: { collapsed: true } } } },
    task_release_routes: [{ id: 'a' }], environment_order: ['电脑', '部署'],
    environments: [{ name: '部署', settings: { block_size: 96,
      graph: { nodes: [{ id: 'shared', position: { x: 90 } }] } } }],
  };
}

test('从非当前页复制，不影响活动环境、任务路由和同名节点的布局', () => {
  const original = project();
  const copy = editEnvironment(original, 'copy', '测试台', '部署');
  expect(copy.block_size).toBe(96);
  expect(copy.task_release_routes).toBeUndefined();
  expect(copy.layout.node_ui.main).toBeUndefined();
  const saved = executionDocument(copy, '电脑');
  expect(saved.graph).toEqual(original.graph);
  expect(saved.layout.node_ui).toEqual(original.layout.node_ui);
  expect(saved.task_release_routes).toEqual(original.task_release_routes);
  expect(environmentNames(saved)).toEqual(['电脑', '部署', '测试台']);
  expect(copy.active_environment).toBe('测试台');
  expect(original).toEqual(project());
});

test('新建、重命名、移除保持其他页，禁止重名和移除最后一个环境', () => {
  const draft = editEnvironment(project(), 'new', '回归');
  expect(draft.graph.nodes).toEqual([]);
  const renamed = editEnvironment(draft, 'rename', '离线', '电脑');
  expect(renamed.active_environment).toBe('回归');
  expect(environmentNames(renamed)).toEqual(['离线', '部署', '回归']);
  expect(() => editEnvironment(renamed, 'rename', '部署', '回归')).toThrow();
  const remaining = editEnvironment(editEnvironment(renamed, 'delete', '', '回归'), 'delete', '', '部署');
  expect(environmentNames(remaining)).toEqual(['离线']);
  expect(() => editEnvironment(remaining, 'delete', '', '离线')).toThrow();
});

test('恢复标签只改变编辑页，忽略已移除的页面并按工程隔离', () => {
  rememberPages('甲', { page: 'sub:demo.amp', editor: '部署', tabs: ['env:部署', 'env:已移除', 'sub:demo.amp'] });
  const doc = project();
  const restored = restorePages('甲', doc);
  expect(restored.tabs).toEqual(['env:部署', 'sub:demo.amp']);
  expect(restored.document).toBe(doc);
  expect(restorePages('乙', doc).page).toBe('env:电脑');
  expect(doc.active_environment).toBe('电脑');
});

test('工程导航区分当前环境实时节点、其他环境快照及子图', () => {
  const doc = project();
  const active = [{ id: 'shared', data: { label: '未保存名称', component: 'gain' } }];
  const child = [{ id: 'shared', data: { label: '模型内部', component: 'gain' } }];
  const other = doc.environments[0].settings.graph.nodes[0];
  other.label = '另一个环境'; other.component = 'tone';
  const views = { main: { nodes: active }, 'sub:demo.amp': { nodes: child } };
  expect(workspacePageNodes(doc, views, 'env:' + doc.active_environment)).toBe(active);
  expect(workspacePageNodes(doc, views, 'env:' + doc.environments[0].name))
    .toEqual([{ id: 'shared', data: { label: '另一个环境', component: 'tone' } }]);
  expect(workspacePageNodes(doc, views, 'sub:demo.amp')).toBe(child);
  expect(workspacePageNodes(doc, views, 'env:missing')).toEqual([]);
});

test('旧会话缓存另一环境标签时磁盘活动环境优先，草稿不变', () => {
  const doc=project(), other=doc.environments[0].name;
  rememberPages('旧环境缓存',{page:'env:'+other,editor:other,tabs:['env:'+other]});
  const restored=restorePages('旧环境缓存',doc);
  expect(restored.page).toBe('env:'+doc.active_environment);
  expect(restored.document).toBe(doc);
  expect(restored.tabs).toContain('env:'+other);
});
