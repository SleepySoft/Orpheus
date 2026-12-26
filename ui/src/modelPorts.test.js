import { validateTriggerConnection } from './interfaceModel';
import { docToViews, viewsToDoc } from './graphUtils';
import { placementPolicy, portBindings, portProjection, savedPort, staleBindings, switchEnvironment, withoutPort } from './modelPorts';

const port = savedPort(null, { id: 'mic', name: '输入', type: 'audio', direction: 'input',
  channels: 2, sample_rate: 48000, block_size: 24, maps_to: 'amp:in', position: { x: 25, y: 15 } });
const sub = { id: 'demo.amp', ports: [port], graph: { nodes: [{ id: 'amp', component: 'gain' }], connections: [] } };
const doc = {
  subcomponents: [sub], target: 'win', bridges: [{ id: 'tune' }], flow_mode: 'task_sequence',
  graph: { nodes: [{ id: 'm', component: sub.id }, { id: 'tone', component: 'tone' }],
    connections: [{ from: 'tone:out', to: 'm:mic' }] },
  layout: { edge_labels: { main: [{ label: 'PCM' }] }, node_ui: { 'sub:demo.amp': { amp: {} } } },
};

test('只有同源音频完成显式绑定后才能用本次发布驱动模型', () => {
  const nodes = [
    { id: 'source', data: { ports: [{ id: 'out', type: 'audio' }] } },
    { id: 'amp', data: { ports: [{ id: 'tick', type: 'trigger', model_port: { requires: ['mic'] } }] } },
  ];
  const link = { source: 'source', sourceHandle: 'out', target: 'amp', targetHandle: 'tick' };
  expect(validateTriggerConnection(nodes, link)).toBeTruthy();
  expect(validateTriggerConnection(nodes, link, [{ ...link, targetHandle: 'mic' }])).toBeNull();
  expect(validateTriggerConnection(nodes, link, [{ ...link, targetHandle: 'other' }])).toBeTruthy();
});

test('按画布区分可放置组件，模型在环境里只作为实例引用', () => {
  const catalog = { mic: { graph_role: 'environment' }, gain: { graph_role: 'algorithm' } };
  const env = placementPolicy(doc, [sub], 'main', catalog);
  const model = placementPolicy(doc, [sub], 'sub:demo.amp', catalog);
  expect(['mic', 'gain', 'sub:demo.amp', 'sub:other'].map(env.allows)).toEqual([true, false, true, false]);
  expect(['mic', 'gain', 'sub:demo.amp', 'sub:other'].map(model.allows)).toEqual([false, true, false, true]);
  expect(placementPolicy({ models: [] }, [], 'main', catalog).allows('gain')).toBe(false);
  expect(placementPolicy({}, [], 'main', catalog).allows('gain')).toBe(true);
});

test('移除端口保留环境旧接线并清除模型内依赖', () => {
  const { views, subsMeta } = docToViews({ ...doc, bridges: [], models: [sub.id] }, []);
  const ports = withoutPort([...sub.ports, { id: 'tick', model_port: { requires: ['mic'] } }], 'mic');
  expect(ports[0].model_port.requires).toEqual([]);
  const updated = [{ ...subsMeta[0], ports: [] }];
  const stale = staleBindings(updated, views.main, new Set([sub.id]));
  expect(stale).toHaveLength(1);
  expect(stale[0].targetHandle).toBe('mic');
  const saved = viewsToDoc(views, updated, { ...doc, models: [sub.id] });
  expect(saved.graph.connections).toEqual(doc.graph.connections);
  expect(saved.models).toEqual([sub.id]);
});

test('切换环境只切换主图、布局和部署配置', () => {
  const next = switchEnvironment(doc, '部署', 'new');
  expect(next.subcomponents).toBe(doc.subcomponents);
  expect(next.graph.nodes).toHaveLength(0);
  expect(next.bridges).toBeUndefined();
  expect(next.layout.edge_labels.main).toBeUndefined();
  const restored = switchEnvironment({ ...next, target: 'dsp' }, '默认环境');
  expect(restored.graph).toEqual(doc.graph);
  expect(restored.layout.edge_labels.main).toEqual(doc.layout.edge_labels.main);
  expect(restored.bridges).toEqual(doc.bridges);
  expect(restored.environments[0].settings.target).toBe('dsp');
  expect(restored.environments[0].settings.subcomponents).toBeUndefined();
  expect(switchEnvironment(restored, '部署', 'copy')).toBe(restored);
});

test('模型端口画布和绑定清单复用同一份接口定义，投影不落入算法图', () => {
  const { views, subsMeta } = docToViews({ ...doc, bridges: [] }, []);
  const projection = portProjection(sub, views['sub:demo.amp'].nodes, true);
  expect(projection.nodes[0].position).toEqual(port.model_port.position);
  expect(projection.edges[0]).toMatchObject({ sourceHandle: 'mic', targetHandle: 'in' });
  expect(portBindings(subsMeta, views.main)[0].peers).toEqual(['tone:out']);
  const result = viewsToDoc(views, subsMeta, doc);
  expect(result.subcomponents[0].ports[0]).toEqual(port);
  expect(result.subcomponents[0].graph.nodes).toHaveLength(1);
});
