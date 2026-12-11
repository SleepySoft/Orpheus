import { nodeIdentity, nodeReference, viewEntry } from './identityUtils';
import { graphToFlow, flowToGraph } from './graphUtils';

const node = { id: 'ref_delay', data: { label: '参考信号时间对齐', component: 'orpheus.builtin.delay', componentName: '延迟线' } };
test('用途、组件名称和两类 ID 分开，缺少用途时只回退到实例 ID', () => {
  expect(nodeIdentity(node)).toMatchObject({ purpose: '参考信号时间对齐', instanceId: 'ref_delay', componentName: '延迟线', componentId: 'orpheus.builtin.delay' });
  expect(nodeIdentity({ ...node, data: { ...node.data, label: '' } })).toMatchObject({ purpose: 'ref_delay', hasPurpose: false });
  expect(nodeIdentity({ ...node, data: { ...node.data, label: '  ' } })).toMatchObject({ purpose: 'ref_delay', hasPurpose: false });
  expect(nodeIdentity(node, { name: '新的组件名称' }).componentName).toBe('新的组件名称');
  expect(node.data.label).toBe('参考信号时间对齐');
});

test('同一组件的多个进入实例具有不同定位路径，但共享定义位置', () => {
  const left = [{ viewKey: 'main' }, { viewKey: 'sub:align', nodeId: 'left' }];
  const right = [{ viewKey: 'main' }, { viewKey: 'sub:align', nodeId: 'right' }];
  const first = nodeReference('音频工程', 'sub:align', node, left);
  const second = nodeReference('音频工程', 'sub:align', node, right);
  expect(first.instancePath).toBe('main/left/ref_delay');
  expect(second.instancePath).toBe('main/right/ref_delay');
  expect(first.definition).toBe(second.definition);
  expect(first.text).toContain('共享组件定义');
  expect(first.text).toContain('组件名称（name）：延迟线');
});

test('从独立定义进入时不虚构工程实例路径，legacy 前缀不作为组件 ID', () => {
  const definition = nodeReference('音频工程', 'sub:unused', node, [{ viewKey: 'sub:unused' }]);
  expect(definition.instancePath).toBe('');
  expect(definition.text).toContain('未从工程实例进入');
  expect(nodeIdentity({ id: 'x', data: { component: 'sub:align' } }).componentId).toBe('align');
});

test('定义页关联实际进入实例，用于页签与模块属性显示用途', () => {
  const views = { main: { nodes: [{ id: 'left', data: { label: '左侧参考支路', component: 'sub:align' } },
    { id: 'right', data: { label: '右侧参考支路', component: 'sub:align' } }] } };
  expect(viewEntry(views, [{ viewKey: 'main' }, { viewKey: 'sub:align', nodeId: 'right' }]).data.label).toBe('右侧参考支路');
  expect(viewEntry(views, [{ viewKey: 'sub:align' }])).toBeNull();
});

test('显示身份不更改保存的实例 ID、组件 ID、label 或声明', () => {
  const graph = { nodes: [{ id: node.id, component: node.data.component, label: node.data.label, params: {} }], connections: [] };
  const flow = graphToFlow(graph, { [node.data.component]: { id: node.data.component, name: '延迟线', ports: [] } });
  const before = flowToGraph(flow.nodes, flow.edges);
  const decorated = flow.nodes.map((item) => ({ ...item, data: { ...item.data, componentName: '延迟线', componentDescription: '按帧延迟音频' } }));
  nodeIdentity(decorated[0]);
  nodeReference('工程', 'main', decorated[0]);
  expect(flowToGraph(decorated, flow.edges)).toEqual(before);
});
